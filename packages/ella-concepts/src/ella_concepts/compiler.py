"""Deterministic compiler: concept definition tree to the query predicate.

Pure function of (definition, parameter values, reference date). No model, no SQL text.
`as_of` is the reference date for relative windows; it is an argument so that the same
inputs always give the same predicate.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from ella_connector_sdk import And, Between, Cmp, InList, Not, Or, Predicate, Related

from .model import FIELD_SHAPE, ConceptDef, Param, Scalar

MAX_DEPTH = 6
MAX_NODES = 48
_CMP = ("eq", "ne", "gt", "gte", "lt", "lte")
_SYMBOL = {"eq": "=", "ne": "!=", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}
FieldCheck = Callable[[str], set[str] | None]  # entity -> its fields, or None if unknown


class ConceptError(ValueError):
    """The definition is not valid or cannot be compiled."""


@dataclass(frozen=True)
class Compiled:
    predicate: Predicate
    entity: str
    params: dict[str, int]  # parameter values actually used, defaults filled in
    text: str  # plain-language rendering for the user


def bind_params(defs: list[Param], given: Mapping[str, Any] | None) -> dict[str, int]:
    given = dict(given or {})
    known = {p.name for p in defs}
    extra = set(given) - known
    if extra:
        raise ConceptError(f"unknown parameter(s): {sorted(extra)}")
    out: dict[str, int] = {}
    for p in defs:
        v = given.get(p.name, p.default)
        if isinstance(v, bool) or not isinstance(v, int):
            raise ConceptError(f"parameter {p.name} must be an integer")
        try:
            out[p.name] = p.check(v)
        except ValueError as e:
            raise ConceptError(str(e)) from e
    return out


def compile_concept(
    d: ConceptDef,
    *,
    as_of: date,
    params: Mapping[str, Any] | None = None,
    fields: FieldCheck | None = None,
) -> Compiled:
    bound = bind_params(d.parameters, params)
    ctx = _Ctx(bound, as_of, fields)
    pred, text = ctx.node(d.expr, d.entity, 0)
    return Compiled(pred, d.entity, bound, text)


def validate_definition(d: ConceptDef, fields: FieldCheck | None = None) -> None:
    """Compile at the default, minimum and maximum of every parameter: all three must work."""
    for pick in ("default", "min", "max"):
        vals = {p.name: getattr(p, pick) for p in d.parameters}
        compile_concept(d, as_of=date(2000, 1, 1), params=vals, fields=fields)
    for p in d.parameters:
        if not p.min <= p.default <= p.max:
            raise ConceptError(f"parameter {p.name}: default is outside min and max")


class _Ctx:
    def __init__(self, params: dict[str, int], as_of: date, fields: FieldCheck | None) -> None:
        self.params, self.as_of, self.fields = params, as_of, fields
        self.count = 0

    def _field(self, name: Any, entity: str) -> str:
        if not isinstance(name, str) or not FIELD_SHAPE.match(name):
            raise ConceptError(f"bad field name {name!r}")
        if self.fields is not None:
            known = self.fields(entity)
            if known is None:
                raise ConceptError(f"unknown entity {entity!r}")
            if name not in known:
                raise ConceptError(f"{entity} has no field {name!r}")
        return name

    def _value(self, v: Any) -> tuple[Scalar, str]:
        if isinstance(v, dict):
            if set(v) != {"param"} or v["param"] not in self.params:
                raise ConceptError("a value object must be {param: <declared name>}")
            n = self.params[v["param"]]
            return n, f":{v['param']}={n}"
        if isinstance(v, bool) or not isinstance(v, str | int | float):
            raise ConceptError(f"values are strings or numbers, got {type(v).__name__}")
        return v, repr(v)

    def _int(self, v: Any) -> int:
        val, _ = self._value(v)
        if isinstance(val, bool) or not isinstance(val, int) or val < 0 or val > 3660:
            raise ConceptError("days must be an integer from 0 to 3660")
        return val

    def node(self, n: Any, entity: str, depth: int) -> tuple[Predicate, str]:
        self.count += 1
        if self.count > MAX_NODES or depth > MAX_DEPTH:
            raise ConceptError("definition is too large or too deeply nested")
        if not isinstance(n, dict) or len(n) != 1:
            raise ConceptError("each node is a mapping with exactly one key")
        ((key, body),) = n.items()
        if key in ("all", "any"):
            if not isinstance(body, list) or not body:
                raise ConceptError(f"'{key}' needs a non-empty list")
            parts = [self.node(c, entity, depth + 1) for c in body]
            preds = [p for p, _ in parts]
            joiner = " and " if key == "all" else " or "
            text = "(" + joiner.join(t for _, t in parts) + ")"
            return (And(args=preds) if key == "all" else Or(args=preds)), text
        if key == "not":
            p, t = self.node(body, entity, depth + 1)
            return Not(arg=p), f"not {t}"
        if key in _CMP:
            self._shape(key, body, {"field", "value"})
            f = self._field(body["field"], entity)
            v, vt = self._value(body["value"])
            return Cmp(op=key, field=f, value=v), f"{f} {_SYMBOL[key]} {vt}"
        if key == "in":
            self._shape(key, body, {"field", "values"})
            f = self._field(body["field"], entity)
            vals = body["values"]
            if not isinstance(vals, list) or not vals or len(vals) > 200:
                raise ConceptError("'in' needs 1 to 200 values")
            lits = [self._value(x)[0] for x in vals]
            return InList(field=f, value=lits), f"{f} in ({', '.join(repr(x) for x in lits)})"
        if key == "between":
            self._shape(key, body, {"field", "low", "high"})
            f = self._field(body["field"], entity)
            lo, lt = self._value(body["low"])
            hi, ht = self._value(body["high"])
            return Between(field=f, low=lo, high=hi), f"{f} between {lt} and {ht}"
        if key == "within_last":
            self._shape(key, body, {"field", "days"})
            f = self._field(body["field"], entity)
            days = self._int(body["days"])
            start = (self.as_of - timedelta(days=days)).isoformat()
            return (
                Between(field=f, low=start, high=self.as_of.isoformat()),
                f"{f} within the last {days} days (to the reference date)",
            )
        if key == "related":
            self._shape(key, body, {"entity", "local", "remote", "where"})
            other = body["entity"]
            if not isinstance(other, str):
                raise ConceptError("related.entity must be a name")
            local = self._field(body["local"], entity)
            remote = self._field(body["remote"], other)
            p, t = self.node(body["where"], other, depth + 1)
            return (
                Related(dataset=other, local=local, remote=remote, where=p),
                f"has {other} where {t}",
            )
        raise ConceptError(f"unknown node {key!r}")

    @staticmethod
    def _shape(key: str, body: Any, keys: set[str]) -> None:
        if not isinstance(body, dict) or set(body) != keys:
            raise ConceptError(f"'{key}' needs exactly the keys {sorted(keys)}")
