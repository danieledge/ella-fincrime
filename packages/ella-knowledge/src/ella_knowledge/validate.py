"""Checking candidates against the connected data, through the read-only connector.

Every query is an aggregate or a small search built as a typed request: the connector compiles
it, its SQL validator and read-only session run it, and a per-run query budget stops a run that
would otherwise ask thousands of questions. Per concept the check records the share of rows
selected, a count range to propose as a test, values named by the predicate that never occur,
null counts, and the distribution of the compared fields. Distribution cells under the minimum
cell size are reported as "<5", not as a number. Sample rows are fetched on request, with a
small limit, and masked with the same rules as every other row that leaves the API.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from ella_concepts import ConceptDef, ConceptError, compile_concept
from ella_connector_sdk import (
    AggregateRequest,
    And,
    ConnectorError,
    Metric,
    Not,
    Predicate,
    ReadOnlyConnector,
    SearchRequest,
)
from ella_tools.query import SemanticModel
from ella_tools.query.handles import mask_rows

MIN_CELL = 5
PLAUSIBLE_ALL = 0.95  # a predicate that selects nearly every row selects nothing in particular


@dataclass
class Budget:
    max_queries: int = 300
    used: int = 0

    def take(self) -> bool:
        if self.used >= self.max_queries:
            return False
        self.used += 1
        return True


@dataclass
class Validator:
    conn: ReadOnlyConnector
    schema: SemanticModel
    as_of: date
    budget: Budget = field(default_factory=Budget)
    min_rows: int = 3
    _totals: dict[str, int] = field(default_factory=dict)
    _dist: dict[tuple[str, str], dict[str, int]] = field(default_factory=dict)

    # ---- primitives -----------------------------------------------------------------------
    def count(self, entity: str, pred: Predicate | None) -> int | None:
        if not self.budget.take():
            return None
        res = self.conn.aggregate(
            AggregateRequest(
                dataset=entity, metrics=[Metric(fn="count", field="*", alias="n")], where=pred
            )
        )
        return int(res.rows[0]["n"]) if res.rows else 0

    def total(self, entity: str) -> int | None:
        if entity not in self._totals:
            n = self.count(entity, None)
            if n is None:
                return None
            self._totals[entity] = n
        return self._totals[entity]

    def distribution(self, entity: str, fld: str) -> dict[str, int] | None:
        key = (entity, fld)
        if key not in self._dist:
            if not self.budget.take():
                return None
            res = self.conn.aggregate(
                AggregateRequest(
                    dataset=entity,
                    group_by=[fld],
                    metrics=[Metric(fn="count", field="*", alias="n")],
                    order_by=["-n"],
                    limit=200,
                )
            )
            self._dist[key] = {
                ("<null>" if r[fld] is None else str(r[fld])): int(r["n"]) for r in res.rows
            }
        return self._dist[key]

    # ---- concepts -------------------------------------------------------------------------
    def concept(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Validation record for a concept candidate. Never raises on bad data or bad input."""
        entity, expr = payload.get("entity"), payload.get("expr")
        out: dict[str, Any] = {"status": "skipped", "flags": []}
        if not expr:
            out["reason"] = "no executable predicate"
            return out
        if self.schema.fields(str(entity)) is None:
            out.update(status="flagged", reason=f"unknown entity {entity!r}")
            out["flags"].append("unknown_entity")
            return out
        d = _definition(payload)
        try:
            comp = compile_concept(d, as_of=self.as_of, fields=self.schema.fields)
        except (ConceptError, ValueError) as e:
            out.update(status="flagged", reason=str(e)[:160])
            out["flags"].append("unknown_field" if "no field" in str(e) else "does_not_compile")
            return out
        out["compiled_text"] = comp.text
        try:
            total = self.total(comp.entity)
            sel = self.count(comp.entity, comp.predicate)
        except ConnectorError as e:
            out.update(status="skipped", reason=f"source refused the query: {str(e)[:100]}")
            return out
        if total is None or sel is None:
            out.update(status="skipped", reason="query budget used up")
            return out
        share = sel / total if total else 0.0
        out.update(entity_rows=total, selected=sel, share=round(share, 4))
        if sel == 0:
            out["flags"].append("selects_nothing")
        elif total and share >= PLAUSIBLE_ALL:
            out["flags"].append("selects_nearly_everything")
        elif sel < self.min_rows:
            out["flags"].append("very_few_rows")
        out["profile"], unseen, nulls = self._profile(comp.entity, payload["expr"])
        if unseen:
            out["unseen_values"] = unseen
            out["flags"].append("values_never_observed")
        if nulls:
            out["null_counts"] = nulls
        hard = {"selects_nothing", "selects_nearly_everything", "values_never_observed"}
        out["status"] = "flagged" if hard & set(out["flags"]) else "ok"
        out["tests"] = propose_tests(sel)
        return out

    def _profile(
        self, entity: str, expr: dict[str, Any]
    ) -> tuple[dict[str, dict[str, Any]], dict[str, list[str]], dict[str, int]]:
        wanted: dict[str, list[Any]] = {}
        _walk(expr, wanted)
        profile: dict[str, dict[str, Any]] = {}
        unseen: dict[str, list[str]] = {}
        nulls: dict[str, int] = {}
        for fld, vals in wanted.items():
            dist = self.distribution(entity, fld)
            if dist is None:
                continue
            profile[fld] = {
                k: (v if v >= MIN_CELL else f"<{MIN_CELL}") for k, v in sorted(dist.items())[:30]
            }
            if dist.get("<null>"):
                nulls[fld] = dist["<null>"]
            missing = [str(v) for v in vals if str(v) not in dist]
            if missing:
                unseen[fld] = missing
        return profile, unseen, nulls

    def compare(self, entity: str, left: Predicate, right: Predicate) -> dict[str, int] | None:
        """Row counts of left only, right only and both. Used to measure a conflict."""
        both = self.count(entity, And(args=[left, right]))
        lo = self.count(entity, And(args=[left, Not(arg=right)]))
        ro = self.count(entity, And(args=[right, Not(arg=left)]))
        if None in (both, lo, ro):
            return None
        assert both is not None and lo is not None and ro is not None  # noqa: S101
        return {"both": both, "code_only": lo, "document_only": ro}

    # ---- code lists -----------------------------------------------------------------------
    def code_list(self, payload: dict[str, Any]) -> dict[str, Any]:
        entity, fld = str(payload.get("entity") or ""), str(payload.get("field") or "")
        out: dict[str, Any] = {"status": "skipped", "flags": []}
        if self.schema.fields(entity) is None or fld not in (self.schema.fields(entity) or set()):
            out["reason"] = "field is not in the connected schema"
            if entity:
                out["status"] = "flagged"
                out["flags"].append("unknown_field")
            return out
        dist = self.distribution(entity, fld)
        if dist is None:
            out["reason"] = "query budget used up"
            return out
        documented = {str(k) for k in payload["values"]}
        observed = {k for k in dist if k != "<null>"}
        out.update(
            documented_not_observed=sorted(documented - observed),
            observed_not_documented=sorted(observed - documented),
            matched=sorted(documented & observed),
        )
        if payload.get("kind") == "selected_set":
            out["observed_not_documented"] = []  # a selected set names only some codes
        out["status"] = (
            "ok" if documented & observed and not out["documented_not_observed"] else "flagged"
        )
        if out["status"] == "flagged":
            out["flags"].append(
                "values_never_observed" if out["documented_not_observed"] else "no_overlap"
            )
        return out

    def field(self, entity: str, fld: str) -> dict[str, Any]:
        ok = fld in (self.schema.fields(entity) or set())
        return {"status": "ok" if ok else "flagged", "flags": [] if ok else ["unknown_field"]}

    # ---- samples --------------------------------------------------------------------------
    def sample(
        self, payload: dict[str, Any], *, limit: int = 5, vault: Any | None = None
    ) -> list[dict[str, Any]]:
        """A few selected rows. Identifying and name columns are tokenised with the vault, or
        dropped when no vault is given. Fields not needed to see why a row matched are left out."""
        entity = str(payload["entity"])
        comp = compile_concept(_definition(payload), as_of=self.as_of, fields=self.schema.fields)
        ds = self.schema.datasets[entity]
        used: set[str] = set()
        _fields_of(payload["expr"], used)
        cols = [ds.key, *sorted(used)]
        if not self.budget.take():
            return []
        res = self.conn.search(
            SearchRequest(
                dataset=entity, fields=list(dict.fromkeys(cols)), where=comp.predicate, limit=limit
            )
        )
        schema = [
            {"name": c, "role": ds.columns[c].role, "surrogate": ds.columns[c].surrogate}
            for c in dict.fromkeys(cols)
        ]
        if vault is None:
            keep = [
                s["name"] for s in schema if s["role"] not in ("id", "name") and not s["surrogate"]
            ]
            return [{k: r[k] for k in keep} for r in res.rows]
        return mask_rows(res.rows, schema, vault)


