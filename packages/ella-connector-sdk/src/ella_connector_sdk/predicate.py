"""Compile a boolean predicate tree to parametrised SQL. Shared by the SQL connectors.

Names are checked against the dataset's real columns before they are quoted, values are
always bound parameters, and the tree is size-limited. The output is still passed through
the SQL validator by the session; this module being careful is not what the read-only claim
rests on.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .errors import InvalidRequest
from .protocol import (
    MAX_PREDICATE_DEPTH,
    MAX_PREDICATE_NODES,
    And,
    Between,
    Cmp,
    InList,
    Not,
    Or,
    Predicate,
    Related,
)

_OPS = {"eq": "=", "ne": "<>", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}


def predicate_to_sql(
    pred: Predicate, dataset: str, columns_of: Callable[[str], set[str]]
) -> tuple[str, list[Any]]:
    """Return (sql fragment, params). `columns_of` must raise for a dataset that is not approved."""
    params: list[Any] = []
    count = 0

    def q(dataset: str, name: str) -> str:
        if name not in columns_of(dataset):
            raise InvalidRequest(f"unknown field {name!r} on {dataset!r}")
        return f'"{name}"'

    def walk(p: Predicate, ds: str, depth: int) -> str:
        nonlocal count
        count += 1
        if count > MAX_PREDICATE_NODES or depth > MAX_PREDICATE_DEPTH:
            raise InvalidRequest("predicate is too large or too deeply nested")
        if isinstance(p, Cmp):
            params.append(p.value)
            return f"{q(ds, p.field)} {_OPS[p.op]} ?"
        if isinstance(p, InList):
            if not p.value:
                return "0 = 1"
            params.extend(p.value)
            return f"{q(ds, p.field)} IN ({', '.join('?' for _ in p.value)})"
        if isinstance(p, Between):
            params.extend([p.low, p.high])
            return f"{q(ds, p.field)} BETWEEN ? AND ?"
        if isinstance(p, And | Or):
            joiner = " AND " if isinstance(p, And) else " OR "
            return "(" + joiner.join(walk(a, ds, depth + 1) for a in p.args) + ")"
        if isinstance(p, Not):
            return f"(NOT {walk(p.arg, ds, depth + 1)})"
        if isinstance(p, Related):
            local = q(ds, p.local)
            remote = q(p.dataset, p.remote)
            inner = f'SELECT {remote} FROM "{p.dataset}"'  # noqa: S608
            if p.where is not None:
                inner += " WHERE " + walk(p.where, p.dataset, depth + 1)
            return f"{local} IN ({inner})"
        raise InvalidRequest("unsupported predicate")

    return walk(pred, dataset, 0), params


def refuse_where(request: object) -> None:
    """For connectors that cannot honour a predicate tree: refuse rather than ignore it."""
    if getattr(request, "where", None) is not None:
        raise InvalidRequest("this connector does not support boolean predicates")
    if getattr(request, "order_by", None) and type(request).__name__ == "AggregateRequest":
        raise InvalidRequest("this connector does not support ordering an aggregate")
