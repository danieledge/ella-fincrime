"""Discovery as a service: runs, review, approval, activation and drift. No HTTP in here.

The rules that matter live here and not in the router, so that no caller can skip them:

  * nothing is usable until a version is approved, and only an active version binds;
  * the approver is not the person who started the run and not anyone who made a decision
    (four eyes), and critical mappings need an explicit decision;
  * a bulk accept never touches critical, flagged or failing mappings, and leaves a QA
    sample that has to be confirmed before approval;
  * drift is reported, never applied.
"""

from __future__ import annotations

import random
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import yaml
from ella_connector_sdk import ReadOnlyConnector, WriteCapabilityDetected
from ella_domain import AuditSink
from ella_llm import ChatModelPort
from ella_vault import Tokeniser

from . import coverage as cov
from .canonical import BY_ID
from .draft import build_doc, derive_transform, effective_target
from .introspect import introspect_schema, schema_fingerprint
from .mapped import MappedConnector
from .mapping import MappingDiff, MappingDoc, diff_mappings, from_yaml, next_version, to_yaml
from .model import (
    Decision,
    DriftChange,
    DriftReport,
    FieldProposal,
    Progress,
    RunResult,
    SamplingLimits,
    ScopeSpec,
    Transform,
)
from .pipeline import PipelineInput, RunCancelled, coverage_view, run_pipeline
from .reports import dictionary, dq_rows
from .store import DiscoveryStore
from .validation import validate_all, validate_doc