def _definition(payload: dict[str, Any]) -> ConceptDef:
    return ConceptDef.model_validate(
        {
            "id": payload.get("id") or "candidate",
            "entity": payload["entity"],
            "label": payload.get("label") or "candidate",
            "expr": payload["expr"],
        }
    )


def _walk(expr: Any, out: dict[str, list[Any]]) -> None:
    if not isinstance(expr, dict):
        return
    for k, body in expr.items():
        if k in ("all", "any"):
            for c in body:
                _walk(c, out)
        elif k == "not":
            _walk(body, out)
        elif k in ("eq", "ne"):
            out.setdefault(body["field"], []).append(body["value"])
        elif k == "in":
            out.setdefault(body["field"], []).extend(body["values"])
        elif k in ("gt", "gte", "lt", "lte", "between", "within_last"):
            out.setdefault(body["field"], [])


def _fields_of(expr: Any, out: set[str]) -> None:
    found: dict[str, list[Any]] = {}
    _walk(expr, found)
    out.update(found)


def propose_tests(selected: int) -> list[dict[str, Any]]:
    """A count range around what was observed: wide enough for ordinary drift, narrow enough to
    catch a definition that has changed meaning. The reviewer may edit it."""
    lo = max(0, math.floor(selected * 0.8) - (1 if selected < 10 else 0))
    hi = math.ceil(selected * 1.25) + (1 if selected < 10 else 0)
    return [{"kind": "count_range", "min": lo, "max": hi}]
