"""Compile the SDK's predicate tree to a T-SQL WHERE fragment with bound parameters.

Same shape as the SDK's SQL compiler, with T-SQL quoting and schema-qualified tables, because
a relation to another dataset becomes `[col] IN (SELECT [col] FROM [schema].[table] WHERE ...)`
and the related table must be one of the configured datasets. Column names are checked against
the dataset's real columns before they are quoted; values are always parameters. The result
still goes through the validator and the driver gate like any other statement.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ella_connector_sdk import InvalidRequest
from ella_connector_sdk.protocol import (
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
MAX_PARAMS = 1500  # SQL Server allows 2100 parameters in one statement; leave room


def _q(name: str) -> str:
    return "[" + name.replace("]", "]]") + "]"


def compile_where(
    pred: Predicate,
    dataset: str,
    columns_of: Callable[[str], set[str]],
    from_of: Callable[[str], str],
) -> tuple[str, list[Any]]:
    """`columns_of` and `from_of` must raise for a dataset that is not configured."""
    params: list[Any] = []
    count = 0

    def col(ds: str, name: str) -> str:
        if name not in columns_of(ds):
            raise InvalidRequest(f"unknown field {name!r} on {ds!r}")
        return _q(name)

    def walk(p: Predicate, ds: str, depth: int) -> str:
        nonlocal count
        count += 1
        if count > MAX_PREDICATE_NODES or depth > MAX_PREDICATE_DEPTH:
            raise InvalidRequest("predicate is too large or too deeply nested")
        if isinstance(p, Cmp):
            params.append(p.value)
            return f"{col(ds, p.field)} {_OPS[p.op]} ?"
        if isinstance(p, InList):
            if not p.value:
                return "1 = 0"
            params.extend(p.value)
            return f"{col(ds, p.field)} IN ({', '.join('?' for _ in p.value)})"
        if isinstance(p, Between):
            params.extend([p.low, p.high])
            return f"{col(ds, p.field)} BETWEEN ? AND ?"
        if isinstance(p, And | Or):
            joiner = " AND " if isinstance(p, And) else " OR "
            return "(" + joiner.join(walk(a, ds, depth + 1) for a in p.args) + ")"
        if isinstance(p, Not):
            return f"(NOT {walk(p.arg, ds, depth + 1)})"
        if isinstance(p, Related):
            local = col(ds, p.local)
            remote = col(p.dataset, p.remote)
            inner = f"SELECT {remote} FROM {from_of(p.dataset)}"  # noqa: S608
            if p.where is not None:
                inner += " WHERE " + walk(p.where, p.dataset, depth + 1)
            return f"{local} IN ({inner})"
        raise InvalidRequest("unsupported predicate")

    sql = walk(pred, dataset, 0)
    if len(params) > MAX_PARAMS:
        raise InvalidRequest("predicate carries too many values for one statement")
    return sql, params
