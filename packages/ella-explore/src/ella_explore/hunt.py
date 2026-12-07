"""From an explored source to a governed hunt over it.

Three steps, all code. The source's own tables and columns become a semantic model, with the
classes the explorer gave them. A finding becomes a draft concept: the one the model proposed if
it is valid, otherwise the filter of a query the finding cites. And once a second person has
approved the concept, a hunt runs it over the whole table through the ask path's planner, tool
runtime and evidence ledger, and ranks the subjects by how many rows match.

A hunt refuses anything but an approved shared concept. Only identifiers in lower case can be
named in a concept or a query spec, so other tables and columns are left out of the model.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import sqlglot
from ella_concepts import ConceptDef, ConceptVersion
from ella_concepts.model import FIELD_SHAPE
from ella_tools.query.semantic import Col, Dataset, SemanticModel
from sqlglot import exp
from sqlglot.errors import SqlglotError

from .governed import GovernedBackend, GovernedResult
from .masking import ColumnClass, role_of
from .record import FindingRecord, RunRecord
from .schema import SchemaCache
from .sources import ExploreSource, Scope

MAX_LEADS = 500
_TOKEN = re.compile(r"^[A-Z]{2,12}_\d+$")
Resolve = Callable[[str], str | None]


@dataclass(frozen=True)
class SourceModel:
    model: SemanticModel
    keys: dict[str, str]  # table -> key column
    subjects: dict[str, list[str]]  # table -> identifying columns whose values repeat


def source_model(source: ExploreSource, schema: SchemaCache) -> SourceModel:
    objects = [o for o in source.objects() if FIELD_SHAPE.match(o.name)]
    scope = Scope(frozenset(o.name for o in objects), frozenset())
    datasets: dict[str, Dataset] = {}
    keys: dict[str, str] = {}
    subjects: dict[str, list[str]] = {}
    for o in objects:
        prof = schema.profile(source, o.name, scope, row_count=o.rows)
        cols: dict[str, Col] = {}
        unique: list[str] = []
        repeating: list[str] = []
        for name, cls in prof.classes.items():
            if not FIELD_SHAPE.match(name) or cls.kind == "drop":
                continue
            cols[name] = _col(cls)
            if cls.kind == "token":
                values = [r.get(name) for r in prof.sample if r.get(name) is not None]
                (unique if len(set(values)) == len(values) else repeating).append(name)
        if not cols:
            continue
        keys[o.name] = (unique or list(cols))[0]
        subjects[o.name] = repeating or unique
        datasets[o.name] = Dataset(keys[o.name], cols)
    return SourceModel(SemanticModel(datasets), keys, subjects)


def _col(cls: ColumnClass) -> Col:
    role = role_of(cls)
    return Col(
        role,  # type: ignore[arg-type]
        {"number": "number", "date": "date"}.get(cls.kind, "text"),
        cls.token_type if cls.kind == "token" else "",
    )


# ---- a draft concept from a finding ----------------------------------------------------------


@dataclass
class Draft:
    definition: ConceptDef
    origin: str  # model | query | person
    subject_field: str = ""
    min_count: int = 1
    notes: list[str] = field(default_factory=list)


class NoDraft(ValueError):
    """The finding gives nothing a concept can be made from. The message is safe to show."""


def draft_for(
    record: RunRecord, finding: FindingRecord, sm: SourceModel, resolve: Resolve
) -> Draft:
    """The model's own proposal if it names real columns, else the filter of a cited query."""
    notes: list[str] = []
    hints = [h for q in _cited(record, finding) if (h := _from_sql(q, sm, resolve))]
    if finding.concept_draft:
        try:
            d = ConceptDef.model_validate(finding.concept_draft)
            d = d.model_copy(update={"expr": _detokenise(d.expr, resolve)})
            _check(d, sm)
        except ValueError as e:
            notes.append(f"The definition the assistant proposed was not usable: {str(e)[:200]}")
        else:
            same = next((h for h in hints if h[0] == d.entity), None)
            subject = same[2] if same and same[2] else (sm.subjects.get(d.entity) or [""])[0]
            return Draft(d, "model", subject, same[3] if same else 1, notes)
    for entity, expr, subject, least in hints:
        if expr is None:
            continue
        d = ConceptDef.model_validate(
            {
                "id": _slug(finding.title),
                "entity": entity,
                "label": finding.title[:80],
                "description": "Taken from the filter of a query the finding cites. "
                "Check that it says what the finding says.",
                "expr": expr,
            }
        )
        _check(d, sm)
        return Draft(d, "query", subject or (sm.subjects.get(entity) or [""])[0], least, notes)
    raise NoDraft("no query behind this finding has a filter on one table that a concept can hold")


