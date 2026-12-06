"""Spec to IR: resolve concepts, detokenise literals, expand joins, enforce the model's limits.

A spec that the IR cannot express is refused with a plain message; nothing is guessed.
"""

from __future__ import annotations

import calendar
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from ella_connector_sdk import (
    And,
    Between,
    Cmp,
    InList,
    Not,
    Or,
    Predicate,
    Related,
    predicate_to_sql,
    validate_select,
)
from ella_connector_sdk.errors import InvalidRequest

from .ir import (
    HARD_CAP,
    AnyFilter,
    ConceptFilter,
    FieldFilter,
    InHandleFilter,
    NotFilter,
    QueryIR,
    QuerySpec,
    RelatedFilter,
    Scalar,
    SpecFilter,
    WindowFilter,
)
from .semantic import SemanticModel

MAX_IN_HANDLE = 200


class PlanRejected(ValueError):
    """The request cannot be expressed. The message is safe to show the user."""


@dataclass(frozen=True)
class ConceptUse:
    concept_id: str
    version: int
    scope: str
    status: str
    basis: str  # approved | personal | draft | assumed
    params: dict[str, int] = field(default_factory=dict)
    text: str = ""


@dataclass(frozen=True)
class PlanEnv:
    model: SemanticModel
    as_of: date
    # concept_id -> (predicate builder, use). The builder takes the params, returns a predicate.
    concepts: Mapping[str, Callable[[dict[str, int]], tuple[Predicate, ConceptUse, str]]]
    detokenise: Callable[[str], str | None]
    handle_values: Callable[[str, str], list[Scalar]]  # (handle, column) -> raw values


@dataclass
class Plan:
    ir: QueryIR
    concepts: list[ConceptUse] = field(default_factory=list)
    sql: str = ""  # rendered for provenance; passed through the SQL validator

    @property
    def assumption(self) -> bool:
        return any(c.basis != "approved" for c in self.concepts)


def _month_bounds(d: date, back: int) -> tuple[date, date]:
    y, m = d.year, d.month - back
    while m < 1:
        y, m = y - 1, m + 12
    return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])


class _Planner:
    def __init__(self, env: PlanEnv) -> None:
        self.env = env
        self.uses: list[ConceptUse] = []

    def _col(self, entity: str, name: str) -> None:
        cols = self.env.model.fields(entity)
        if cols is None:
            raise PlanRejected(f"I do not know a dataset called '{entity}'")
        if name not in cols:
            raise PlanRejected(f"'{entity}' has no field '{name}'")

    def _literal(self, entity: str, fieldname: str, v: Scalar) -> Scalar:
        """Resolve a surrogate token to the raw value for an identifying column."""
        kind = self.env.model.datasets[entity].columns[fieldname].surrogate
        if kind and isinstance(v, str):
            if v.startswith(f"{kind}_"):
                raw = self.env.detokenise(v)
                if raw is None:
                    raise PlanRejected(f"I do not recognise {v}")
                return raw
            raise PlanRejected(
                f"{fieldname} takes a token such as {kind}_12; real identifiers are not accepted here"
            )
        return v

    def filt(self, f: SpecFilter, entity: str, depth: int = 0) -> Predicate:
        if depth > 4:
            raise PlanRejected("filters are nested too deeply")
        if isinstance(f, FieldFilter):
            self._col(entity, f.field)
            if f.op == "in":
                if not isinstance(f.value, list) or not f.value or len(f.value) > 200:
                    raise PlanRejected("'in' needs between 1 and 200 values")
                return InList(
                    field=f.field, value=[self._literal(entity, f.field, x) for x in f.value]
                )
            if f.op == "between":
                if not (isinstance(f.value, list) and len(f.value) == 2):
                    raise PlanRejected("'between' needs two values")
                lo, hi = (self._literal(entity, f.field, x) for x in f.value)
                return Between(field=f.field, low=lo, high=hi)
            if isinstance(f.value, list):
                raise PlanRejected(f"'{f.op}' takes one value")
            return Cmp(op=f.op, field=f.field, value=self._literal(entity, f.field, f.value))
        if isinstance(f, ConceptFilter):
            build = self.env.concepts.get(f.concept_id)
            if build is None:
                raise PlanRejected(
                    f"concept '{f.concept_id}' was not resolved for this question, so it cannot be used"
                )
            try:
                pred, use, concept_entity = build(dict(f.params))
            except ValueError as e:
                raise PlanRejected(str(e)) from e
            if concept_entity != entity:
                raise PlanRejected(
                    f"'{f.concept_id}' describes {concept_entity}, not {entity}; "
                    f"put it inside a 'related' filter on {concept_entity}"
                )
            self.uses.append(use)
            return pred
        if isinstance(f, WindowFilter):
            self._col(entity, f.field)
            asof = self.env.as_of
            lo_d, hi_d = (
                (asof - timedelta(days=f.n), asof)
                if f.period == "last_n_days"
                else _month_bounds(asof, 1 if f.period == "last_month" else 0)
            )
            return Between(field=f.field, low=lo_d.isoformat(), high=hi_d.isoformat())
        if isinstance(f, InHandleFilter):
            self._col(entity, f.field)
            vals = self.env.handle_values(f.handle, f.column)
            if len(vals) > MAX_IN_HANDLE:
                raise PlanRejected(
                    f"that result has more than {MAX_IN_HANDLE} values to carry over"
                )
            return InList(field=f.field, value=list(vals))
        if isinstance(f, AnyFilter):
            return Or(args=[self.filt(x, entity, depth + 1) for x in f.filters])
        if isinstance(f, NotFilter):
            return Not(arg=self.filt(f.filter, entity, depth + 1))
        if isinstance(f, RelatedFilter):
            return self._related(f, entity, depth)
        raise PlanRejected("unsupported filter")

    def _related(self, f: RelatedFilter, entity: str, depth: int) -> Predicate:
        if f.entity not in self.env.model.datasets:
            raise PlanRejected(f"I do not know a dataset called '{f.entity}'")
        path = self.env.model.path(entity, f.entity)
        if not path:
            raise PlanRejected(f"'{entity}' and '{f.entity}' are not linked in the data model")
        inner_preds = [self.filt(x, f.entity, depth + 1) for x in f.filters]
        node: Predicate = inner_preds[0] if len(inner_preds) == 1 else And(args=inner_preds)
        for step in reversed(path):
            node = Related(
                dataset=step.right, local=step.left_field, remote=step.right_field, where=node
            )
        return node


