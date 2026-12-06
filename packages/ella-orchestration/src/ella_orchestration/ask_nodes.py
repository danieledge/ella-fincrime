"""Nodes of the ask graph. Each takes state and the run context and returns a state update.

No node writes SQL or touches a connector directly. Queries go: spec -> planner -> IR ->
shared tool runtime (allow-list, budget, evidence ledger) -> connector (read-only validators)
-> handle.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any, Protocol

from ella_concepts import (
    Actor,
    Ambiguity,
    ConceptDef,
    ConceptError,
    ConceptVersion,
    GovernanceError,
    Resolved,
    normalise,
)
from ella_domain import hash_json
from ella_llm import ChatMessage, ChatRequest
from ella_tools.query import (
    HARD_CAP,
    ConceptUse,
    HandleMeta,
    PlanEnv,
    PlannedQuery,
    PlanRejected,
    QueryIR,
    infer_schema,
    mask_rows,
    plan,
)
from langgraph.runtime import Runtime
from pydantic import BaseModel, ValidationError

from . import ask_prompts as P
from . import viewspec
from .ask_checks import allowed_numbers, check_numbers
from .ask_state import (
    AnswerOut,
    AskContext,
    AskState,
    TeachDraft,
    Understood,
    ViewsOut,
)
from .tokens import payload_label

Rt = Runtime[AskContext]


class AskError(Exception):
    """The request cannot be answered. The message is safe to show."""


class ModelOutputError(AskError):
    pass


def _json(ctx: AskContext, task: str, **body: Any) -> dict[str, Any]:
    """One model call. The payload is scrubbed, then checked: a raw value stops the run."""
    text = P.payload(task, **ctx.vault.scrub(body))
    ctx.vault.assert_clean(P.SYSTEM + text)
    resp = ctx.model.complete(
        ChatRequest(
            messages=(ChatMessage("system", P.SYSTEM), ChatMessage("user", text)),
            prompt_version=ctx.config.prompt_version,
            label=payload_label(ctx.vault),
        )
    )
    try:
        out = json.loads(resp.content)
    except ValueError as e:
        raise ModelOutputError("the model did not return JSON") from e
    if not isinstance(out, dict):
        raise ModelOutputError("the model did not return a JSON object")
    return out


def _parse[T: BaseModel](cls: type[T], raw: dict[str, Any]) -> T:
    try:
        return cls.model_validate(raw)
    except ValidationError as e:
        msgs = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:5])
        raise ModelOutputError(msgs) from e


class NodeFn(Protocol):
    def __call__(self, state: AskState, runtime: Runtime[AskContext]) -> dict[str, Any]: ...


def step(name: str) -> Callable[[Callable[[AskState, Rt], dict[str, Any]]], NodeFn]:
    def deco(fn: Callable[[AskState, Rt], dict[str, Any]]) -> NodeFn:
        def run(state: AskState, runtime: Runtime[AskContext]) -> dict[str, Any]:
            ctx = runtime.context
            ctx.emit("step_started", {"step": name})
            try:
                out = fn(state, runtime)
            except AskError as e:
                ctx.emit("step_finished", {"step": name, "ok": False})
                return {"status": "refused", "message": str(e)}
            ctx.emit("step_finished", {"step": name, "ok": True})
            return out

        return run

    return deco


def _actor(ctx: AskContext) -> Actor:
    return ctx.actor


def _as_of(state: AskState) -> date:
    return date.fromisoformat(state["as_of"])


def _interrupt_id(state: AskState, kind: str, key: str) -> str:
    return "int_" + hash_json([state["run_id"], kind, key])[:10]


def _take_response(state: AskState, interrupt_id: str) -> dict[str, Any] | None:
    for r in state.get("responses", []):
        if r.get("interrupt_id") == interrupt_id:
            return r
    return None


def _wait(ctx: AskContext, payload: dict[str, Any]) -> dict[str, Any]:
    if payload["kind"] == "choose_concept" or payload["kind"] == "define_concept":
        ctx.emit(
            "ambiguity",
            {
                "term": payload["term"],
                "candidates": payload["options"],
                "allow_assumption": payload["allow_assumption"],
            },
        )
    ctx.emit("interrupt", payload)
    return {"status": "waiting", "pending": payload}


# 1 ---------------------------------------------------------------------------------------
@step("understand_request")
def understand_request(state: AskState, runtime: Rt) -> dict[str, Any]:
    ctx = runtime.context
    carried = state.get("carry", {}).get("understood")
    if carried is not None:  # a resumed run keeps its first reading of the question
        u = _parse(Understood, carried)
    else:
        prev = state.get("previous")
        raw = _json(
            ctx, "understand_request", question=state["question"], as_of=state["as_of"],
            previous=_previous_view(prev, ctx), datasets=_schema_view(ctx),
        )  # fmt: skip
        u = _parse(Understood, raw)
    if u.kind == "follow_up" and not state.get("previous"):
        raise AskError("there is no earlier answer to follow up on; ask the full question")
    if u.kind == "unsupported":
        raise AskError(u.reason or "I can only read data and describe it; I cannot do that")
    return {
        "understood": u.model_dump(),
        "kind": u.kind,
        "pins": dict(state.get("pins") or {}),
        "assumed": list(state.get("assumed") or []),
        "notes": [],
    }


def _schema_view(ctx: AskContext) -> dict[str, Any]:
    return {
        name: {c: {"role": col.role, "type": col.type} for c, col in ds.columns.items()}
        for name, ds in ctx.semantic.datasets.items()
    }


def _columns(h: dict[str, Any], ctx: AskContext) -> list[str]:
    if "schema" in h:
        return [c["name"] for c in h["schema"]]
    meta = ctx.handles.meta(h["handle"])
    return [c["name"] for c in meta.schema] if meta else []


def _previous_view(prev: dict[str, Any] | None, ctx: AskContext) -> dict[str, Any] | None:
    if not prev:
        return None
    return {
        "question": prev.get("question", ""),
        "queries": prev.get("queries", []),
        "handles": [
            {"handle": h["handle"], "label": h.get("label", ""), "row_count": h["row_count"],
             "columns": _columns(h, ctx)}
            for h in prev.get("handles", [])
        ],
    }  # fmt: skip


def route_after_understand(state: AskState) -> str:
    if state.get("status") == "refused":
        return "finalise"
    return "teach_concept" if state["kind"] == "concept_teaching" else "resolve_terms"


# 2 ---------------------------------------------------------------------------------------
def _spot_terms(ctx: AskContext, question: str, as_of: date) -> list[str]:
    """Deterministic spotting: a visible concept whose name or synonym appears in the question."""
    q = " ".join(normalise(question))
    found = []
    for cv in ctx.registry._usable(ctx.actor, as_of, "exploration", None):
        d = cv.definition
        for name in [d.label, *d.synonyms]:
            n = " ".join(normalise(name))
            if n and re.search(rf"\b{re.escape(n)}\b", q):
                found.append(name)
                break
    return found


def _candidate_options(amb: Ambiguity) -> list[dict[str, Any]]:
    return [{"id": f"{c.scope}:{c.concept_id}@{c.version}", **c.to_dict()} for c in amb.candidates]


@step("resolve_terms")
def resolve_terms(state: AskState, runtime: Rt) -> dict[str, Any]:
    ctx = runtime.context
    as_of = _as_of(state)
    pins = {k: list(v) for k, v in (state.get("pins") or {}).items()}
    assumed = list(state.get("assumed") or [])
    notes: list[str] = list(state.get("notes") or [])
    u = _parse(Understood, state["understood"])
    terms = [(t.text, t.entity) for t in u.terms]
    seen = {" ".join(normalise(t)) for t, _ in terms}
    for spot in _spot_terms(ctx, state["question"], as_of):
        if " ".join(normalise(spot)) not in seen:
            terms.append((spot, None))
            seen.add(" ".join(normalise(spot)))
    fixed = {k: (v[0], int(v[1])) for k, v in (state.get("carry", {}).get("pins") or {}).items()}

    def names_of(source: Any) -> set[str]:
        return {
            " ".join(normalise(n))
            for cid in source
            for cv in _versions(ctx, cid, source[cid])
            for n in [cv.definition.label, *cv.definition.synonyms]
        }

    pinned_names = names_of(pins)
    declared = {" ".join(normalise(t.text)) for t in u.terms}
    replay_names = names_of(fixed) - declared  # a replay does not spot what did not exist then
    for text, entity in terms:
        key = " ".join(normalise(text))
        if key in pinned_names or key in replay_names:  # settled earlier in this conversation
            continue
        iid = _interrupt_id(state, "term", text)
        given = _take_response(state, iid)
        if given is not None and given.get("choice") == "define":
            # the user's own definition wins, and a replay must not find it already stored
            cv = _create_taught(ctx, given.get("definition"), text)
            pins[cv.definition.id] = [cv.scope, cv.version]
            notes.append(f"'{text}' uses your new personal draft concept {cv.ref}")
            continue
        res = ctx.registry.resolve(text, ctx.actor, as_of=as_of, entity=entity, pins=fixed or None)
        if isinstance(res, Resolved):
            cv = res.concept
            pins[cv.definition.id] = [cv.scope, cv.version]
            if res.assumption:
                notes.append(
                    f"'{text}' uses {cv.basis} concept {cv.ref}, not an approved definition"
                )
            if res.note:
                notes.append(res.note)
            continue
        resp = given
        if resp is None and state.get("allow_assumptions") and res.candidates:
            top = res.candidates[0]
            pins[top.concept_id] = [top.scope, top.version]
            assumed.append(top.concept_id)
            notes.append(
                f"ASSUMPTION: '{text}' taken to mean '{top.label}' ({top.definition_text})"
            )
            continue
        if resp is None:
            kind = "choose_concept" if res.candidates else "define_concept"
            prompt = (
                f"'{text}' could mean more than one thing. Which one do you mean?"
                if res.reason == "several"
                else f"I am not sure '{text}' is the same as the nearest defined term. Is it?"
                if res.candidates
                else f"I have no definition for '{text}'. Tell me what it means, or say to proceed without it."
            )
            return _wait(
                ctx,
                {
                    "interrupt_id": iid, "kind": kind, "term": text, "prompt": prompt,
                    "reason": res.reason, "options": _candidate_options(res),
                    "allow_assumption": bool(res.candidates), "preview": None,
                },
            )  # fmt: skip
        choice = resp.get("choice")
        if choice == "cancel":
            raise AskError("cancelled at your request")
        if choice == "assume" and res.candidates:
            top = res.candidates[0]
            pins[top.concept_id] = [top.scope, top.version]
            assumed.append(top.concept_id)
            notes.append(
                f"ASSUMPTION: '{text}' taken to mean '{top.label}' ({top.definition_text})"
            )
        elif choice == "define":
            cv = _create_taught(ctx, resp.get("definition"), text)
            pins[cv.definition.id] = [cv.scope, cv.version]
            notes.append(f"'{text}' uses your new personal draft concept {cv.ref}")
        elif isinstance(choice, str) and choice in {o["id"] for o in _candidate_options(res)}:
            scope, _, rest = choice.partition(":")
            cid, _, ver = rest.partition("@")
            pins[cid] = [scope, int(ver)]
            cv2 = ctx.registry.get(ctx.actor, scope, cid, int(ver))  # type: ignore[arg-type]
            if cv2 is not None and not cv2.governed:
                notes.append(
                    f"'{text}' uses {cv2.basis} concept {cv2.ref}, not an approved definition"
                )
        else:
            raise AskError("that choice does not match any of the options")
    return {
        "pins": pins,
        "assumed": assumed,
        "notes": list(dict.fromkeys(notes)),
        "pending": None,
    }


def _versions(ctx: AskContext, cid: str, pin: list[Any]) -> list[ConceptVersion]:
    cv = ctx.registry.get(ctx.actor, pin[0], cid, int(pin[1]))
    return [cv] if cv else []


def _create_taught(ctx: AskContext, raw: Any, term: str) -> ConceptVersion:
    try:
        t = TeachDraft.model_validate(raw)
        d = ConceptDef(
            id=t.id, entity=t.entity, label=t.label or term, synonyms=t.synonyms,
            description=t.description, expr=t.expr,
        )  # fmt: skip
        have = ctx.registry.get_personal(ctx.actor, d.id, None)
        if have is not None and have.status == "draft" and have.definition == d:
            return have  # the same answer given again, or a replay: no new version
        return ctx.registry.create_draft(ctx.actor, d, "personal")
    except (ValidationError, ConceptError, GovernanceError) as e:
        raise AskError(f"that definition is not usable: {e}") from e


def route_after_resolve(state: AskState) -> str:
    return "finalise" if state.get("status") in ("waiting", "refused") else "plan_query"


# 3 ---------------------------------------------------------------------------------------
def _concept_cards(ctx: AskContext, state: AskState) -> list[dict[str, Any]]:
    cards = []
    for cid, pin in sorted((state.get("pins") or {}).items()):
        for cv in _versions(ctx, cid, pin):
            d = cv.definition
            cards.append(
                {
                    "concept_id": cid, "label": d.label, "entity": d.entity,
                    "basis": "assumed" if cid in (state.get("assumed") or []) else cv.basis,
                    "params": [p.model_dump() for p in d.parameters],
                }
            )  # fmt: skip
    return cards


@step("plan_query")
def plan_query(state: AskState, runtime: Rt) -> dict[str, Any]:
    ctx = runtime.context
    raw = _json(
        ctx, "plan_query", question=state["question"], as_of=state["as_of"],
        datasets=_schema_view(ctx), resolved_concepts=_concept_cards(ctx, state),
        previous=_previous_view(state.get("previous"), ctx), rejected=state.get("feedback", []),
        hard_cap=HARD_CAP,
    )  # fmt: skip
    qs = raw.get("queries")
    if not isinstance(qs, list) or not qs:
        raise ModelOutputError("plan_query returned no queries")
    if len(qs) > ctx.config.max_queries:
        raise AskError(f"at most {ctx.config.max_queries} queries per question")
    try:
        planned = [PlannedQuery.model_validate(q) for q in qs]
    except ValidationError as e:
        msgs = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:4])
        return _retry_or_refuse(state, ctx, f"the query was not in the allowed shape ({msgs})")
    return {"queries": [q.model_dump() for q in planned], "feedback": []}


def _retry_or_refuse(state: AskState, ctx: AskContext, why: str) -> dict[str, Any]:
    rounds = state.get("repair_rounds", 0)
    if rounds < ctx.config.max_repair_rounds:
        return {"feedback": [why], "repair_rounds": rounds + 1, "queries": []}
    raise AskError(f"I could not form a safe query for that: {why}")


def route_after_plan(state: AskState) -> str:
    if state.get("status") == "refused":
        return "finalise"
    return "plan_query" if state.get("feedback") else "validate_and_run"


# 4 ---------------------------------------------------------------------------------------
def _env(state: AskState, ctx: AskContext, used_handles: list[str]) -> PlanEnv:
    as_of = _as_of(state)
    builders: dict[str, Any] = {}
    for cid, pin in (state.get("pins") or {}).items():
        for cv in _versions(ctx, cid, pin):
            builders[cid] = _builder(ctx, cv, as_of, cid in (state.get("assumed") or []))

    def values(handle: str, column: str) -> list[Any]:
        meta = ctx.handles.meta(handle)
        if meta is None or not (meta.owner == ctx.actor.subject or "admin" in ctx.actor.roles):
            raise PlanRejected(f"result {handle} is not available to you")
        if column not in {c["name"] for c in meta.schema}:
            raise PlanRejected(f"result {handle} has no column '{column}'")
        used_handles.append(handle)
        return sorted(
            {r[column] for r in ctx.handles.raw_rows(handle) if r.get(column) is not None}
        )

    return PlanEnv(ctx.semantic, as_of, builders, ctx.vault.lookup, values)


def _builder(ctx: AskContext, cv: ConceptVersion, as_of: date, assumed: bool) -> Any:
    def build(params: dict[str, int]) -> tuple[Any, ConceptUse, str]:
        c = ctx.registry.compile(cv, as_of=as_of, params=params)
        basis = "assumed" if assumed else cv.basis
        use = ConceptUse(cv.definition.id, cv.version, cv.scope, cv.status, basis, c.params, c.text)
        return c.predicate, use, c.entity

    return build


@step("validate_and_run")
def validate_and_run(state: AskState, runtime: Rt) -> dict[str, Any]:
    ctx = runtime.context
    run_id = state["run_id"]
    plans: list[dict[str, Any]] = []
    handles: list[dict[str, Any]] = []
    used: list[str] = []
    env = _env(state, ctx, used)
    planned = [PlannedQuery.model_validate(q) for q in state["queries"]]
    results = []
    for q in planned:
        try:
            p = plan(q.spec, env)
        except PlanRejected as e:
            return _retry_or_refuse(state, ctx, str(e))
        results.append((q, p))
    inherited = any((m := ctx.handles.meta(h)) is not None and m.assumption for h in set(used))
    with ctx.tools.invocation(run_id):
        for i, (q, p) in enumerate(results):
            ir = p.ir
            tool = "query_aggregate" if ir.is_aggregate else "query_rows"
            res = ctx.tools.call(run_id, tool, ir.model_dump(mode="json"), q.label or "ask query")
            if res.evidence_id is None:
                raise AskError(
                    f"the data source did not answer ({res.error_code or res.status}); nothing was shown"
                )
            item = ctx.tools.ledger.get(res.evidence_id)
            rows = ctx.tools.ledger.snapshot(res.evidence_id)
            aliases = {g.replace("@", "_"): g.partition("@")[0] for g in ir.group_by}
            schema = infer_schema(rows, ctx.semantic, ir.entity, aliases)
            assumption = p.assumption or inherited
            basis = "approved"
            if p.concepts:
                order = ["approved", "personal", "draft", "assumed"]
                basis = max((c.basis for c in p.concepts), key=order.index)
            if inherited and basis == "approved":
                basis = "assumed"
            prov = {
                "run_id": run_id, "label": q.label, "tool": tool, "connector": item.connector_id if item else "",
                "query_spec": q.spec.model_dump(mode="json"), "ir": ir.model_dump(mode="json"),
                "compiled_sql": p.sql, "content_hash": item.content_hash if item else "",
                "concepts": [c.__dict__ for c in p.concepts], "definition_basis": basis,
                "assumption": assumption, "as_of": state["as_of"], "rows_scanned": None,
                "truncated": res.truncated, "inherited_from": sorted(set(used)),
            }  # fmt: skip
            meta = ctx.handles.create(
                owner=ctx.actor.subject, run_id=run_id, evidence_id=res.evidence_id, ordinal=i,
                rows=rows, schema=schema, provenance=prov, assumption=assumption,
            )  # fmt: skip
            handles.append({**_slim(meta), "label": q.label})
            plans.append(
                {
                    "label": q.label,
                    "sql": p.sql,
                    "ir": ir.model_dump(mode="json"),
                    "spec": q.spec.model_dump(mode="json"),
                }
            )
    ctx.audit.record(
        "ask.query_run",
        {"run_id": run_id, "by": ctx.actor.subject, "handles": [h["handle"] for h in handles]},
    )
    return {
        "plans": plans, "handles": handles, "feedback": [],
        "assumption": any(h["assumption"] for h in handles),
    }  # fmt: skip


def _slim(m: HandleMeta) -> dict[str, Any]:
    return {
        "handle": m.handle_id, "evidence_id": m.evidence_id, "row_count": m.row_count,
        "assumption": m.assumption, "schema": m.schema,
        "definition_basis": m.provenance.get("definition_basis", "approved"),
    }  # fmt: skip


def route_after_run(state: AskState) -> str:
    if state.get("status") == "refused":
        return "finalise"
    return "plan_query" if state.get("feedback") else "summarise"


# 5 ---------------------------------------------------------------------------------------
@step("summarise")
def summarise(state: AskState, runtime: Rt) -> dict[str, Any]:
    ctx = runtime.context
    out = []
    for h in state["handles"]:
        meta = ctx.handles.meta(h["handle"])
        if meta is None:
            raise AskError("a result expired while the question was being answered")
        out.append(
            {
                "handle": meta.handle_id, "label": h.get("label", ""), "row_count": meta.row_count,
                "assumption": meta.assumption, "schema": [
                    {k: c[k] for k in ("name", "role", "type")} for c in meta.schema
                ],
                "summary": meta.summary,
            }
        )  # fmt: skip
    return {"summaries": out}


# 6 ---------------------------------------------------------------------------------------
@step("choose_views")
def choose_views(state: AskState, runtime: Rt) -> dict[str, Any]:
    ctx = runtime.context
    run_id = state["run_id"]
    summaries = state["summaries"]
    known_ev = {h["evidence_id"] for h in state["handles"]}
    own = {h["handle"] for h in state["handles"]}

    def lookup(h: str) -> HandleMeta | None:
        if h not in own and not _derived_ok(ctx, h, run_id):
            return None
        return ctx.handles.meta(h)

    def evidence_of(h: str) -> str | None:
        m = ctx.handles.meta(h)
        return m.evidence_id if m else None

    raw = _json(
        ctx, "choose_views", question=state["question"], handles=summaries,
        catalogue=P.CATALOGUE, max_views=viewspec.MAX_VIEWS,
    )  # fmt: skip
    try:
        proposals = _parse(ViewsOut, raw).views[: viewspec.MAX_VIEWS]
    except ModelOutputError:
        proposals = []
    specs: list[dict[str, Any]] = []
    for n, prop in enumerate(proposals):
        spec, errs = _finish_view(prop, ctx, state, lookup, evidence_of, known_ev, n)
        if spec is None:  # one repair attempt, then degrade
            fixed = _json(
                ctx,
                "repair_view",
                question=state["question"],
                view=prop,
                errors=errs,
                handles=summaries,
            )
            spec, _ = _finish_view(fixed, ctx, state, lookup, evidence_of, known_ev, n)
        if spec is None:
            main = _main_handle(prop, state)
            meta = ctx.handles.meta(main)
            if meta is None:
                continue
            ctx.audit.record("viewspec.degraded", {"run_id": run_id, "index": n})
            spec = viewspec.degrade_to_table(
                meta,
                run_id=run_id,
                ordinal=n,
                notice="The chart I proposed was not valid, so the result is shown as a table.",
            )
        specs.append(spec)
    if not specs and state["handles"]:
        meta = ctx.handles.meta(state["handles"][0]["handle"])
        if meta is not None:
            specs.append(
                viewspec.degrade_to_table(
                    meta, run_id=run_id, ordinal=0, notice="Shown as a table."
                )
            )
    for s in specs:
        ctx.emit("view_spec", {"spec": s})
    return {"views": specs}


def _derived_ok(ctx: AskContext, h: str, run_id: str) -> bool:
    m = ctx.handles.meta(h)
    return m is not None and m.run_id == run_id and m.owner == ctx.actor.subject


def _main_handle(prop: dict[str, Any], state: AskState) -> str:
    raw = prop.get("data")
    d: dict[str, Any] = raw if isinstance(raw, dict) else {}
    for k in ("handle", "edges", "left"):
        if isinstance(d.get(k), str) and d[k] in {h["handle"] for h in state["handles"]}:
            return str(d[k])
    return str(state["handles"][0]["handle"])


def _finish_view(
    prop: dict[str, Any],
    ctx: AskContext,
    state: AskState,
    lookup: Callable[[str], HandleMeta | None],
    evidence_of: Callable[[str], str | None],
    known_ev: set[str],
    n: int,
) -> tuple[dict[str, Any] | None, list[str]]:
    if not isinstance(prop, dict) or prop.get("kind") not in viewspec.KINDS:
        return None, [f"kind must be one of {list(viewspec.KINDS)}"]
    prop = json.loads(json.dumps(prop))
    if prop["kind"] == "graph":
        _ensure_nodes(prop, ctx, state, n)
    spec = viewspec.complete(
        prop, run_id=state["run_id"], node="choose_views", engine=ctx.engine,
        lookup=lookup, evidence_of=evidence_of, ordinal=n,
    )  # fmt: skip
    errs = viewspec.validate_view_spec(
        spec, lookup, known_ev | {e for e in spec.get("evidence", [])}
    )
    if errs:
        return None, errs
    return spec, []


def derive_nodes(
    edge_schema: list[dict[str, str]], edge_rows: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, str]]] | None:
    """Node rows for an edge result: the first two id columns are the two ends of each edge.

    A node's token family comes from its own row (`node_kind`), because the two ends are
    different kinds of thing (an account and a merchant) and must be masked as such.
    """
    ids = [c for c in edge_schema if c["role"] == "id"][:2]
    if len(ids) < 2:
        return None
    nodes: dict[tuple[str, str], dict[str, Any]] = {}
    for r in edge_rows:
        for c in ids:
            v = r.get(c["name"])
            if v is None:
                continue
            key = (c["surrogate"], v)
            if key not in nodes:
                nodes[key] = {
                    "node_id": v, "node_kind": (c["surrogate"] or "node").lower(), "degree": 0,
                }  # fmt: skip
            nodes[key]["degree"] += 1
    node_rows = [nodes[k] for k in sorted(nodes, key=lambda k: (k[0], str(k[1])))]
    schema = [
        {"name": "node_id", "role": "id", "type": "text", "surrogate": "by:node_kind"},
        {"name": "node_kind", "role": "dimension", "type": "text", "surrogate": ""},
        {"name": "degree", "role": "measure", "type": "integer", "surrogate": ""},
    ]
    return node_rows, schema


def _ensure_nodes(prop: dict[str, Any], ctx: AskContext, state: AskState, n: int) -> None:
    """A graph view names its edge handle; the node handle is derived from it here."""
    data = prop.setdefault("data", {})
    edges = data.get("edges")
    if not isinstance(edges, str) or data.get("nodes"):
        return
    em = ctx.handles.meta(edges)
    if em is None or em.owner != ctx.actor.subject:
        return
    derived = derive_nodes(em.schema, ctx.handles.raw_rows(edges))
    if derived is None:
        return
    node_rows, schema = derived
    meta = ctx.handles.create(
        owner=ctx.actor.subject, run_id=state["run_id"], evidence_id=em.evidence_id,
        ordinal=100 + n, rows=node_rows, schema=schema, assumption=em.assumption,
        provenance={"derived_from": edges, "run_id": state["run_id"], "definition_basis": em.provenance.get("definition_basis", "approved"), "assumption": em.assumption},
    )  # fmt: skip
    data["nodes"] = meta.handle_id


# 7 ---------------------------------------------------------------------------------------
def _template_answer(state: AskState) -> str:
    parts = []
    for s in state["summaries"]:
        label = s.get("label") or "result"
        parts.append(
            f"{label}: {s['row_count']} row{'s' if s['row_count'] != 1 else ''} ({s['handle']})."
        )
    return " ".join(parts)


@step("compose_answer")
def compose_answer(state: AskState, runtime: Rt) -> dict[str, Any]:
    ctx = runtime.context
    summaries = state["summaries"]
    allowed = allowed_numbers(
        summaries, state["question"] + " " + state["as_of"] + " " + " ".join(state.get("notes", []))
    )
    assumptions = list(state.get("notes", []))
    text = ""
    figures: list[dict[str, Any]] = []
    feedback: list[str] = []
    for attempt in range(ctx.config.max_repair_rounds + 1):
        try:
            raw = _json(
                ctx, "compose_answer", question=state["question"], handles=summaries,
                assumptions=assumptions, views=[v["title"] for v in state.get("views", [])],
                rejected=feedback,
            )  # fmt: skip
            cand = _parse(AnswerOut, raw).text.strip()
        except ModelOutputError as e:
            feedback = [str(e)]
            continue
        problems, figures = check_numbers(cand, allowed)
        try:
            ctx.vault.assert_clean(cand)
        except Exception:
            problems.append("the text contains a raw identifier; use tokens")
        if not problems:
            text = cand
            break
        feedback = problems
        ctx.audit.record(
            "ask.citation_check_failed",
            {"run_id": state["run_id"], "attempt": attempt, "problems": problems[:5]},
        )
    if not text:
        text = _template_answer(state)
        figures = check_numbers(text, allowed)[1]
        assumptions.append(
            "the written answer failed the figure check, so a plain summary is shown"
        )
    banner = ""
    if state.get("assumption"):
        banner = (
            "ASSUMPTION: this answer rests on a definition that is not approved ("
            + "; ".join(
                n
                for n in state.get("notes", [])
                if "approved" in n or "ASSUMPTION" in n or "draft" in n or "personal" in n
            )
            + "). It cannot be used for triage or export. "
        )
    full = banner + text
    for chunk in _chunks(full):
        ctx.emit("text_delta", {"text": chunk})
    return {"answer": {"text": full, "figures": figures}, "notes": assumptions}


def _chunks(text: str, size: int = 12) -> list[str]:
    words = text.split(" ")
    return [
        " ".join(words[i : i + size]) + (" " if i + size < len(words) else "")
        for i in range(0, len(words), size)
    ]


# teach -----------------------------------------------------------------------------------
@step("teach_concept")
def teach_concept(state: AskState, runtime: Rt) -> dict[str, Any]:
    ctx = runtime.context
    u = _parse(Understood, state["understood"])
    if u.teach is None:
        raise AskError("I could not tell what definition you meant to teach me")
    iid = _interrupt_id(state, "teach", u.teach.id)
    resp = _take_response(state, iid)
    try:
        d = ConceptDef(
            id=u.teach.id, entity=u.teach.entity, label=u.teach.label, synonyms=u.teach.synonyms,
            description=u.teach.description, expr=u.teach.expr,
        )  # fmt: skip
        pv = ctx.registry.preview(d, as_of=_as_of(state))
    except (ConceptError, ValidationError) as e:
        raise AskError(f"that definition is not usable: {e}") from e
    sample = _preview_sample(ctx, state, d)
    existing = ctx.registry.get_personal(ctx.actor, d.id, None)
    if resp is None:
        cv = (
            existing
            if existing is not None and existing.status == "draft" and existing.definition == d
            else ctx.registry.create_draft(ctx.actor, d, "personal")
        )
        pending = {
            "interrupt_id": iid, "kind": "confirm_concept", "term": d.label,
            "prompt": f"'{d.label}' would select {pv.count} {d.entity}: {pv.text}. Keep it as your personal draft?",
            "options": [{"id": "yes", "label": "Keep as personal draft"}, {"id": "no", "label": "Discard"}],
            "allow_assumption": False,
            "preview": {"count": pv.count, "text": pv.text, "sample": sample, "concept": cv.ref},
        }  # fmt: skip
        out = _wait(ctx, pending)
        out["teach"] = {
            "concept": cv.ref,
            "status": cv.status,
            "scope": cv.scope,
            "count": pv.count,
        }
        return out
    cur = ctx.registry.get_personal(ctx.actor, d.id, None)
    if cur is None:
        raise AskError("the draft is gone")
    if resp.get("choice") in ("yes", True):
        text = (
            f"Saved '{d.label}' as your personal draft ({cur.ref}). It selects {pv.count} {d.entity}. "
            "It is only for your own exploration; answers that use it are marked as assumptions. "
            "An approver has to review it before it can be shared."
        )
        status = "done"
    else:
        ctx.registry.store.set_state(
            cur, status="retired", retired_at=datetime.now(UTC).isoformat(timespec="seconds")
        )
        text = f"Discarded the draft '{d.label}'."
        status = "done"
    ctx.emit("text_delta", {"text": text})
    return {
        "answer": {"text": text, "figures": []}, "status": status, "pending": None,
        "teach": {"concept": cur.ref, "status": "draft" if status == "done" and resp.get("choice") in ("yes", True) else "retired", "scope": "personal", "count": pv.count},
    }  # fmt: skip


def _preview_sample(ctx: AskContext, state: AskState, d: ConceptDef) -> list[dict[str, Any]]:
    cv = ConceptVersion(
        definition=d, version=0, scope="personal", owner_subject=ctx.actor.subject,
        author=ctx.actor.subject, status="draft", created_at="",
    )  # fmt: skip
    comp = ctx.registry.compile(cv, as_of=_as_of(state))
    ir = QueryIR(entity=d.entity, where=comp.predicate, limit=5)
    with ctx.tools.invocation(state["run_id"]):
        res = ctx.tools.call(
            state["run_id"], "query_rows", ir.model_dump(mode="json"), "concept preview"
        )
    if res.evidence_id is None:
        return []
    rows = ctx.tools.ledger.snapshot(res.evidence_id)
    return mask_rows(rows[:5], infer_schema(rows, ctx.semantic, d.entity, {}), ctx.vault)


# 8 ---------------------------------------------------------------------------------------
@step("finalise")
def finalise_step(state: AskState, runtime: Rt) -> dict[str, Any]:
    return {}


def build_output(state: AskState, ctx: AskContext) -> dict[str, Any]:
    status = state.get("status") or "done"
    handles = [
        {
            k: h[k]
            for k in (
                "handle",
                "evidence_id",
                "row_count",
                "assumption",
                "definition_basis",
                "label",
            )
            if k in h
        }
        for h in state.get("handles", [])
    ]
    out = {
        "run_id": state["run_id"],
        "status": status,
        "kind": state.get("kind", ""),
        "answer": state.get("answer") or {"text": state.get("message", ""), "figures": []},
        "views": state.get("views", []),
        "handles": handles,
        "assumption": bool(state.get("assumption")) or bool(state.get("assumed")),
        "notes": state.get("notes", []),
        "pins": state.get("pins", {}),
        "assumed": state.get("assumed", []),
        "queries": [
            {"label": p["label"], "sql": p["sql"], "ir": p["ir"], "spec": p["spec"]}
            for p in state.get("plans", [])
        ],
        "interrupt": state.get("pending") if status == "waiting" else None,
        "teach": state.get("teach"),
        "message": state.get("message", ""),
        "model_id": ctx.model.model_id,
        "prompt_version": ctx.config.prompt_version,
    }
    return out
