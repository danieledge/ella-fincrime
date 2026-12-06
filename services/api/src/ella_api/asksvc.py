"""The ask service: runs the ask graph for a caller, stores segments, streams events."""

from __future__ import annotations

import logging
import queue
import threading
import uuid
from collections.abc import Iterator
from typing import Any

from ella_concepts import Actor
from ella_domain import MemoryAudit, canonical_json, sha256_hex
from ella_orchestration import ASK_PROMPT_VERSION, AskConfig, AskContext, run_ask
from ella_tools.query import TokenLeak

from .auth import Principal
from .deps import Services
from .freetext import FREE_TEXT_CHANGED, notice_view, policy_changed
from .scrub import VaultScrubber

log = logging.getLogger("ella.ask")


class AskUnavailable(Exception):
    """The connected source has no customer data, so the ask path is off."""


class AskNotFound(Exception):
    pass


class AskConflict(Exception):
    pass


def closing_extras(out: dict[str, Any]) -> dict[str, Any]:
    """What the closing stream event adds to the graph's own: queries, next questions, evidence.

    Both come from the run record and are computed by code. Query text is raw until the route
    scrubs it for the caller.
    """
    by_label = {h.get("label", ""): h["handle"] for h in out["handles"]}
    queries = [
        {
            "handle": by_label.get(q["label"]),
            "label": q["label"],
            "language": "sql",
            "text": q["sql"],
        }
        for q in out["queries"]
    ]
    followups: list[str] = []
    if out["status"] == "done" and out["handles"]:
        entities = {q["spec"]["entity"] for q in out["queries"]}
        if entities & {"customers", "transactions"} and not any(
            q["spec"].get("group_by") for q in out["queries"]
        ):
            followups.append("Show those by country")
        if entities & {"customers", "accounts"}:
            followups.append("Show those as a graph")
    evidence = [
        {"handle": h["handle"], "evidence_id": h["evidence_id"], "row_count": h["row_count"]}
        for h in out["handles"]
    ]
    concepts = [
        {"concept_id": cid, "scope": str(pin[0]), "version": int(pin[1])}
        for cid, pin in sorted((out.get("pins") or {}).items())
    ]
    return {
        "queries": queries, "followups": followups, "evidence": evidence, "concepts": concepts,
        "free_text_notice": notice_view(out.get("free_text")),
    }  # fmt: skip


def actor_of(who: Principal) -> Actor:
    return Actor(who.subject, who.roles)