def _check(d: ConceptDef, sm: SourceModel) -> None:
    from ella_concepts.compiler import validate_definition

    validate_definition(d, sm.model.fields)


def _cited(record: RunRecord, finding: FindingRecord) -> list[str]:
    return [
        q.executed for q in record.queries if q.id in finding.queries or q.handle in finding.handles
    ]


def _slug(title: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")[:50]
    return s if s and s[0].isalpha() else f"c_{s}"[:50]


def _detokenise(node: Any, resolve: Resolve) -> Any:
    if isinstance(node, dict):
        return {k: _detokenise(v, resolve) for k, v in node.items()}
    if isinstance(node, list):
        return [_detokenise(v, resolve) for v in node]
    if isinstance(node, str) and _TOKEN.match(node):
        raw = resolve(node)
        return node if raw is None else raw
    return node


def _from_sql(
    sql: str, sm: SourceModel, resolve: Resolve
) -> tuple[str, dict[str, Any] | None, str, int] | None:
    """(table, filter as a concept expression or None, grouped column, HAVING minimum) for a
    SELECT over one table. A filter with any part a concept cannot express gives None: a rule
    with a condition left out is a different rule."""
    try:
        tree = sqlglot.parse_one(sql, read="sqlite")
    except SqlglotError:
        return None
    if not isinstance(tree, exp.Select) or tree.args.get("joins") or tree.args.get("with_"):
        return None
    source = tree.args.get("from_") or tree.args.get("from")
    table = source.this if source is not None else None
    if not isinstance(table, exp.Table) or table.name not in sm.model.datasets:
        return None
    columns = set(sm.model.datasets[table.name].columns)
    where = tree.args.get("where")
    expr = _expr(where.this, columns, resolve) if where is not None else None
    group = tree.args.get("group")
    subject = ""
    if group is not None and len(group.expressions) == 1:
        g = group.expressions[0]
        if isinstance(g, exp.Column) and g.name in sm.subjects.get(table.name, []):
            subject = g.name
    return table.name, expr, subject, _having_min(tree)


def _having_min(tree: exp.Select) -> int:
    having = tree.args.get("having")
    cond = having.this if having is not None else None
    if isinstance(cond, exp.GT | exp.GTE) and isinstance(cond.this, exp.Count):
        n = cond.expression
        if isinstance(n, exp.Literal) and not n.is_string:
            return int(float(n.this)) + (1 if isinstance(cond, exp.GT) else 0)
    return 1


_CMP: dict[type[exp.Expression], str] = {
    exp.EQ: "eq", exp.NEQ: "ne", exp.GT: "gt", exp.GTE: "gte", exp.LT: "lt", exp.LTE: "lte",
}  # fmt: skip


def _literal(node: Any, resolve: Resolve) -> Any:
    if isinstance(node, exp.Neg):
        v = _literal(node.this, resolve)
        return -v if isinstance(v, int | float) else None
    if not isinstance(node, exp.Literal):
        return None
    if node.is_string:
        return _detokenise(node.this, resolve)
    return float(node.this) if "." in node.this else int(node.this)


def _expr(node: Any, columns: set[str], resolve: Resolve) -> dict[str, Any] | None:
    if isinstance(node, exp.Paren):
        return _expr(node.this, columns, resolve)
    if isinstance(node, exp.And | exp.Or):
        parts = [_expr(p, columns, resolve) for p in node.flatten()]
        if any(p is None for p in parts):
            return None
        return {"all" if isinstance(node, exp.And) else "any": parts}
    if isinstance(node, exp.Not):
        inner = _expr(node.this, columns, resolve)
        return None if inner is None else {"not": inner}
    col = node.this if hasattr(node, "this") else None
    if not isinstance(col, exp.Column) or col.name not in columns:
        return None
    if type(node) in _CMP:
        v = _literal(node.expression, resolve)
        return None if v is None else {_CMP[type(node)]: {"field": col.name, "value": v}}
    if isinstance(node, exp.In) and node.expressions:
        values = [_literal(v, resolve) for v in node.expressions]
        if any(v is None for v in values):
            return None
        return {"in": {"field": col.name, "values": values}}
    if isinstance(node, exp.Between):
        lo = _literal(node.args["low"], resolve)
        hi = _literal(node.args["high"], resolve)
        if lo is None or hi is None:
            return None
        return {"between": {"field": col.name, "low": lo, "high": hi}}
    return None


# ---- the hunt --------------------------------------------------------------------------------


class HuntRefused(ValueError):
    """The hunt may not run. The message is safe to show."""


@dataclass
class Hunt:
    leads: GovernedResult  # ranked, one row per subject with at least `min_count` matching rows
    subject_field: str
    min_count: int
    population_rows: int
    population_subjects: int
    subjects_capped: bool
    leads_capped: bool


def _measure(expr: Any, sm: SourceModel, entity: str) -> str:
    """The first numeric column the concept tests, so a lead can show how much matched."""
    if isinstance(expr, dict):
        name = expr.get("field")
        col = sm.model.datasets[entity].columns.get(name) if isinstance(name, str) else None
        if isinstance(name, str) and col is not None and col.type == "number":
            return name
        expr = list(expr.values())
    if isinstance(expr, list):
        for x in expr:
            if found := _measure(x, sm, entity):
                return found
    return ""


def run_hunt(
    backend: GovernedBackend,
    concept: ConceptVersion,
    sm: SourceModel,
    *,
    subject_field: str,
    min_count: int,
    run_id: str,
) -> Hunt:
    if not (concept.governed and concept.status == "approved"):
        raise HuntRefused(
            f"{concept.definition.label!r} is {concept.scope} and {concept.status}. A hunt uses "
            "approved shared concepts only: another person has to approve it first."
        )
    entity = concept.definition.entity
    dataset = sm.model.datasets.get(entity)
    if dataset is None:
        raise HuntRefused(f"the source has no table {entity!r} the hunt can read")
    if subject_field not in sm.subjects.get(entity, []):
        raise HuntRefused(
            f"rank by one of the identifying columns of {entity}: "
            f"{', '.join(sm.subjects.get(entity, [])) or 'there is none'}"
        )
    cid = concept.definition.id
    count = {"fn": "count", "field": "*", "alias": "matches"}
    aggregates = [count]
    if measure := _measure(concept.definition.expr, sm, entity):
        aggregates.append({"fn": "sum", "field": measure, "alias": "total"})

    def ask(label: str, spec: dict[str, Any], ordinal: int) -> GovernedResult:
        return backend.run({"label": label, "spec": {"entity": entity, **spec}}, run_id, ordinal)

    matched = ask(
        "hunt leads",
        {
            "filters": [{"kind": "concept", "concept_id": cid}],
            "group_by": [subject_field],
            "aggregates": aggregates,
            "order_by": ["-matches"],
            "limit": MAX_LEADS,
        },
        1,
    )
    total = ask("rows in the table", {"aggregates": [count]}, 2)
    groups = ask(
        "subjects in the table",
        {"group_by": [subject_field], "aggregates": [count], "limit": MAX_LEADS},
        3,
    )
    found = len(matched.rows)
    matched.rows = [r for r in matched.rows if r["matches"] >= min_count]
    matched.rows.sort(key=lambda r: (-r["matches"], -(r.get("total") or 0), str(r[subject_field])))
    return Hunt(
        matched,
        subject_field,
        min_count,
        int(total.rows[0]["matches"]) if total.rows else 0,
        len(groups.rows),
        len(groups.rows) >= MAX_LEADS,
        found >= MAX_LEADS,
    )