def plan(spec: QuerySpec, env: PlanEnv) -> Plan:
    model = env.model
    if spec.entity not in model.datasets:
        raise PlanRejected(f"I do not know a dataset called '{spec.entity}'")
    if spec.limit > HARD_CAP:
        raise PlanRejected(f"at most {HARD_CAP} rows can be returned; ask for fewer or aggregate")
    cols = model.datasets[spec.entity].columns
    p = _Planner(env)
    preds = [p.filt(f, spec.entity) for f in spec.filters]
    where: Predicate | None = None
    if preds:
        where = preds[0] if len(preds) == 1 else And(args=preds)

    for g in spec.group_by:
        fname, _, bucket = g.partition("@")
        if fname not in cols:
            raise PlanRejected(f"'{spec.entity}' has no field '{fname}'")
        if bucket and cols[fname].role != "time":
            raise PlanRejected(f"'{fname}' is not a date field, so it cannot be bucketed")
    if spec.group_by and not spec.aggregates:
        raise PlanRejected("grouping needs at least one aggregate, such as a count")
    out_names = {g.replace("@", "_") for g in spec.group_by} | {a.alias for a in spec.aggregates}
    if len(out_names) != len(spec.group_by) + len(spec.aggregates):
        raise PlanRejected("group and aggregate names must be distinct")
    for a in spec.aggregates:
        if a.field == "*":
            if a.fn != "count":
                raise PlanRejected("only count can run over all rows")
        elif a.field not in cols:
            raise PlanRejected(f"'{spec.entity}' has no field '{a.field}'")
        elif a.fn != "count" and cols[a.field].type not in ("integer", "number"):
            raise PlanRejected(f"{a.fn} needs a numeric field; '{a.field}' is not")
    if spec.aggregates:
        for o in spec.order_by:
            if o.lstrip("-") not in out_names:
                raise PlanRejected(f"cannot order by '{o.lstrip('-')}'; it is not in the result")
        if spec.fields:
            raise PlanRejected("an aggregate result has no row fields to pick")
    else:
        for o in spec.order_by:
            if o.lstrip("-") not in cols:
                raise PlanRejected(f"'{spec.entity}' has no field '{o.lstrip('-')}'")
        for fld in spec.fields or []:
            if fld not in cols:
                raise PlanRejected(f"'{spec.entity}' has no field '{fld}'")
    try:
        ir = QueryIR(
            entity=spec.entity, where=where, group_by=spec.group_by, aggregates=spec.aggregates,
            order_by=spec.order_by, limit=spec.limit, fields=spec.fields,
        )  # fmt: skip
    except ValueError as e:
        raise PlanRejected(f"the query is not valid: {e}") from e
    return Plan(ir, p.uses, render_sql(ir, model))


def render_sql(ir: QueryIR, model: SemanticModel) -> str:
    """The SQL this IR means, for provenance. Parameters are inlined for reading only.

    It goes through the same validator the connector applies, so a compile bug fails here.
    """

    def cols_of(ds: str) -> set[str]:
        got = model.fields(ds)
        if got is None:
            raise InvalidRequest(f"unknown dataset {ds!r}")
        return got

    where = ""
    params: list[Any] = []
    if ir.where is not None:
        frag, params = predicate_to_sql(ir.where, ir.entity, cols_of)
        where = " WHERE " + frag
    if ir.is_aggregate:
        sel, grp = [], []
        for g in ir.group_by:
            f, _, b = g.partition("@")
            n = {"day": 10, "month": 7, "year": 4}.get(b)
            e = f'SUBSTR("{f}", 1, {n})' if b else f'"{f}"'
            sel.append(f'{e} AS "{g.replace("@", "_")}"')
            grp.append(e)
        for a in ir.aggregates:
            arg = "*" if a.field == "*" else f'"{a.field}"'
            sel.append(f"{a.fn.upper()}({arg}) AS {a.alias}")
        order = ir.order_by or [g.replace("@", "_") for g in ir.group_by]
    else:
        sel = [f'"{f}"' for f in (ir.fields or list(model.datasets[ir.entity].columns))]
        grp = []
        order = ir.order_by or [model.datasets[ir.entity].key]
    sql = f'SELECT {", ".join(sel)} FROM "{ir.entity}"{where}'  # noqa: S608
    if grp:
        sql += " GROUP BY " + ", ".join(grp)
    if order:
        sql += " ORDER BY " + ", ".join(
            f'"{o.lstrip("-")}"' + (" DESC" if o.startswith("-") else "") for o in order
        )
    sql += f" LIMIT {ir.limit}"
    safe = validate_select(sql, allowed_tables=set(model.datasets), max_rows=HARD_CAP)
    return _inline(safe, params)


def _inline(sql: str, params: list[Any]) -> str:
    out, it = [], iter(params)
    for ch in sql:
        out.append(repr(next(it)) if ch == "?" else ch)
    return "".join(out)