class AskService:
    def __init__(self, svc: Services) -> None:
        if svc.registry is None or svc.handles is None or svc.ask_runs is None:
            raise AskUnavailable("the connected source has no customers, accounts and transactions")
        self.svc = svc
        self._scrub = VaultScrubber(svc.vault)

    # ---- context ------------------------------------------------------------------------
    def _ctx(self, who: Principal, *, replay: bool, emit: Any = None) -> AskContext:
        s = self.svc
        assert s.vault and s.registry and s.handles and s.semantic  # noqa: S101
        tools = s.ask_replay if replay else s.ask_live
        assert tools is not None  # noqa: S101
        return AskContext(
            tools=tools, model=s.ask_model, audit=MemoryAudit() if replay else s.audit,
            vault=s.vault, registry=s.registry, handles=s.handles, semantic=s.semantic,
            actor=actor_of(who), emit=emit or (lambda *_: None), config=AskConfig(),
        )  # fmt: skip

    def _previous(self, who: Principal, run_id: str | None) -> dict[str, Any] | None:
        if not run_id:
            return None
        rec = self.own(run_id, who)
        out = rec["output"]
        return {
            "question": rec["inputs"]["question"],
            "queries": [{"label": q["label"], "spec": q["spec"]} for q in out["queries"]],
            "handles": out["handles"],
            "pins": out["pins"],
            "assumed": out.get("assumed", []),
            "run_id": run_id,
        }

    def own(self, run_id: str, who: Principal) -> dict[str, Any]:
        assert self.svc.ask_runs is not None  # noqa: S101
        rec = self.svc.ask_runs.latest(run_id)
        # Someone else's run looks the same as a missing one.
        if rec is None or not (who.is_admin or rec["owner"] == who.subject):
            if rec is not None:
                self.svc.audit.record(
                    "auth.forbidden", {"subject": who.subject, "path": "ask", "run_id": run_id}
                )
            raise AskNotFound(run_id)
        return rec

    # ---- running ------------------------------------------------------------------------
    def _execute(
        self,
        who: Principal,
        run_id: str,
        inputs: dict[str, Any],
        sink: Any = None,
    ) -> dict[str, Any]:
        events: list[dict[str, Any]] = []
        seq = [0]
        held: list[dict[str, Any]] = []

        def put(kind: str, data: dict[str, Any]) -> None:
            ev = {"event": kind, "seq": seq[0], "run_id": run_id, **data}
            seq[0] += 1
            events.append(ev)
            if sink is not None:
                sink(ev)

        def emit(kind: str, data: dict[str, Any]) -> None:
            # The closing event is sent after the run, so it can carry the queries and follow-ups.
            if kind == "run_finished":
                held.append(data)
            else:
                put(kind, data)

        s = self.svc
        assert s.ask_runs is not None  # noqa: S101
        ctx = self._ctx(who, replay=False, emit=emit)
        s.audit.record(
            "ask.started",
            {"run_id": run_id, "by": who.subject, "model": s.ask_model.model_id,
             "prompt_version": ASK_PROMPT_VERSION, "segment": len(inputs["responses"])},
        )  # fmt: skip
        try:
            out = run_ask(
                run_id=run_id, question=inputs["question"], as_of=inputs["as_of"], ctx=ctx,
                allow_assumptions=inputs["allow_assumptions"], previous=inputs["previous"],
                responses=inputs["responses"], carry=inputs["carry"],
            )  # fmt: skip
        except TokenLeak:
            s.audit.record("leak.blocked", {"run_id": run_id})
            emit("error", {"message": "an outbound payload was blocked by the leak scanner"})
            raise
        inputs = {**inputs, "carry": out.pop("carry", {})}
        for data in held:
            put("run_finished", {**data, **closing_extras(out)})
        rec = s.ask_runs.add(run_id, who.subject, inputs, out, events)
        s.audit.record(
            "ask.finished",
            {"run_id": run_id, "status": out["status"], "assumption": out["assumption"],
             "output_sha256": rec["output_sha256"], "handles": [h["handle"] for h in out["handles"]]},
        )  # fmt: skip
        if s.shadow is not None and out["status"] == "done" and out["queries"]:
            # A copy of the planned queries goes to the shadow comparison, which runs on its own
            # thread. Nothing comes back from it, and a failure there is not this run's failure.
            try:
                s.shadow.observe(run_id, out["queries"])
            except Exception:
                log.exception("shadow hook failed for %s", run_id)
        return {**out, "events": events, "free_text_notice": notice_view(out.get("free_text"))}

    def start(
        self,
        who: Principal,
        question: str,
        *,
        previous_run_id: str | None = None,
        allow_assumptions: bool = False,
        sink: Any = None,
    ) -> dict[str, Any]:
        run_id = "ask_" + uuid.uuid4().hex[:16]
        inputs = {
            "question": question, "as_of": self.svc.as_of,
            "allow_assumptions": allow_assumptions,
            "previous": self._previous(who, previous_run_id), "responses": [], "carry": {},
        }  # fmt: skip
        return self._execute(who, run_id, inputs, sink)

    def respond(
        self, who: Principal, run_id: str, body: dict[str, Any], sink: Any = None
    ) -> dict[str, Any]:
        rec = self.own(run_id, who)
        pend = rec["output"].get("interrupt")
        if rec["status"] != "waiting" or not pend:
            raise AskConflict("this run is not waiting for an answer")
        if body.get("interrupt_id") != pend["interrupt_id"]:
            raise AskConflict("that answer is for a different question")
        inputs = {**rec["inputs"], "responses": [*rec["inputs"]["responses"], body]}
        return self._execute(who, run_id, inputs, sink)

    def replay(self, who: Principal, run_id: str) -> dict[str, Any]:
        rec = self.own(run_id, who)
        out = rec["output"]
        if (
            out["model_id"] != self.svc.ask_model.model_id
            or out["prompt_version"] != ASK_PROMPT_VERSION
        ):
            raise AskConflict("the pinned model or prompt version is not available for replay")
        inputs = rec["inputs"]
        ctx = self._ctx(who, replay=True)
        again = run_ask(
            run_id=run_id, question=inputs["question"], as_of=inputs["as_of"], ctx=ctx,
            allow_assumptions=inputs["allow_assumptions"], previous=inputs["previous"],
            responses=inputs["responses"],
            carry={**inputs["carry"], "pins": out["pins"]},  # the versions the original used
        )  # fmt: skip
        again.pop("carry", None)
        text = canonical_json(again)
        intact = all(self.svc.ledger.verify(h["evidence_id"]) for h in out["handles"])
        match = intact and text == rec["output_text"]
        self.svc.audit.record(
            "ask.replayed",
            {
                "run_id": run_id,
                "by": who.subject,
                "match": match,
                "output_sha256": sha256_hex(text),
            },
        )
        res = {"run_id": run_id, "match": match, "output_sha256": sha256_hex(text),
               "stored": rec["output_sha256"],
               "free_text_notice": notice_view(out.get("free_text"))}  # fmt: skip
        gate = self.svc.free_text
        if not match and gate and policy_changed(out.get("free_text"), gate.gate):
            res["code"], res["why"] = "free_text_policy_changed", FREE_TEXT_CHANGED
        return res

    # ---- streaming ----------------------------------------------------------------------
    def stream(
        self, who: Principal, *, question: str | None = None, run_id: str | None = None,
        previous_run_id: str | None = None, allow_assumptions: bool = False,
        body: dict[str, Any] | None = None,
    ) -> Iterator[str]:  # fmt: skip
        q: queue.Queue[dict[str, Any] | None] = queue.Queue()

        def work() -> None:
            try:
                if run_id is not None:
                    self.respond(who, run_id, body or {}, sink=q.put)
                else:
                    self.start(
                        who, question or "", previous_run_id=previous_run_id,
                        allow_assumptions=allow_assumptions, sink=q.put,
                    )  # fmt: skip
            except TokenLeak:
                pass  # the error event is already queued
            except (AskNotFound, AskConflict) as e:
                q.put({"event": "error", "seq": 0, "run_id": run_id or "", "message": str(e)})
            except Exception:
                q.put(
                    {
                        "event": "error",
                        "seq": 0,
                        "run_id": run_id or "",
                        "message": "internal error",
                    }
                )
            finally:
                q.put(None)

        threading.Thread(target=work, name="ask-stream", daemon=True).start()
        while (ev := q.get()) is not None:
            ev = self._scrub.scrub(ev)  # typed values and query text are masked on the wire
            yield f"event: {ev['event']}\ndata: {canonical_json(ev)}\n\n"
