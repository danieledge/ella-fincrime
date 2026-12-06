"""A SQL filter, rewritten in the concept expression language, by code.

Only constructs the concept language can state exactly are translated: and, or, not,
comparisons of a column with a literal, IN lists and BETWEEN. Anything else (LIKE, IS NULL,
function calls, comparisons of two columns, subqueries) raises `Unsupported` with a reason, and
the candidate is kept with that reason instead of an approximation. Columns are resolved through
lineage to a base table column and then through the mapper to a canonical field; one that does
not resolve raises `Unmapped`.

String literals follow the rule in docs/knowledge-bootstrap.md 4.4: a value that is a short code
or a number is kept as is; a longer or spaced string is listed in `long_literals`, because it
may name a person or a client and must not go to a model.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlglot import exp

from .canonical import Mapper
from .sqlfacts import Catalog, Derived, Leaf, Rel, resolve_column


class Unsupported(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class Unmapped(Exception):
    def __init__(self, table: str, column: str) -> None:
        super().__init__(f"{table}.{column}")
        self.table, self.column = table, column


@dataclass
class Built:
    expr: dict[str, Any]
    entity: str
    fields: set[str] = field(default_factory=set)
    leaves: list[tuple[str, str]] = field(default_factory=list)  # (table, column)
    literals: list[tuple[str, Any]] = field(default_factory=list)  # (field, value)
    long_literals: int = 0


_CMP = {exp.EQ: "eq", exp.NEQ: "ne", exp.GT: "gt", exp.GTE: "gte", exp.LT: "lt", exp.LTE: "lte"}
_FLIP = {"gt": "lt", "gte": "lte", "lt": "gt", "lte": "gte", "eq": "eq", "ne": "ne"}


def literal_value(e: exp.Expression) -> str | int | float | None:
    if isinstance(e, exp.Neg) and isinstance(e.this, exp.Literal) and not e.this.is_string:
        v = literal_value(e.this)
        return -v if isinstance(v, int | float) else None
    if isinstance(e, exp.Literal):
        if e.is_string:
            return str(e.this)
        txt = str(e.this)
        try:
            return int(txt)
        except ValueError:
            try:
                return float(txt)
            except ValueError:
                return None
    return None


def is_short_code(v: object) -> bool:
    return not isinstance(v, str) or (len(v) <= 8 and " " not in v)


class PredicateBuilder:
    def __init__(self, cat: Catalog, mapper: Mapper) -> None:
        self.cat, self.mapper = cat, mapper

    def build(self, rel: Rel, node: exp.Expression) -> Built:
        acc = Built({}, "")
        acc.expr = self._node(rel, node, acc)
        if not acc.entity:
            raise Unsupported("the filter names no column")
        return acc

    # -- helpers ---------------------------------------------------------------------------
    def _col(self, rel: Rel, c: exp.Column, acc: Built) -> str:
        r = resolve_column(self.cat, rel, c.table or None, c.name)
        if isinstance(r, Derived):
            raise Unsupported(f"column {c.name} is itself computed ({r.rel}.{r.column})")
        if not isinstance(r, Leaf):
            raise Unsupported(f"column {c.name} cannot be traced to a table")
        got = self.mapper.field_of(r.table, r.column)
        if got is None:
            raise Unmapped(r.table, r.column)
        entity, fld = got
        if acc.entity and acc.entity != entity:
            raise Unsupported("the filter spans more than one entity")
        acc.entity = entity
        acc.fields.add(fld)
        acc.leaves.append((r.table, r.column))
        return fld

    def _lit(self, e: exp.Expression, fld: str, acc: Built) -> Any:
        v = literal_value(e)
        if v is None:
            raise Unsupported(f"{type(e).__name__} is not a plain value")
        if not is_short_code(v):
            acc.long_literals += 1
        acc.literals.append((fld, v))
        return v

    # -- nodes -----------------------------------------------------------------------------
    def _node(self, rel: Rel, n: exp.Expression, acc: Built) -> dict[str, Any]:
        if isinstance(n, exp.Paren):
            return self._node(rel, n.this, acc)
        if isinstance(n, exp.And | exp.Or):
            key = "all" if isinstance(n, exp.And) else "any"
            parts: list[dict[str, Any]] = []
            for side in (n.this, n.expression):
                sub = self._node(rel, side, acc)
                parts.extend(sub[key] if list(sub) == [key] else [sub])
            return {key: parts}
        if isinstance(n, exp.Not):
            return {"not": self._node(rel, n.this, acc)}
        for cls, op in _CMP.items():
            if isinstance(n, cls):
                a, b = n.this, n.expression
                if isinstance(b, exp.Column) and not isinstance(a, exp.Column):
                    a, b, op = b, a, _FLIP[op]
                if not isinstance(a, exp.Column):
                    raise Unsupported(f"comparison of {type(a).__name__}")
                if isinstance(b, exp.Column):
                    raise Unsupported("comparison of two columns")
                f = self._col(rel, a, acc)
                return {op: {"field": f, "value": self._lit(b, f, acc)}}
        if isinstance(n, exp.In):
            if not isinstance(n.this, exp.Column):
                raise Unsupported("IN on something other than a column")
            if n.args.get("query") is not None or not n.expressions:
                raise Unsupported("IN with a subquery")
            f = self._col(rel, n.this, acc)
            return {"in": {"field": f, "values": [self._lit(v, f, acc) for v in n.expressions]}}
        if isinstance(n, exp.Between):
            if not isinstance(n.this, exp.Column):
                raise Unsupported("BETWEEN on something other than a column")
            f = self._col(rel, n.this, acc)
            return {
                "between": {
                    "field": f,
                    "low": self._lit(n.args["low"], f, acc),
                    "high": self._lit(n.args["high"], f, acc),
                }
            }
        if isinstance(n, exp.Is):
            raise Unsupported("IS NULL tests are not in the concept language")
        if isinstance(n, exp.Like | exp.ILike):
            raise Unsupported("LIKE patterns are not in the concept language")
        raise Unsupported(f"{type(n).__name__} is not in the concept language")


def conjuncts(node: exp.Expression) -> list[exp.Expression]:
    if isinstance(node, exp.Paren):
        return conjuncts(node.this)
    if isinstance(node, exp.And):
        return [*conjuncts(node.this), *conjuncts(node.expression)]
    return [node]


def expr_text(expr: dict[str, Any]) -> str:
    """Plain rendering for people: the same wording the compiler uses, without compiling."""
    ((k, body),) = expr.items()
    sym = {"eq": "=", "ne": "!=", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}
    if k in ("all", "any"):
        j = " and " if k == "all" else " or "
        return "(" + j.join(expr_text(c) for c in body) + ")"
    if k == "not":
        return "not " + expr_text(body)
    if k in sym:
        return f"{body['field']} {sym[k]} {body['value']!r}"
    if k == "in":
        return f"{body['field']} in ({', '.join(repr(v) for v in body['values'])})"
    if k == "between":
        return f"{body['field']} between {body['low']!r} and {body['high']!r}"
    return k


def flatten_all(parts: list[dict[str, Any]]) -> dict[str, Any]:
    flat: list[dict[str, Any]] = []
    for p in parts:
        flat.extend(p["all"] if list(p) == ["all"] else [p])
    return flat[0] if len(flat) == 1 else {"all": flat}