class DiscoveryError(Exception):
    """A rule was not met. `status` is the HTTP code a router should use."""

    def __init__(self, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.status = status


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class DiscoveryService:
    def __init__(
        self,
        store: DiscoveryStore,
        *,
        resolve: Callable[[str], ReadOnlyConnector],
        audit: AuditSink,
        model: ChatModelPort | None = None,
        tokeniser: Tokeniser | None = None,
        qa_seed: int = 17,
    ) -> None:
        self.store = store
        self._resolve = resolve
        self.audit = audit
        self.model = model
        self.tokeniser = tokeniser
        self._qa_seed = qa_seed
        self._cancel: dict[str, threading.Event] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._results: dict[str, RunResult] = {}

    # ---- runs ----------------------------------------------------------------------------
    def create_run(
        self,
        connector_id: str,
        scope: ScopeSpec,
        who: str,
        limits: SamplingLimits | None = None,
        *,
        base_version: str | None = None,
        background: bool = True,
        use_model: bool = True,
    ) -> dict[str, Any]:
        conn = self._connector(connector_id)
        st = conn.status
        if not st.usable:
            raise DiscoveryError(
                "the source account can write and no administrator has acknowledged it; "
                "acknowledge the connector first (an administrator only), then start the run",
                409,
            )
        lim = limits or SamplingLimits()
        run_id = "DR-" + uuid.uuid4().hex[:10]
        self.store.create_run(
            run_id, connector_id, who, _now(), scope.model_dump(), lim.model_dump(), base_version
        )
        self._cancel[run_id] = threading.Event()
        self.audit.record(
            "discovery.run_created",
            {
                "run_id": run_id,
                "connector": connector_id,
                "by": who,
                "objects": scope.datasets,
                "limits": lim.model_dump(),
                "write_access": st.write_access,
            },
        )
        args = (run_id, connector_id, scope, lim, use_model)
        if background:
            t = threading.Thread(target=self._execute, args=args, daemon=True, name=run_id)
            self._threads[run_id] = t
            t.start()
        else:
            self._execute(*args)
        out = self.status(run_id)
        return out

    def wait(self, run_id: str, timeout: float = 60.0) -> dict[str, Any]:
        t = self._threads.get(run_id)
        if t is not None:
            t.join(timeout)
        return self.status(run_id)

    def _connector(self, connector_id: str) -> ReadOnlyConnector:
        try:
            return self._resolve(connector_id)
        except KeyError:
            raise DiscoveryError(f"unknown connector {connector_id!r}", 404) from None

    def _execute(
        self, run_id: str, connector_id: str, scope: ScopeSpec, lim: SamplingLimits, use_model: bool
    ) -> None:
        ev = self._cancel[run_id]
        self.store.update_run(run_id, status="running")

        def progress(p: Progress) -> None:
            self.store.update_run(run_id, progress=p.model_dump())

        try:
            result = run_pipeline(
                PipelineInput(
                    connector=self._connector(connector_id),
                    connector_id=connector_id,
                    scope=scope,
                    limits=lim,
                    model=self.model if use_model else None,
                    audit=self.audit,
                    tokeniser=self.tokeniser,
                    run_id=run_id,
                    salt=self.store.salt,
                    on_progress=progress,
                    cancelled=ev.is_set,
                )
            )
        except RunCancelled:
            self.store.update_run(run_id, status="cancelled", finished_at=_now())
            self.audit.record("discovery.run_cancelled", {"run_id": run_id})
            return
        except WriteCapabilityDetected as e:
            self.store.update_run(
                run_id,
                status="blocked",
                finished_at=_now(),
                error="write capability, not acknowledged: " + "; ".join(e.findings)[:300],
            )
            self.audit.record(
                "discovery.run_blocked", {"run_id": run_id, "connector": connector_id}
            )
            return
        except Exception as e:
            self.store.update_run(
                run_id,
                status="failed",
                finished_at=_now(),
                error=f"{type(e).__name__}: {str(e)[:300]}",
            )
            self.audit.record("discovery.run_failed", {"run_id": run_id, "error": type(e).__name__})
            return
        self._results[run_id] = result
        self.store.update_run(
            run_id,
            status="done",
            result=result.model_dump_json(),
            finished_at=_now(),
            progress=Progress(
                stage="done",
                done=[],
                queries=result.stats["queries"],
                rows=result.stats["rows_read"],
                elapsed_s=result.stats["elapsed_s"],
                message="finished",
            ).model_dump(),
        )
        self.audit.record(
            "discovery.run_done", {"run_id": run_id, "connector": connector_id, **result.stats}
        )

    def cancel(self, run_id: str, who: str) -> None:
        ev = self._cancel.get(run_id)
        if ev is not None:
            ev.set()
        self.audit.record("discovery.run_cancel_requested", {"run_id": run_id, "by": who})

    def run(self, run_id: str) -> dict[str, Any]:
        r = self.store.get_run(run_id)
        if r is None:
            raise DiscoveryError("run not found", 404)
        return r

    def status(self, run_id: str) -> dict[str, Any]:
        r = self.run(run_id)
        return {
            k: r[k]
            for k in (
                "run_id",
                "connector_id",
                "created_by",
                "created_at",
                "status",
                "progress",
                "error",
                "base_version",
                "finished_at",
                "scope",
            )
        }

    def result(self, run_id: str) -> RunResult:
        if run_id in self._results:
            return self._results[run_id]
        r = self.run(run_id)
        if r["status"] != "done" or not r.get("result"):
            raise DiscoveryError(f"run is {r['status']}, not done", 409)
        res = RunResult.model_validate_json(r["result"])
        self._results[run_id] = res
        return res

    # ---- proposals -----------------------------------------------------------------------
    def proposals(
        self,
        run_id: str,
        *,
        needs_you: bool | None = None,
        status: str | None = None,
        obj: str | None = None,
    ) -> list[dict[str, Any]]:
        res, dec = self.result(run_id), self.store.decisions(run_id)
        out: list[dict[str, Any]] = []
        for p in res.proposals:
            d = dec.get(p.key)
            tgt, tr, st = effective_target(p, d)
            if needs_you is not None and p.needs_you != needs_you:
                continue
            if status and st != status:
                continue
            if obj and p.object != obj:
                continue
            row = p.model_dump(mode="json")
            row.update(
                status=st,
                effective_target=tgt,
                effective_transform=tr.model_dump(mode="json"),
                decided_by=d.by if d else None,
                decided_at=d.at if d else None,
                note=d.note if d else "",
            )
            out.append(row)
        return out

    def decide(
        self,
        run_id: str,
        key: str,
        action: str,
        who: str,
        *,
        target: str | None = None,
        transform: Transform | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        res = self.result(run_id)
        run = self.run(run_id)
        if run.get("created_by") is None:
            raise DiscoveryError("run not found", 404)
        p = next((x for x in res.proposals if x.key == key), None)
        if p is None:
            raise DiscoveryError("no such mapping in this run", 404)
        if action == "accept":
            if not p.target:
                raise DiscoveryError(
                    "there is no proposed target to accept; edit it or reject it", 422
                )
            if p.validation is not None and not p.validation.ok:
                raise DiscoveryError(
                    "validation failed for this mapping: "
                    + "; ".join(p.validation.problems)[:200]
                    + ". Edit it or reject it.",
                    422,
                )
            d = Decision(key=key, action="accept", by=who, at=_now(), note=note)
        elif action == "reject":
            d = Decision(key=key, action="reject", by=who, at=_now(), note=note)
        elif action == "edit":
            d = self._edit(run_id, res, p, who, target, transform, note)
        else:
            raise DiscoveryError("action is accept, edit or reject", 422)
        self.store.set_decision(run_id, d)
        self.audit.record(
            "discovery.decision",
            {
                "run_id": run_id,
                "key": key,
                "action": action,
                "by": who,
                "target": d.target if action == "edit" else p.target,
                "note_len": len(note),
            },
        )
        return {
            "key": key,
            "action": action,
            "status": effective_target(p, d)[2],
            "target": effective_target(p, d)[0],
            "transform": effective_target(p, d)[1].model_dump(mode="json"),
        }

    def _edit(
        self,
        run_id: str,
        res: RunResult,
        p: FieldProposal,
        who: str,
        target: str | None,
        transform: Transform | None,
        note: str,
    ) -> Decision:
        if target is not None:
            if target not in BY_ID:
                raise DiscoveryError(f"{target} is not a canonical attribute", 422)
            ent = p.entity
            if ent and BY_ID[target].entity != ent:
                raise DiscoveryError(
                    f"{target} does not belong to {ent}, which this object was mapped to", 422
                )
            others = [
                x
                for x in res.proposals
                if x.key != p.key
                and x.object == p.object
                and x.entity == p.entity
                and x.target == target
            ]
            dec = self.store.decisions(run_id)
            clash = [
                x
                for x in others
                if effective_target(x, dec.get(x.key))[0] == target
                and effective_target(x, dec.get(x.key))[2] in {"accepted", "edited"}
            ]
            if clash:
                raise DiscoveryError(
                    f"{clash[0].source_field} is already mapped to {target}; reject or edit that one first",
                    409,
                )
            tr = transform
            if tr is None:
                tr, _ = derive_transform(res, p.object, p.source_field, target)
        else:
            tr = Transform()
        d = Decision(
            key=p.key, action="edit", target=target, transform=tr, by=who, at=_now(), note=note
        )
        if target is not None:  # run the edited mapping before it is recorded
            probe = res.model_copy(
                update={
                    "proposals": [
                        x.model_copy(update={"target": target, "transform": tr, "validation": None})
                        if x.key == p.key
                        else x
                        for x in res.proposals
                    ]
                }
            )
            val, _ = validate_all(
                self._connector(self.run(run_id)["connector_id"]),
                probe,
                self.run(run_id)["connector_id"],
                run_id,
                self.run(run_id)["scope"]["datasets"],
                SamplingLimits(max_queries=100),
            )
            v = val.get(p.key)
            if v is not None and not v.ok:
                raise DiscoveryError(
                    "the edited mapping failed validation: " + "; ".join(v.problems)[:240], 422
                )
        return d

    def bulk_accept(
        self, run_id: str, who: str, *, min_confidence: float = 0.9, qa_size: int = 5
    ) -> dict[str, Any]:
        if not 0.5 <= min_confidence <= 1.0:
            raise DiscoveryError("min_confidence is between 0.5 and 1", 422)
        res, dec = self.result(run_id), self.store.decisions(run_id)
        skipped: dict[str, int] = {}
        accepted: list[FieldProposal] = []
        for p in res.proposals:
            if not p.target or p.key in dec or (p.entity and not _executable(res, p)):
                continue
            why = None
            if p.critical:
                why = "critical field"
            elif p.needs_you:
                why = "needs you"
            elif p.confidence < min_confidence:
                why = "below the confidence floor"
            elif p.validation is not None and not p.validation.ok:
                why = "validation failed"
            elif p.pii_class in {"special", "secret", "document_id", "date_of_birth"}:
                why = "sensitive field class"
            if why:
                skipped[why] = skipped.get(why, 0) + 1
                continue
            accepted.append(p)
        for p in accepted:
            self.store.set_decision(
                run_id,
                Decision(
                    key=p.key,
                    action="accept",
                    by=who,
                    at=_now(),
                    bulk=True,
                    note=f"bulk accept at {min_confidence}",
                ),
            )
        rng = random.Random(f"{self._qa_seed}:{run_id}")  # noqa: S311 - a repeatable QA sample, not security
        ordered = sorted(accepted, key=lambda x: x.confidence)
        sample = ordered[: max(1, qa_size // 3)] if ordered else []
        rest = [x for x in ordered if x not in sample]
        sample += rng.sample(rest, min(len(rest), max(0, qa_size - len(sample))))
        qa: dict[str, Any] = {
            "keys": [x.key for x in sample],
            "confirmed": False,
            "by": who,
            "at": _now(),
            "accepted": len(accepted),
            "min_confidence": min_confidence,
        }
        prev = self.run(run_id).get("qa")
        if prev:  # a second bulk accept adds to the sample and reopens the confirmation
            qa["keys"] = list(dict.fromkeys([*prev["keys"], *qa["keys"]]))
            qa["accepted"] += prev.get("accepted", 0)
        self.store.update_run(run_id, qa=qa)
        self.audit.record(
            "discovery.bulk_accept",
            {
                "run_id": run_id,
                "by": who,
                "accepted": len(accepted),
                "skipped": skipped,
                "qa_keys": qa["keys"],
                "min_confidence": min_confidence,
            },
        )
        return {
            "accepted": len(accepted),
            "skipped": skipped,
            "qa_sample": [x.model_dump(mode="json") for x in sample],
            "qa_confirmed": False,
        }

    def confirm_qa(self, run_id: str, who: str) -> dict[str, Any]:
        qa: dict[str, Any] | None = self.run(run_id).get("qa")
        if not qa:
            raise DiscoveryError("no bulk accept to confirm", 409)
        dec = self.store.decisions(run_id)
        changed = [k for k in qa["keys"] if k in dec and dec[k].action != "accept"]
        qa.update(
            confirmed=True, confirmed_by=who, confirmed_at=_now(), sample_changed=len(changed)
        )
        self.store.update_run(run_id, qa=qa)
        self.audit.record(
            "discovery.qa_confirmed",
            {"run_id": run_id, "by": who, "sample": len(qa["keys"]), "changed": len(changed)},
        )
        return qa

    # ---- draft, diff, reports ------------------------------------------------------------
    def draft(self, run_id: str) -> MappingDoc:
        run = self.run(run_id)
        return build_doc(
            run["connector_id"],
            run_id,
            self.result(run_id),
            self.store.decisions(run_id),
            run["scope"]["datasets"],
        )

    def baseline(
        self, connector_id: str, against: str | None = None
    ) -> tuple[MappingDoc | None, str | None]:
        row = (
            self.store.version(connector_id, against)
            if against and against != "active"
            else (
                self.store.active(connector_id)
                or (self.store.versions(connector_id) or [{}])[-1]
                or None
            )
        )
        if against and against != "active" and row is None:
            raise DiscoveryError("no such version", 404)
        return (from_yaml(row["yaml"]), row["version"]) if row else (None, None)

    def diff(self, run_id: str, against: str | None = None) -> dict[str, Any]:
        run = self.run(run_id)
        prev, ver = self.baseline(run["connector_id"], against)
        d = diff_mappings(prev, self.draft(run_id))
        return {
            "against": ver,
            **d.model_dump(mode="json"),
            "next_version": next_version(ver, d.change_class),
        }

    def coverage(self, run_id: str, basis: str = "draft") -> dict[str, Any]:
        res, dec = self.result(run_id), self.store.decisions(run_id)
        b = {"proposed": "proposed", "draft": "draft", "approved": "approved"}.get(basis)
        if b is None:
            raise DiscoveryError("basis is proposed, draft or approved", 422)
        d = dec if b != "proposed" else {}
        return cov.evaluate(coverage_view(res, d, b)).model_dump(mode="json")

    def dictionary_rows(self, run_id: str) -> list[dict[str, Any]]:
        return dictionary(self.result(run_id), self.store.decisions(run_id))

    def dq(self, run_id: str) -> dict[str, Any]:
        res = self.result(run_id)
        return {**res.dq.model_dump(mode="json"), "rows": dq_rows(res)}

    # ---- approval ------------------------------------------------------------------------
    def approve(self, run_id: str, approver: str, note: str = "") -> dict[str, Any]:
        run = self.run(run_id)
        res = self.result(run_id)
        dec = self.store.decisions(run_id)
        people = {d.by for d in dec.values()}
        if approver == run["created_by"] or approver in people:
            raise DiscoveryError(
                "the approver must be someone other than the person who started the run "
                "or made decisions on it (four eyes)",
                403,
            )
        qa = run.get("qa")
        if qa and not qa.get("confirmed"):
            raise DiscoveryError(
                "a bulk accept was made: confirm its QA sample before approval", 409
            )
        undecided = [
            p.key
            for p in res.proposals
            if p.target and p.critical and p.key not in dec and _executable(res, p)
        ]
        if undecided:
            raise DiscoveryError(
                f"{len(undecided)} critical mappings have no decision, for example {undecided[0]}",
                409,
            )
        doc = self.draft(run_id)
        if not doc.entity_objects():
            raise DiscoveryError(
                "nothing is accepted yet; accept at least the keys of one object", 409
            )
        bad = [
            p.key
            for p in res.proposals
            if p.key in dec
            and dec[p.key].action == "accept"
            and p.validation is not None
            and not p.validation.ok
        ]
        if bad:
            raise DiscoveryError(
                f"{len(bad)} accepted mappings failed validation, for example {bad[0]}", 409
            )
        conn = self._connector(run["connector_id"])
        problems, _ = validate_doc(conn, doc, SamplingLimits(max_queries=200))
        if problems:
            k = next(iter(problems))
            raise DiscoveryError(
                f"the draft does not run against the source: {k}: {'; '.join(problems[k])[:200]}",
                409,
            )
        prev, prev_ver = self.baseline(run["connector_id"])
        d: MappingDiff = diff_mappings(prev, doc)
        if prev is not None and d.change_class == "none":
            raise DiscoveryError(f"no change against version {prev_ver}", 409)
        version = next_version(prev_ver, d.change_class)
        doc = doc.model_copy(update={"version": version})
        at = _now()
        approval = {
            "approved_by": approver,
            "approved_at": at,
            "run": run_id,
            "created_by": run["created_by"],
            "reviewers": sorted(people),
            "qa_confirmed": bool(qa and qa.get("confirmed")),
            "note": note,
            "previous_version": prev_ver,
            "change_class": d.change_class,
            "diff": [c.model_dump(mode="json") for c in d.changes],
        }
        self.store.add_version(
            {
                "connector_id": run["connector_id"],
                "version": version,
                "state": "approved",
                "yaml": to_yaml(doc, approval),
                "content_hash": doc.content_hash,
                "run_id": run_id,
                "created_by": run["created_by"],
                "approved_by": approver,
                "approved_at": at,
                "diff": [c.model_dump(mode="json") for c in d.changes],
                "reviewers": sorted(people),
            }
        )
        self.audit.record(
            "discovery.approved",
            {
                "connector": run["connector_id"],
                "version": version,
                "run_id": run_id,
                "approved_by": approver,
                "created_by": run["created_by"],
                "reviewers": sorted(people),
                "content_hash": doc.content_hash,
                "change_class": d.change_class,
                "changes": [f"{c.kind} {c.where}" for c in d.changes][:200],
            },
        )
        return {
            "connector_id": run["connector_id"],
            "version": version,
            "state": "approved",
            "content_hash": doc.content_hash,
            "change_class": d.change_class,
            "changes": len(d.changes),
        }

    # ---- versions and activation ---------------------------------------------------------
    def versions(self, connector_id: str) -> list[dict[str, Any]]:
        return [
            {k: v for k, v in r.items() if k != "yaml"} for r in self.store.versions(connector_id)
        ]

    def version_yaml(self, connector_id: str, version: str) -> str:
        r = self.store.version(connector_id, version)
        if r is None:
            raise DiscoveryError("no such version", 404)
        return str(r["yaml"])

    def active_doc(self, connector_id: str) -> MappingDoc | None:
        row = self.store.active(connector_id)
        return from_yaml(row["yaml"]) if row else None

    def activate(
        self,
        connector_id: str,
        version: str,
        who: str,
        bind: Callable[[MappedConnector, MappingDoc], dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        row = self.store.version(connector_id, version)
        if row is None:
            raise DiscoveryError("no such version", 404)
        if row["state"] not in {"approved", "superseded", "active"}:
            raise DiscoveryError("only an approved version can be activated", 409)
        doc = from_yaml(row["yaml"])
        if doc.content_hash != row["content_hash"]:
            self.audit.record(
                "discovery.tamper_detected", {"connector": connector_id, "version": version}
            )
            raise DiscoveryError(
                "the stored mapping does not match its approved hash; it will not be activated", 409
            )
        conn = self._connector(connector_id)
        problems, _ = validate_doc(conn, doc, SamplingLimits(max_queries=200))
        if problems:
            k = next(iter(problems))
            raise DiscoveryError(
                f"the mapping no longer runs against the source: {k}: {'; '.join(problems[k])[:200]}. "
                "Run discovery again.",
                409,
            )
        mc = MappedConnector(conn, doc)
        bound = bind(mc, doc) if bind else {}
        prev = self.store.active(connector_id)
        if prev and prev["version"] != version:
            self.store.set_state(connector_id, prev["version"], "superseded")
        self.store.set_state(
            connector_id, version, "active", activated_by=who, activated_at=_now(), drift=None
        )
        self.audit.record(
            "discovery.activated",
            {
                "connector": connector_id,
                "version": version,
                "by": who,
                "previous": prev["version"] if prev else None,
                **{k: v for k, v in bound.items() if isinstance(v, bool | str | int)},
            },
        )
        return {
            "connector_id": connector_id,
            "version": version,
            "state": "active",
            "previous": prev["version"] if prev else None,
            **bound,
        }

    def deactivate(
        self, connector_id: str, who: str, unbind: Callable[[], None] | None = None
    ) -> dict[str, Any]:
        row = self.store.active(connector_id)
        if row is None:
            raise DiscoveryError("no active version", 404)
        if unbind:
            unbind()
        self.store.set_state(connector_id, row["version"], "superseded")
        self.audit.record(
            "discovery.deactivated",
            {"connector": connector_id, "version": row["version"], "by": who},
        )
        return {"connector_id": connector_id, "version": row["version"], "state": "superseded"}

    def mapped(self, connector_id: str) -> tuple[MappedConnector, MappingDoc] | None:
        """The usable view of a source: active version only. Nothing else binds."""
        doc = self.active_doc(connector_id)
        if doc is None:
            return None
        return MappedConnector(self._connector(connector_id), doc), doc

    # ---- drift ---------------------------------------------------------------------------
    def check_drift(self, connector_id: str, who: str, *, probe_codes: bool = True) -> DriftReport:
        row = self.store.active(connector_id)
        if row is None:
            raise DiscoveryError("no active version to compare with", 404)
        doc = from_yaml(row["yaml"])
        conn = self._connector(connector_id)
        snap = introspect_schema(conn, ScopeSpec(datasets=doc.scope), connector_id)
        changes: list[DriftChange] = []
        mapped_src = {(o.object, f.source) for o in doc.objects for f in o.effective()}
        mapped_objs = {o.object for o in doc.objects if o.effective()}
        for o in snap.objects:
            if not o.visible:
                if o.name in mapped_objs:
                    changes.append(
                        DriftChange(
                            object=o.name,
                            kind="object_missing",
                            severity="break",
                            mapped=True,
                            detail=o.missing_reason or "no longer visible",
                        )
                    )
                continue
            old = doc.schema_types.get(o.name)
            if old is None:
                changes.append(
                    DriftChange(
                        object=o.name,
                        kind="object_new",
                        detail="in scope now, not in the approved mapping",
                    )
                )
                continue
            if schema_fingerprint(o) == doc.schema_fingerprint.get(o.name):
                continue
            new = {f.path: f.type for f in o.fields}
            for f in sorted(old.keys() - new.keys()):
                m = (o.name, f) in mapped_src
                changes.append(
                    DriftChange(
                        object=o.name,
                        kind="field_removed",
                        field=f,
                        mapped=m,
                        severity="break" if m else "info",
                        detail="no longer in the schema",
                    )
                )
            for f in sorted(new.keys() - old.keys()):
                changes.append(
                    DriftChange(
                        object=o.name,
                        kind="field_added",
                        field=f,
                        detail=f"new field of type {new[f]}",
                    )
                )
            for f in sorted(old.keys() & new.keys()):
                if old[f] != new[f]:
                    m = (o.name, f) in mapped_src
                    changes.append(
                        DriftChange(
                            object=o.name,
                            kind="type_changed",
                            field=f,
                            mapped=m,
                            severity="warn" if m else "info",
                            detail=f"{old[f]} -> {new[f]}",
                        )
                    )
        if probe_codes:
            changes.extend(self._new_codes(conn, doc, snap))
        sev_rank = {"info": 1, "warn": 2, "break": 3}
        top = max((sev_rank[c.severity] for c in changes), default=0)
        report = DriftReport(
            connector_id=connector_id,
            base_version=row["version"],
            checked_at=_now(),
            changes=changes,
            severity=("none", "info", "warn", "break")[top],
            suggests_rediscovery=top >= 2,
        )
        self.store.add_drift(connector_id, report.checked_at, report.model_dump(mode="json"))
        if changes:
            self.store.set_state(
                connector_id, row["version"], row["state"], drift=report.model_dump(mode="json")
            )
        self.audit.record(
            "discovery.drift_checked",
            {
                "connector": connector_id,
                "version": row["version"],
                "by": who,
                "changes": len(changes),
                "severity": report.severity,
            },
        )
        return report

    def _new_codes(self, conn: ReadOnlyConnector, doc: MappingDoc, snap: Any) -> list[DriftChange]:
        """Values that a code map does not know yet: one grouped aggregate per coded field."""
        from ella_connector_sdk import AggregateRequest, ConnectorError, Metric

        out: list[DriftChange] = []
        for o in doc.objects:
            if not o.executable or snap.get(o.object) is None or not snap.get(o.object).visible:
                continue
            for f in o.effective():
                a = BY_ID.get(f"{o.entity}.{f.target}")
                if a is None or not a.enum or a.value_kind != "enum":
                    continue
                if f.source not in {x.path for x in snap.get(o.object).fields}:
                    continue
                known = set(f.transform.mapping) if f.transform.kind == "code_map" else set(a.enum)
                try:
                    res = conn.aggregate(
                        AggregateRequest(
                            dataset=o.object,
                            group_by=[f.source],
                            metrics=[Metric(fn="count", field="*", alias="n")],
                            limit=60,
                        )
                    )
                except ConnectorError:
                    continue
                new = sorted(
                    str(r[f.source])
                    for r in res.rows
                    if r.get(f.source) is not None and str(r[f.source]) not in known
                )
                if new:
                    out.append(
                        DriftChange(
                            object=o.object,
                            kind="new_codes",
                            field=f.source,
                            mapped=True,
                            severity="warn",
                            detail=f"{len(new)} values the code map does not know: {', '.join(new[:6])}",
                        )
                    )
        return out

    # ---- cross-source linking ------------------------------------------------------------
    def cross_links(
        self, run_a: str, run_b: str, *, min_containment: float = 0.5
    ) -> list[dict[str, Any]]:
        """Possible same-party links between two sources, from hashed key sketches of the same
        entity. Sketches share the store's salt, so they compare across runs. Nothing is
        merged: the result is a proposal for a person."""
        from .keys import sketch_containment

        a, b = self.result(run_a), self.result(run_b)
        out: list[dict[str, Any]] = []
        for pa in a.proposals:
            if (
                not pa.target
                or not BY_ID[pa.target].key
                or pa.entity not in {"customers", "accounts"}
            ):
                continue
            for pb in b.proposals:
                if pb.target != pa.target:
                    continue
                ca, cb = (
                    a.profiles[pa.object].columns[pa.source_field],
                    b.profiles[pb.object].columns[pb.source_field],
                )
                c = max(
                    sketch_containment(ca.sketch, cb.sketch),
                    sketch_containment(cb.sketch, ca.sketch),
                )
                fmt_a, fmt_b = [m for m, _ in ca.masks[:1]], [m for m, _ in cb.masks[:1]]
                if c >= min_containment:
                    out.append(
                        {
                            "entity": pa.entity,
                            "a": f"{pa.object}.{pa.source_field}",
                            "b": f"{pb.object}.{pb.source_field}",
                            "containment": round(c, 3),
                            "same_format": fmt_a == fmt_b,
                            "formats": [fmt_a, fmt_b],
                        }
                    )
                elif ca.sketch and cb.sketch:
                    out.append(
                        {
                            "entity": pa.entity,
                            "a": f"{pa.object}.{pa.source_field}",
                            "b": f"{pb.object}.{pb.source_field}",
                            "containment": round(c, 3),
                            "same_format": fmt_a == fmt_b,
                            "formats": [fmt_a, fmt_b],
                            "note": "identifiers do not overlap; a different format or a different population"
                            if fmt_a != fmt_b
                            else "no overlap",
                        }
                    )
        return out

    def yaml_summary(self, connector_id: str, version: str) -> dict[str, Any]:
        out: dict[str, Any] = yaml.safe_load(self.version_yaml(connector_id, version))
        return out


def _executable(res: RunResult, p: FieldProposal) -> bool:
    return any(o.object == p.object and o.entity == p.entity and o.executable for o in res.objects)
