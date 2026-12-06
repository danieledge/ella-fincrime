"""The discovery pipeline: deterministic stages first, the model second, nothing activated.

    connect -> introspect -> estimate -> sample -> profile -> relate -> infer -> map
            -> (model) -> validate -> report

Every read goes through the connector's four verbs with the run's limits. The profiles keep
statistics, format masks and salted hash sketches; the sampled rows stay in memory for the
length of the run and are dropped with it. A plain function over stages, not a graph: the
stages are strictly ordered and nothing branches or waits, so a graph engine would only add a
dependency (docs/adr/0061).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

from ella_connector_sdk import ConnectorError, ReadOnlyConnector, WriteCapabilityDetected
from ella_domain import AuditSink
from ella_llm import ChatModelPort
from ella_vault import LeakBlocked, Tokeniser

from . import coverage as cov
from . import quality
from .calibration import calibrate
from .canonical import BY_ID, CATALOGUE, ENTITY_NAME_WORDS, is_critical
from .classify import SHOW_VALUES, classify_column, stricter
from .codes import build_code_list, is_code_like
from .entities import Assignment, assign_columns, embedded_entities, infer_entity
from .introspect import introspect_schema
from .keys import find_joins, key_candidates
from .llm import apply_llm, run_llm
from .matching import MIN_CANDIDATE, NAME_ONLY_CEILING, Col, ObjCtx, propose_transform
from .model import (
    Alternative,
    CodeList,
    Decision,
    Evidence,
    FieldProposal,
    JoinCandidate,
    KeyCandidate,
    LinkProposal,
    ObjectEntity,
    ObjectProfile,
    ObjectProposal,
    ObjectSchema,
    PiiFinding,
    Progress,
    QueryLogEntry,
    RunResult,
    SamplingLimits,
    ScopeSpec,
    VolumeEstimate,
)
from .privacy import LeakGate, card, safe_name
from .profile import ColumnData, apply_personal_bucketing, profile_column
from .sampling import BudgetExhausted, CircuitOpen, Sampler, flatten
from .scope import analyse, scope_of
from .text import has_token, name_similarity
from .validation import apply_validation, validate_all

Row = dict[str, Any]
TIME_AVOID = (
    "load",
    "etl",
    "ingest",
    "updated",
    "modified",
    "batch",
    "audit",
    "loaded",
    "insert",
    "refresh",
)
NEEDS_YOU_BELOW = 0.8
CRITICAL_CONF = 0.9
TOP_K = 3
PROBE_ROWS = 60
_TIME_SYNS = tuple(s for a in CATALOGUE if a.role == "time" for s in a.synonyms)


class RunCancelled(Exception):
    pass


@dataclass
class PipelineInput:
    connector: ReadOnlyConnector
    connector_id: str
    scope: ScopeSpec
    limits: SamplingLimits = field(default_factory=SamplingLimits)
    model: ChatModelPort | None = None
    audit: AuditSink | None = None
    tokeniser: Tokeniser | None = None
    run_id: str = "run"
    salt: bytes = b"ella-discovery"
    on_progress: Callable[[Progress], None] | None = None
    cancelled: Callable[[], bool] = lambda: False
    needs_you_below: float = NEEDS_YOU_BELOW
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep


# ---- helpers -------------------------------------------------------------------------------
def _norm(path: str) -> str:
    return path.replace("[]", "")


def _has_nested(rows: list[Row]) -> bool:
    for r in rows[:50]:
        for v in r.values():
            if isinstance(v, dict) or (isinstance(v, list) and any(isinstance(x, dict) for x in v)):
                return True
    return False


def pick_time_field(cols: dict[str, Any]) -> str | None:
    best: tuple[float, str | None] = (0.0, None)
    for path, p in cols.items():
        dateish = p.inferred in {"date", "datetime"} or any(
            f in p.flags for f in ("epoch_s_like", "epoch_ms_like")
        )
        if not dateish or p.distinct < 3:
            continue
        s = (
            name_similarity(path, _TIME_SYNS)
            + (0.15 if p.inferred in {"date", "datetime"} else 0.0)
            + 0.1 * p.uniqueness
        )
        if has_token(path, TIME_AVOID):
            s *= 0.2
        if p.constant:
            s *= 0.3
        if s > best[0]:
            best = (s, path)
    return best[1] if best[0] >= 0.2 else None


def _as_date(v: Any) -> date | None:
    if v is None:
        return None
    if isinstance(v, int | float):
        secs = float(v) / (1000 if float(v) > 1e11 else 1)
        try:
            return datetime.fromtimestamp(secs, UTC).date()
        except (OverflowError, OSError, ValueError):
            return None
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def _freshness(prof: Any, as_of: date) -> tuple[str | None, str | None, float | None]:
    if prof is None or prof.max is None:
        return None, None, None
    hi, lo = _as_date(prof.max), _as_date(prof.min)
    return (
        lo.isoformat() if lo else None,
        hi.isoformat() if hi else None,
        float((as_of - hi).days) if hi else None,
    )


def _short(ev: list[Evidence], n: int = 3) -> list[str]:
    return [e.text for e in ev if e.polarity == "for"][:n]


# ---- the run -------------------------------------------------------------------------------
def run_pipeline(inp: PipelineInput) -> RunResult:
    started = inp.clock()
    lim = inp.limits
    as_of = date.fromisoformat(inp.scope.as_of) if inp.scope.as_of else datetime.now(UTC).date()
    log: list[QueryLogEntry] = []
    sampler = Sampler(inp.connector, lim, clock=inp.clock, sleep=inp.sleep, on_query=log.append)
    gate = LeakGate(inp.audit, inp.run_id)
    done: list[str] = []
    gaps: list[str] = []
    assumptions: list[str] = [
        "Every figure is measured on a bounded sample, newest rows first, not on the whole source.",
        "Uniqueness and join containment hold for the sample and may not hold for every row.",
    ]
    open_items: list[str] = []

    def stage(name: str, msg: str = "") -> None:
        if inp.cancelled():
            raise RunCancelled(name)
        if inp.on_progress:
            inp.on_progress(
                Progress(
                    stage=name,
                    done=list(done),
                    queries=sampler.queries,
                    rows=sampler.rows,
                    elapsed_s=round(inp.clock() - started, 2),
                    message=msg,
                )
            )
        done.append(name)

    # 1. connect: privilege status, never a write attempt --------------------------------
    stage("connect", "checking read-only status")
    st = inp.connector.status
    if not st.usable:
        raise WriteCapabilityDetected(list(st.privileges))
    privilege = {
        "state": st.state,
        "write_access": st.write_access,
        "privileges": list(st.privileges),
        "acknowledged_by": st.acknowledged_by,
        "verified": st.verified,
        "banner": st.banner,
    }
    if st.write_access:
        open_items.append(
            "The source account has write capability; an administrator acknowledged it"
            + (f" ({st.acknowledged_by})" if st.acknowledged_by else "")
            + ". Discovery still only reads."
        )
    if not st.verified:
        open_items.append(
            "Privileges of the source account could not be inspected: read-only is attested, not verified."
        )
    if inp.audit:
        inp.audit.record(
            "discovery.connect",
            {
                "run_id": inp.run_id,
                "connector": inp.connector_id,
                "state": st.state,
                "write_access": st.write_access,
                "verified": st.verified,
            },
        )

    # 2. introspect ----------------------------------------------------------------------
    stage("introspect", "reading schema through describe")
    snap = introspect_schema(inp.connector, inp.scope, inp.connector_id)
    gaps.extend(snap.gaps)
    visible = [o for o in snap.objects if o.visible]

    # 3. estimate ------------------------------------------------------------------------
    stage("estimate", "sizing the run")
    vol = VolumeEstimate()
    for o in visible:
        if o.row_estimate is None and o.kind not in {"view", "synonym"}:
            o.row_estimate = sampler.count("estimate", o.name)
            o.row_estimate_basis = "count aggregate" if o.row_estimate is not None else ""
        per = (
            min(lim.rows_per_object, 200) if o.kind in {"view", "synonym"} else lim.rows_per_object
        )
        vol.objects[o.name] = {
            "kind": o.kind,
            "columns": len(o.fields),
            "rows_estimate": o.row_estimate,
            "basis": o.row_estimate_basis,
            "rows_planned": per * (2 if lim.strata > 1 else 1),
            "queries_planned": 1 + lim.strata,
            "flags": o.flags,
        }
        vol.rows_planned += per * (2 if lim.strata > 1 else 1) + PROBE_ROWS
        vol.queries_planned += 1 + lim.strata
    vol.queries_planned += min(12, max(0, len(visible) * 2))
    vol.note = (
        "Planned queries are bounded; the source is never scanned. Rows are the most that will be read, "
        "and most sources return fewer."
    )

    # 4. sample + 5. profile -------------------------------------------------------------
    stage("sample", "reading bounded samples")
    profiles: dict[str, ObjectProfile] = {}
    data: dict[str, dict[str, ColumnData]] = {}
    pii: dict[str, dict[str, PiiFinding]] = {}
    rows_by_obj: dict[str, list[Row]] = {}
    keys: dict[str, list[KeyCandidate]] = {}
    schemas = {o.name: o for o in visible}
    circuit_open = False
    for o in visible:
        if circuit_open:
            gaps.append(f"{o.name}: not sampled (the source stopped answering)")
            continue
        try:
            _sample_and_profile(o, sampler, lim, inp, as_of, profiles, data, pii, rows_by_obj, gaps)
        except CircuitOpen:
            circuit_open = True
            gaps.append(f"{o.name}: not sampled (three source calls in a row failed)")
        except BudgetExhausted as e:
            gaps.append(f"{o.name}: not sampled ({e})")
            circuit_open = True  # the budget is shared: nothing further can be read
        if o.name in profiles and any(x.get("note") == "budget" for x in profiles[o.name].strata):
            open_items.append(
                f"{o.name}: sampled only in part because the run's budget (queries, rows or time) "
                "ran out; figures describe a smaller sample than planned."
            )
        for kc in key_candidates(o, profiles[o.name]) if o.name in profiles else []:
            keys.setdefault(o.name, []).append(kc)
    if circuit_open:
        open_items.append(
            "The run stopped early on a budget or a failing source; objects listed under gaps were not sampled."
        )

    # 6. relate: keys and joins -----------------------------------------------------------
    stage("relate", "looking for keys and joins")
    try:
        joins = find_joins(
            {n: schemas[n] for n in profiles},
            profiles,
            data,
            keys,
            None if circuit_open else sampler,
        )
    except (BudgetExhausted, CircuitOpen):
        joins = []
        gaps.append("join probing stopped on a budget")

    # 7. infer entity types ---------------------------------------------------------------
    stage("infer", "inferring entity types")
    ctxs: dict[str, ObjCtx] = {}
    for n, prof in profiles.items():
        cols = {p: Col(n, p, cp, data[n][p], pii[n][p]) for p, cp in prof.columns.items()}
        declared = schemas[n].key or (schemas[n].primary_key[0] if schemas[n].primary_key else None)
        ctxs[n] = ObjCtx(
            n,
            cols,
            declared_key=declared if declared in cols else None,
            key_fields=[k.field for k in keys.get(n, [])],
            limits=lim,
        )
    entities: dict[str, ObjectEntity] = {
        n: infer_entity(c, schemas[n].row_estimate) for n, c in ctxs.items()
    }
    for n, c in ctxs.items():
        c.joins = [j for j in joins if j.child_object == n]

        def entity_of(name: str, _e: dict[str, ObjectEntity] = entities) -> str | None:
            return _e[name].entity if name in _e else None

        c.entity_of = entity_of

        def key_of(name: str, _c: dict[str, ObjCtx] = ctxs) -> str | None:
            o = _c.get(name)
            return (o.declared_key or (o.key_fields[0] if o.key_fields else None)) if o else None

        c.key_of = key_of

    # 8. map -----------------------------------------------------------------------------
    stage("map", "proposing field mappings")
    proposals: list[FieldProposal] = []
    objects: list[ObjectProposal] = []
    codes: list[CodeList] = []
    for n, ent in entities.items():
        ctx = ctxs[n]
        groups = analyse(ctx, ent.entity)
        scopes = scope_of(groups)
        for gp in groups:
            for m in gp.members:
                if gp.verdict != "own" and gp.entity:
                    ctx.cols[m].foreign = gp.entity  # the name of a copy speaks for the copy
        main = (
            assign_columns(ctx, ent.entity, scopes)
            if ent.entity
            else [Assignment(c, [], None) for c in ctx.cols.values()]
        )
        uncertain = ent.needs_you  # before a denormalised object is flagged for being one
        emb = embedded_entities(ctx, ent.entity, main)
        copied = sorted({g.entity for g in groups if g.verdict == "copy" and g.entity} - set(emb))
        emb = [*emb, *copied]
        if emb:
            ent = ent.model_copy(update={"secondary": emb, "denormalised": True, "needs_you": True})
            entities[n] = ent
        plan: list[tuple[str | None, bool, str]] = [(ent.entity, True, "")]
        plan += [
            (
                s,
                False,
                f"denormalised: {s} attributes are embedded in {n}; a second dataset cannot be projected from it in v1",
            )
            for s in emb
        ]
        for entity, primary, reason in plan:
            if primary:
                asg = main
            else:
                members = {
                    m
                    for g in groups
                    if g.entity == entity and g.verdict != "own"
                    for m in g.members
                }
                for col_ in ctx.cols.values():
                    col_.foreign = ""  # read as the copy's own entity: its names speak for it
                asg = assign_columns(ctx, entity, only=members or None)
            ps = [_proposal(a, ctx, entity, primary, lim, inp, codes) for a in asg]
            if primary and uncertain:
                # the object's own type is in doubt, so none of its fields is settled
                note = f"object type uncertain: {n} may not be {entity}"
                ps = [
                    q.model_copy(update={"needs_you": True, "flags": [*q.flags, note]})
                    if q.target
                    else q
                    for q in ps
                ]
            if entity is None:
                ps = []  # reference data or unknown: inventoried in the dictionary, no field proposals
            proposals.extend(ps)
            keyf = next((p.source_field for p in ps if p.target and BY_ID[p.target].key), None)
            timef = (
                next(
                    (
                        p.source_field
                        for p in ps
                        if p.target and BY_ID[p.target].role == "time" and BY_ID[p.target].critical
                    ),
                    None,
                )
                or profiles[n].time_field
            )
            objects.append(
                ObjectProposal(
                    object=n,
                    entity=entity,
                    kind=schemas[n].kind,
                    key_field=keyf,
                    time_field=timef,
                    needs_you=ent.needs_you or not primary or entity is None,
                    flags=[*schemas[n].flags, *profiles[n].flags],
                    executable=primary and entity is not None,
                    reason=reason or ("reference data or not recognised" if entity is None else ""),
                )
            )
    # code lists for columns that did not get a mapping proposal but look like codes
    mapped_cols = {(p.object, p.source_field) for p in proposals if p.target}
    for n, prof in profiles.items():
        for path, cp in prof.columns.items():
            if (n, path) in mapped_cols or not is_code_like(cp, lim):
                continue
            if not any(c.object == n and c.field == path for c in codes):
                codes.append(
                    build_code_list(
                        n, path, cp, data[n][path].counts, pii[n][path], None, lim, inp.tokeniser
                    )
                )

    # one proposal list per object for the model and the reports
    props_by_obj: dict[str, list[FieldProposal]] = {}
    for p in proposals:
        props_by_obj.setdefault(p.object, []).append(p)

    # 9. model: rank and explain within the shortlist -------------------------------------
    llm_info: dict[str, Any] = {"used": False}
    if inp.model is not None and proposals:
        stage("model", "asking the model for a second opinion on tokenised cards")
        for c in ctxs.values():
            for col in c.cols.values():
                if col.pii.data_class not in SHOW_VALUES:
                    # numbers of a class whose quantiles are sent on purpose are not looked for
                    numeric_ok = col.pii.data_class in {
                        "amount",
                        "category",
                        "unknown",
                        "free_text",
                    }
                    gate.learn(
                        [
                            v
                            for v in col.data.values
                            if not (numeric_ok and isinstance(v, int | float))
                        ]
                    )
        for cl in codes:
            gate.allow([v.value for v in cl.values])
        objs_payload: list[dict[str, Any]] = []
        for n, ent in entities.items():
            ps = [p for p in props_by_obj.get(n, []) if p.entity == ent.entity]
            if not ps:
                continue
            cl_by = {cl.field: cl for cl in codes if cl.object == n}
            cs: list[tuple[str, dict[str, Any]]] = []
            for p in ps:
                shortlist = (
                    [{"target": p.target, "score": p.confidence, "evidence": _short(p.evidence)}]
                    if p.target
                    else []
                )
                shortlist += [
                    {"target": a.target, "score": a.score, "evidence": []}
                    for a in p.alternatives
                    if a.target
                ]
                cs.append(
                    (
                        p.key,
                        card(
                            p.source_field,
                            profiles[n].columns[p.source_field],
                            pii[n][p.source_field],
                            cl_by.get(p.source_field),
                            shortlist,
                            sensitive_terms=inp.scope.sensitive_terms,
                            tokeniser=inp.tokeniser,
                        ),
                    )
                )
            objs_payload.append(
                {
                    "object": n,
                    "safe_name": safe_name(n, inp.scope.sensitive_terms, inp.tokeniser),
                    "entity_scores": [
                        {"entity": x.entity, "score": x.score} for x in ent.scores[:3]
                    ],
                    "cards": cs,
                }
            )
        try:
            out = run_llm(
                inp.model, run_id=inp.run_id, objects=objs_payload, gate=gate, audit=inp.audit
            )
            ent_map = dict(entities)
            proposals = apply_llm(proposals, ent_map, out)
            entities = ent_map
            llm_info = {
                "used": True,
                "model": inp.model.model_id,
                "calls": out.calls,
                "rejected": out.rejected,
                "answers": len(out.fields),
                "errors": out.errors[:5],
            }
        except LeakBlocked as e:
            llm_info = {"used": False, "blocked": str(e)}
            open_items.append(
                "The model step was blocked by the leak gate and skipped; deterministic proposals stand."
            )
        if inp.audit:
            inp.audit.record(
                "discovery.llm",
                {"run_id": inp.run_id, **{k: v for k, v in llm_info.items() if k != "errors"}},
            )

    # links ---------------------------------------------------------------------------------
    target_of = {(p.object, p.source_field): p.target for p in proposals if p.target}
    links: list[LinkProposal] = []
    for j in joins:
        ca, pa = (
            target_of.get((j.child_object, j.child_field)),
            target_of.get((j.parent_object, j.parent_field)),
        )
        if ca and pa and BY_ID[ca].ref == pa:
            j.canonical = f"{ca} -> {pa}"
            links.append(
                LinkProposal(
                    child=ca,
                    parent=pa,
                    containment=j.containment,
                    cardinality=j.cardinality,
                    evidence=f"{j.containment * 100:.0f}% of {j.probed or 'sampled'} child values found in the parent ({j.method})",
                )
            )
    have = {(lk.child, lk.parent) for lk in links}
    for a in CATALOGUE:
        linked = (
            a.ref
            and any(p.target == a.id for p in proposals)
            and any(p.target == a.ref for p in proposals)
        )
        if linked and (a.id, a.ref) not in have:
            open_items.append(
                f"No join evidence for {a.id} -> {a.ref}: sampled values do not overlap, or the parent was not probed."
            )

    # 10. validate ------------------------------------------------------------------------
    stage("validate", "validating proposals against the source")
    partial = RunResult(
        schema_snapshot=snap,
        privilege=privilege,
        profiles=profiles,
        pii=pii,
        entities=list(entities.values()),
        objects=objects,
        proposals=proposals,
        links=links,
        codes=codes,
        joins=joins,
    )
    val: dict[str, Any] = {}
    if not circuit_open:
        # on the run's own budget: the checks are source queries like any other, so they count
        # against the query and row caps and wait out the throttle
        val, _ = validate_all(
            inp.connector, partial, inp.connector_id, inp.run_id, inp.scope.datasets, lim,
            sampler=sampler,
        )  # fmt: skip
        if (
            sampler.queries >= lim.max_queries
            or sampler.rows >= lim.max_rows_total
            or sampler.elapsed > lim.timeout_s
        ):
            open_items.append(
                "The run's budget ran out during validation, so some mappings were not checked "
                "against the source and carry no validation result."
            )
    proposals = apply_validation(proposals, val)
    proposals = [_finalise(p, inp.needs_you_below) for p in proposals]

    # 11. report: quality, coverage, freshness -------------------------------------------
    stage("report", "scoring quality and coverage")
    dq_objs = []
    for n, prof in profiles.items():
        ent = entities[n]
        ps = [p for p in proposals if p.object == n and p.entity == ent.entity and p.target]
        dq_objs.append(quality.score_object(prof, ent, ps, joins, rows_by_obj.get(n, []), as_of))
    dq = quality.report(dq_objs, as_of)
    for n, prof in profiles.items():
        for path, cp in prof.columns.items():
            if cp.possibly_masked:
                gaps.append(
                    f"{n}.{path}: no value returned; unpopulated, or hidden from this credential (field-level security)"
                )
    for o in snap.objects:
        if o.visible and not rows_by_obj.get(o.name) and o.name in profiles:
            open_items.append(
                f"{o.name}: no rows came back. It may be empty or unreadable by this credential."
            )
    _strip_sketches(profiles, pii, keys, joins)
    result = RunResult(
        schema_snapshot=snap,
        privilege=privilege,
        volume=vol,
        profiles=profiles,
        pii=pii,
        entities=list(entities.values()),
        objects=objects,
        proposals=proposals,
        links=links,
        keys=[k for ks in keys.values() for k in ks],
        joins=joins,
        codes=codes,
        dq=dq,
        query_log=log,
        needs_you_below=inp.needs_you_below,
    )
    # open items and assumptions drawn from the proposals
    _notes(result, assumptions, open_items)
    for o in snap.objects:
        if o.visible and o.kind in {"view", "synonym"}:
            assumptions.append(
                f"{o.name} is a {o.kind}: base tables are not visible, and its cost on the source is unknown."
            )
    twin: dict[str, list[str]] = {}
    for op in objects:
        if op.entity and op.executable:
            twin.setdefault(op.entity, []).append(op.object)
    for ent_name, names in twin.items():
        if len(names) > 1:
            open_items.append(
                f"{', '.join(names)} all look like {ent_name}; only the first with accepted fields is used. Decide which one is authoritative."
            )
    result.assumptions = list(dict.fromkeys(assumptions))
    result.open_items = list(dict.fromkeys(open_items))
    result.gaps = list(dict.fromkeys(gaps))
    result.llm = llm_info
    result.coverage = cov.evaluate(coverage_view(result, {}, "proposed"))
    result.stats = {
        "queries": sampler.queries,
        "rows_read": sampler.rows,
        "elapsed_s": round(inp.clock() - started, 2),
        "objects": len(snap.objects),
        "objects_visible": len(visible),
        "fields": sum(len(p.columns) for p in profiles.values()),
        "proposals": len(proposals),
        "mapped": sum(1 for p in proposals if p.target),
        "needs_you": sum(1 for p in proposals if p.needs_you and p.target),
    }
    done.append("report")
    if inp.on_progress:
        inp.on_progress(
            Progress(
                stage="done",
                done=list(done),
                queries=sampler.queries,
                rows=sampler.rows,
                elapsed_s=round(inp.clock() - started, 2),
                message="finished",
            )
        )
    return result


# ---- sampling and profiling for one object -------------------------------------------------
def _sample_and_profile(
    o: ObjectSchema,
    sampler: Sampler,
    lim: SamplingLimits,
    inp: PipelineInput,
    as_of: date,
    profiles: dict[str, ObjectProfile],
    data: dict[str, dict[str, ColumnData]],
    pii: dict[str, dict[str, PiiFinding]],
    rows_by_obj: dict[str, list[Row]],
    gaps: list[str],
) -> None:
    light = o.kind in {"view", "synonym"}
    saved = sampler.limits
    if light:
        sampler.limits = lim.model_copy(
            update={"rows_per_object": min(lim.rows_per_object, 200), "strata": 1}
        )
    try:
        probe_rows: list[Row] = []
        try:
            from ella_connector_sdk import SearchRequest

            probe_rows, _ = sampler.search(
                "probe",
                SearchRequest(
                    dataset=o.name, limit=min(PROBE_ROWS, sampler.limits.rows_per_object)
                ),
                "first rows, to find the time field",
            )
        except (CircuitOpen, BudgetExhausted):
            raise
        except ConnectorError as e:
            gaps.append(f"{o.name}: could not be read ({type(e).__name__})")
        nested = _has_nested(probe_rows)
        if nested:
            probe_rows = [flatten(r) for r in probe_rows]
        decl = {_norm(f.path): f.type for f in o.fields}
        names = (
            list(dict.fromkeys([*(k for r in probe_rows for k in r), *(f.path for f in o.fields)]))
            if nested
            else [f.path for f in o.fields]
        )
        if nested:  # keep arrays under their flattened name; drop container paths
            names = [
                n
                for n in names
                if not any(m.startswith(n + ".") or m.startswith(n + "[]") for m in names if m != n)
            ]
        pre = {
            p: profile_column(p, decl.get(_norm(p), "?"), probe_rows, salt=inp.salt, as_of=as_of)[0]
            for p in names
        }
        tf = pick_time_field(pre)
        kf = o.key or next(
            (
                k.field
                for k in key_candidates(
                    o, ObjectProfile(object=o.name, sampled_rows=len(probe_rows), columns=pre)
                )
            ),
            None,
        )
        top_names = {f.path for f in o.fields}
        rows, strata = sampler.sample_object(
            o, tf if tf in top_names else None, kf if kf in top_names else None
        )
        if not rows:
            rows = probe_rows
        elif nested or _has_nested(rows):
            rows = [flatten(r) for r in rows]
            nested = True
    finally:
        sampler.limits = saved
    rows_by_obj[o.name] = rows
    colprofs: dict[str, Any] = {}
    cdata: dict[str, ColumnData] = {}
    pf: dict[str, PiiFinding] = {}
    for p in names:
        cp, cd = profile_column(p, decl.get(_norm(p), "?"), rows, salt=inp.salt, as_of=as_of)
        finding = classify_column(p, cp, cd)
        cp = apply_personal_bucketing(cp, finding.data_class)
        if finding.data_class in SHOW_VALUES:
            cp = cp.model_copy(
                update={
                    "top_values": [
                        (v, n) for v, n in cd.counts.most_common(10) if n >= lim.top_k_min_freq
                    ]
                }
            )
        else:
            cp = cp.model_copy(
                update={"top_values_withheld": f"field class is {finding.data_class}"}
            )
        colprofs[p], cdata[p], pf[p] = cp, cd, finding
    tfp = colprofs.get(tf) if tf else None
    tmin, tmax, fresh = _freshness(tfp, as_of)
    flags: list[str] = []
    ccy = [p for p, c in colprofs.items() if (c.iso_currency_rate or 0) >= 0.8 and c.distinct <= 40]
    if ccy and colprofs[ccy[0]].distinct > 1:
        flags.append(
            f"multiple currencies in {ccy[0]}: {colprofs[ccy[0]].distinct} codes; amounts are not comparable without conversion"
        )
    if any(c.inferred == "datetime" and (c.has_offset_rate or 0) < 0.5 for c in colprofs.values()):
        flags.append("timestamps without an offset: the time zone is assumed")
    if any((c.has_offset_rate or 0) >= 0.5 for c in colprofs.values()):
        flags.append("timestamps carry offsets: the local date of each record is kept")
    if any("epoch" in "".join(c.flags) for c in colprofs.values()):
        flags.append("epoch timestamps: read as UTC")
    if tf is None:
        flags.append("no time field found: sampled by key, freshness unknown")
    profiles[o.name] = ObjectProfile(
        object=o.name,
        sampled_rows=len(rows),
        strata=strata,
        columns=colprofs,
        time_field=tf,
        time_min=tmin,
        time_max=tmax,
        freshness_days=fresh,
        row_estimate=o.row_estimate,
        flags=flags,
    )
    data[o.name], pii[o.name] = cdata, pf


def _strip_sketches(
    profiles: dict[str, ObjectProfile],
    pii: dict[str, dict[str, PiiFinding]],
    keys: dict[str, list[KeyCandidate]],
    joins: list[JoinCandidate],
) -> None:
    """Hash sketches were needed to find joins. Keep them only where a later cross-source link
    may need them: key candidates, join columns and identifier-like fields. A sketch of a
    personal column is dropped, so the stored profile cannot be used to test guessed values."""
    need = {(k.object, k.field) for ks in keys.values() for k in ks}
    need |= {(j.child_object, j.child_field) for j in joins} | {
        (j.parent_object, j.parent_field) for j in joins
    }
    keep_class = {"identifier", "category", "amount", "date"}
    for n, prof in profiles.items():
        for path, cp in list(prof.columns.items()):
            cls = pii[n][path].data_class
            if (cp.sketch and not ((n, path) in need or cls in keep_class)) or cls in {
                "name",
                "contact",
                "address",
                "document_id",
                "date_of_birth",
                "special",
                "secret",
                "free_text",
            }:
                prof.columns[path] = cp.model_copy(update={"sketch": []})


# ---- one proposal --------------------------------------------------------------------------
def _proposal(
    a: Assignment,
    ctx: ObjCtx,
    entity: str | None,
    primary: bool,
    lim: SamplingLimits,
    inp: PipelineInput,
    codes: list[CodeList],
) -> FieldProposal:
    col = a.col
    obj, data, pf = ctx.name, a.col.data, a.col.pii
    key = f"{obj}::{col.path}" + ("" if primary else f"@{entity}")
    masks = [m for m, _ in col.prof.masks[:3]]
    if a.chosen is None:
        top = a.ranked[0] if a.ranked else None
        named = next((x for x in a.ranked if x.parts.get("name", 0.0) >= 0.6), None)
        if named is not None and not any(f.startswith("copy of") for f in a.flags):
            a.flags.append(
                f"named like {named.attr.name} but the values do not fit it: left unmapped"
            )
        return FieldProposal(
            key=key,
            object=obj,
            source_field=col.path,
            entity=entity,
            target=None,
            confidence=round(1 - calibrate(top.raw), 4) if top else 0.9,
            raw_score=top.raw if top else 0.0,
            band="high" if not top or top.raw < MIN_CANDIDATE else "low",
            needs_you=bool(top and top.raw >= MIN_CANDIDATE)
            or named is not None
            or any(f.startswith(("copy of", "scope unclear")) for f in a.flags),
            critical=False,
            pii_class=pf.data_class,
            alternatives=[
                Alternative(target=s.attr.id, score=calibrate(s.raw))
                for s in a.ranked[:TOP_K]
                if s.raw >= 0.15
            ],
            masked_samples=masks,
            flags=a.flags,
            evidence=[
                Evidence(
                    id=f"PF-{obj}.{col.path}#none",
                    kind="name",
                    text="no canonical attribute fits well enough",
                    weight=0.0,
                )
            ],
        )
    s = a.chosen
    attr = s.attr
    adj = s.raw * (0.75 + 0.25 * min(1.0, a.margin / 0.3))
    if a.contested:
        adj *= 0.85
    conf = calibrate(adj)
    if "evidence is the name only" in s.flags:
        conf = min(conf, NAME_ONLY_CEILING)  # a name alone never reaches the bulk-accept floor
    tr, tev, tfl = propose_transform(col, attr, ctx, list(s.flags))
    flags = [*a.flags, *(f for f in s.flags if f != "minor_units"), *tfl]
    unmapped_share = 0.0
    if attr.value_kind in {"enum", "iso_country", "iso_currency"} or attr.enum:
        cl = build_code_list(obj, col.path, col.prof, data.counts, pf, attr, lim, inp.tokeniser)
        codes.append(cl)
        unmapped_share = cl.unmapped_share
        if cl.unmapped_share > 0 and attr.value_kind == "enum":
            flags.append(
                f"unknown enumeration: {cl.unmapped_share * 100:.1f}% of rows hold codes with no canonical meaning"
            )
    pcls = (
        stricter(pf.data_class, attr.data_class) if attr.data_class != "category" else pf.data_class
    )
    alts = [
        Alternative(target=x.attr.id, score=calibrate(x.raw))
        for x in a.ranked
        if x.attr.id != attr.id and x.raw >= 0.15
    ][:TOP_K]
    return FieldProposal(
        key=key,
        object=obj,
        source_field=col.path,
        entity=entity,
        target=attr.id,
        confidence=conf,
        raw_score=round(adj, 4),
        band="high" if conf >= 0.85 else ("medium" if conf >= 0.6 else "low"),
        needs_you=False,
        critical=is_critical(attr),
        pii_class=pcls,
        transform=tr,
        evidence=[*s.evidence, *tev],
        alternatives=alts,
        masked_samples=masks,
        flags=list(dict.fromkeys(flags)),
        unmapped_share=unmapped_share,
    )


def _finalise(p: FieldProposal, below: float) -> FieldProposal:
    """Set the needs-you flag once validation and the model have had their say."""
    if not p.target:
        return p
    hard = any(
        f.startswith(
            (
                "unknown enumeration",
                "minor units without",
                "integer-only",
                "validation failed",
                "model ",
                "best fit",
                "look-alike name",
                "constant value",
                "signals disagree",
                "competes with",
                "scope unclear",
                "copy of",
                "object type uncertain",
            )
        )
        or "almost as well" in f
        for f in p.flags
    )
    needs = p.needs_you or p.confidence < below or hard
    if p.critical and (p.confidence < CRITICAL_CONF or p.flags):
        needs = True
    return p.model_copy(
        update={
            "needs_you": needs,
            "band": "high"
            if p.confidence >= 0.85
            else ("medium" if p.confidence >= 0.6 else "low"),
        }
    )


# ---- notes ---------------------------------------------------------------------------------
def _notes(result: RunResult, assumptions: list[str], open_items: list[str]) -> None:
    for p in result.proposals:
        if not p.target:
            continue
        for f in p.flags:
            if f.startswith("timestamps carry no offset"):
                assumptions.append(
                    f"{p.object}.{p.source_field}: no time zone stored; dates are taken as written."
                )
            elif f.startswith("minor units without"):
                assumptions.append(
                    f"{p.object}.{p.source_field}: minor units with no currency field; exponent 2 assumed."
                )
            elif f.startswith("epoch"):
                assumptions.append(f"{p.object}.{p.source_field}: {f}")
            elif f.startswith("integer-only"):
                open_items.append(
                    f"{p.object}.{p.source_field}: whole-number amounts; confirm whether they are minor units."
                )
            elif f.startswith("unknown enumeration"):
                open_items.append(f"{p.object}.{p.source_field}: {f}.")
            elif "almost as well" in f:
                open_items.append(f"{p.object}.{p.source_field}: {f}; choose one.")
            elif f.startswith("validation failed"):
                open_items.append(f"{p.object}.{p.source_field}: {f}")
    for cl in result.codes:
        if cl.unmapped:
            open_items.append(
                f"{cl.object}.{cl.field}: codes with no canonical meaning: {', '.join(cl.unmapped[:8])}."
            )
    for op in result.objects:
        if op.entity and not op.executable and op.reason:
            open_items.append(f"{op.object}: {op.reason}.")
        if op.entity is None:
            open_items.append(
                f"{op.object}: not recognised as a canonical entity; treated as reference data until you say otherwise."
            )
    crit_missing = [
        a.id
        for a in CATALOGUE
        if a.critical
        and a.entity in {"customers", "accounts", "transactions"}
        and not any(p.target == a.id for p in result.proposals)
    ]
    for c in crit_missing:
        open_items.append(f"No field maps to {c}; questions that need it cannot be answered.")
    for o in result.schema_snapshot.objects:
        if not o.visible:
            open_items.append(f"{o.name}: {o.missing_reason}.")
    for g in result.schema_snapshot.gaps:
        if "permission" in g or "not visible" in g:
            open_items.append(g)
    # nested documents and aliases
    for o in result.schema_snapshot.objects:
        for f in o.flags:
            if f.startswith(("time-based rollover", "nested documents", "pattern spans", "wide:")):
                assumptions.append(f"{o.name}: {f}")


# ---- coverage view -------------------------------------------------------------------------
def coverage_view(result: RunResult, decisions: dict[str, Decision], basis: str) -> cov.MappingView:
    from .draft import effective_target

    view = cov.MappingView(basis=basis)
    for p in result.proposals:
        d = decisions.get(p.key)
        tgt, _, status = effective_target(p, d)
        if not tgt or status == "rejected" or not p.entity:
            continue
        op = next(
            (o for o in result.objects if o.object == p.object and o.entity == p.entity), None
        )
        if op is None or not op.executable:
            continue
        a = BY_ID[tgt]
        if a.entity != p.entity:
            continue
        state = (
            "mapped"
            if status in {"accepted", "edited"} or (basis == "proposed" and not p.needs_you)
            else "review"
        )
        if view.state.get(a.id) != "mapped":
            view.state[a.id] = state
        cp = result.profiles.get(p.object)
        if cp and p.source_field in cp.columns:
            c = cp.columns[p.source_field]
            view.null_rate[a.id] = min(1.0, c.null_rate + c.empty_rate + c.sentinel_rate)
        if p.unmapped_share:
            view.unmapped_codes[a.id] = p.unmapped_share
    for o in result.schema_snapshot.objects:
        if not o.visible:
            for ent, words in ENTITY_NAME_WORDS.items():
                if has_token(o.name, words):
                    view.not_visible.add(ent)
    view.dq_low = {d.entity for d in result.dq.objects if d.entity and d.overall < 50}
    return view
