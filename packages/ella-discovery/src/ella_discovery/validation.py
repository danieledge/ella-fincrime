"""Checks a proposal against the real source before anyone is asked to approve it.

Three checks, all read-only and all through the connector's own verbs, so the connector's
validators, session and privilege gate apply:

  1. the source field and the canonical attribute exist (nothing invented);
  2. a five-row sample query written in canonical terms compiles through `MappedConnector`,
     runs, and returns values of the canonical type (numbers, ISO dates, known codes);
  3. a round trip: a canonical value taken from a returned row, used as a filter, finds rows.
     This is what catches a wrong scale, a wrong date format or a code map that works in one
     direction only.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date
from typing import Any

from ella_connector_sdk import (
    Between,
    Cmp,
    ConnectorError,
    InList,
    Predicate,
    ReadOnlyConnector,
    SearchRequest,
)

from .canonical import BY_ID, ISO_COUNTRIES, ISO_CURRENCIES
from .draft import build_doc
from .mapped import MappedConnector
from .mapping import MappingDoc
from .model import (
    Evidence,
    FieldProposal,
    ObjectProposal,
    RunResult,
    SamplingLimits,
    Validation,
)
from .sampling import BudgetExhausted, CircuitOpen, Sampler

_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SAMPLE = 5


def _norm(path: str) -> str:
    return path.replace("[]", "")


def _valid_value(attr_id: str, v: Any) -> bool:
    a = BY_ID[attr_id]
    if v is None:
        return True
    if a.type == "amount" or a.planner_type == "number":
        return isinstance(v, int | float) and not isinstance(v, bool)
    if a.planner_type == "date":
        if not isinstance(v, str) or not _ISO.match(v):
            return False
        try:
            date.fromisoformat(v)
        except ValueError:
            return False
        return True
    if a.value_kind == "iso_country":
        return isinstance(v, str) and v.upper() in ISO_COUNTRIES
    if a.value_kind == "iso_currency":
        return isinstance(v, str) and v.upper() in ISO_CURRENCIES
    if a.value_kind == "enum":
        return isinstance(v, str) and v in a.enum
    return True


def schema_checks(result: RunResult, props: list[FieldProposal]) -> dict[str, list[str]]:
    """Problems found by comparing with the schema alone."""
    out: dict[str, list[str]] = {}
    for p in props:
        if not p.target:
            continue
        issues: list[str] = []
        obj = result.schema_snapshot.get(p.object)
        if obj is None or not obj.visible:
            issues.append(f"object {p.object} is not visible in the source")
        elif _norm(p.source_field) not in {_norm(f.path) for f in obj.fields}:
            issues.append(f"field {p.source_field} does not exist in {p.object}")
        if p.target not in BY_ID:
            issues.append(f"{p.target} is not a canonical attribute")
        if issues:
            out[p.key] = issues
    return out


def validate_object(
    mc: MappedConnector,
    sampler: Sampler,
    entity: str,
    items: list[tuple[str, str]],
) -> dict[str, Validation]:
    """One result per (key, attribute id). Failures are located by retrying one field at a time."""
    names = {BY_ID[attr].name: key for key, attr in items}
    out: dict[str, Validation] = {}
    if not names:
        return out
    checks = [f"{entity}: five-row sample query in canonical terms, read-only"]
    rows: list[dict[str, Any]] = []
    failing: dict[str, str] = {}
    try:
        rows, _ = sampler.search(
            "validate",
            SearchRequest(dataset=entity, fields=sorted(names), limit=SAMPLE),
            f"validate {entity}: {len(names)} fields, limit {SAMPLE}",
        )
    except (BudgetExhausted, CircuitOpen):
        raise
    except (ConnectorError, KeyError, ValueError, TypeError) as e:
        checks.append(f"whole-object query failed ({type(e).__name__}); retrying field by field")
        for n in sorted(names):
            try:
                got, _ = sampler.search(
                    "validate",
                    SearchRequest(dataset=entity, fields=[n], limit=SAMPLE),
                    f"validate {entity}.{n}",
                )
                if not rows:
                    rows = [dict(r) for r in got]
                else:
                    for r, g in zip(rows, got, strict=False):
                        r.update(g)
            except (ConnectorError, KeyError, ValueError, TypeError) as e2:
                failing[n] = f"{type(e2).__name__}: {str(e2)[:80]}"
    for n, key in names.items():
        attr_id = f"{entity}.{n}"
        pr: list[str] = []
        prob: list[str] = []
        if n in failing:
            prob.append(f"sample query failed: {failing[n]}")
            out[key] = Validation(ok=False, checks=[*checks, *pr], problems=prob)
            continue
        vals = [r.get(n) for r in rows]
        live = [v for v in vals if v is not None]
        ok_share = (sum(1 for v in live if _valid_value(attr_id, v)) / len(live)) if live else None
        if live:
            pr.append(f"{len(live)} sampled values returned as canonical {BY_ID[attr_id].type}")
            if ok_share is not None and ok_share < 0.8:
                prob.append(
                    f"only {ok_share * 100:.0f}% of converted values look like canonical values"
                )
        elif rows:
            pr.append("sample values were all empty")
        # round trip
        rt = _round_trip(mc, sampler, entity, n, attr_id, rows)
        if rt is True:
            pr.append("round trip: a converted value used as a filter finds its row")
        elif rt:
            prob.append(rt)
        out[key] = Validation(
            ok=not prob,
            parse_rate=None if ok_share is None else round(ok_share, 3),
            checks=[*checks, *pr],
            problems=prob,
        )
    return out


def _round_trip(
    mc: MappedConnector,
    sampler: Sampler,
    entity: str,
    name: str,
    attr_id: str,
    rows: list[dict[str, Any]],
) -> bool | str | None:
    a = BY_ID[attr_id]
    if a.type == "text" or a.data_class in {"name", "free_text"}:
        return None
    val = next((r.get(name) for r in rows if r.get(name) is not None), None)
    if val is None:
        return None
    pred: Predicate
    if a.planner_type == "date":
        pred = Between(field=name, low=str(val), high=str(val))
    elif a.planner_type == "number" and a.type == "amount":
        pred = Cmp(op="gte", field=name, value=float(val) - 0.005)
    else:
        pred = (
            InList(field=name, value=[val])
            if isinstance(val, str | int | float)
            else Cmp(op="eq", field=name, value=str(val))
        )
    try:
        got, _ = sampler.search(
            "validate",
            SearchRequest(dataset=entity, where=pred, fields=[name], limit=SAMPLE),
            f"round trip {entity}.{name}",
        )
    except (BudgetExhausted, CircuitOpen):
        raise
    except (ConnectorError, KeyError, ValueError, TypeError) as e:
        return f"round trip failed to compile or run: {type(e).__name__}: {str(e)[:80]}"
    if not got:
        return "round trip found no rows: the converted value does not match the source value"
    return True


def validate_all(
    connector: ReadOnlyConnector,
    result: RunResult,
    connector_id: str,
    run_id: str,
    scope: list[str],
    limits: SamplingLimits,
    *,
    on_query: Callable[[Any], None] | None = None,
    sampler: Sampler | None = None,
) -> tuple[dict[str, Validation], list[Any]]:
    """Validate every proposal whose object can be queried. Returns (by key, query-log entries).

    With `sampler` (the run's own), the checks draw on the run's budget, wait out its throttle
    and log through it; the returned log is then empty because the entries are already there.
    """
    from .model import Decision

    accept = {
        p.key: Decision(key=p.key, action="accept", by="validator", at="")
        for p in result.proposals
        if p.target
    }
    doc: MappingDoc = build_doc(connector_id, run_id, result, accept, scope)
    mc = MappedConnector(connector, doc)
    shared = sampler is not None
    vs = sampler.over(mc) if sampler is not None else Sampler(mc, limits, on_query=on_query)
    out: dict[str, Validation] = {}
    for key, issues in schema_checks(result, result.proposals).items():
        out[key] = Validation(
            ok=False, checks=["checked against the source schema"], problems=issues
        )
    by_ent: dict[str, list[tuple[str, str]]] = {}
    ent_objs: dict[str, ObjectProposal] = {}
    for op in result.objects:
        if op.entity and op.executable:
            ent_objs.setdefault(op.entity, op)
    for p in result.proposals:
        if (
            p.target
            and p.key not in out
            and p.entity in ent_objs
            and ent_objs[p.entity].object == p.object
        ):
            by_ent.setdefault(p.entity, []).append((p.key, p.target))
    try:
        for ent, ps in by_ent.items():
            if ent not in mc.datasets:
                continue
            out.update(validate_object(mc, vs, ent, ps))
    except (BudgetExhausted, CircuitOpen):
        pass
    return out, [] if shared else vs.log


def apply_validation(props: list[FieldProposal], val: dict[str, Validation]) -> list[FieldProposal]:
    res: list[FieldProposal] = []
    for p in props:
        v = val.get(p.key)
        if v is None:
            res.append(p)
            continue
        upd: dict[str, Any] = {"validation": v}
        ev = list(p.evidence)
        ev.append(
            Evidence(
                id=f"PF-{p.object}.{p.source_field}#validation",
                kind="validation",
                text=("; ".join(v.checks[-2:]) if v.ok else "; ".join(v.problems)),
                weight=1.0 if v.ok else 0.0,
                polarity="for" if v.ok else "against",
            )
        )
        upd["evidence"] = ev
        if not v.ok:
            upd.update(
                needs_you=True,
                confidence=round(p.confidence * 0.5, 4),
                flags=[*p.flags, "validation failed: " + "; ".join(v.problems)[:140]],
            )
        res.append(p.model_copy(update=upd))
    return res


def validate_doc(
    connector: ReadOnlyConnector, doc: MappingDoc, limits: SamplingLimits
) -> tuple[dict[str, list[str]], list[Any]]:
    """Problems with a mapping document, per "entity.attribute", by running it. Used before
    activation and after an edit. An empty result means every effective field passed."""
    mc = MappedConnector(connector, doc)
    sampler = Sampler(mc, limits)
    problems: dict[str, list[str]] = {}
    for entity, obj in doc.entity_objects().items():
        items = [
            (f"{entity}.{f.target}", f"{entity}.{f.target}")
            for f in obj.effective()
            if f"{entity}.{f.target}" in BY_ID
        ]
        if entity not in mc.datasets:
            problems[entity] = ["the object has no mapped key, so it cannot be queried"]
            continue
        try:
            res = validate_object(mc, sampler, entity, items)
        except (BudgetExhausted, CircuitOpen) as e:
            problems[entity] = [f"validation stopped: {e}"]
            continue
        for k, v in res.items():
            if not v.ok:
                problems[k] = v.problems
    return problems, sampler.log
