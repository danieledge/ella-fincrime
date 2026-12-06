"""T-SQL predicate compilation and parameter typing, without a server."""

from __future__ import annotations

import pytest
from ella_connector_sdk import InvalidRequest
from ella_connector_sdk.protocol import And, Between, Cmp, InList, Not, Or, Related
from ella_connector_sql_server.predicate import MAX_PARAMS, compile_where

COLS = {"txn": {"ref", "acct", "booked"}, "acc": {"acct", "owner"}}


def _cols(ds: str) -> set[str]:
    if ds not in COLS:
        raise InvalidRequest(f"unknown dataset {ds!r}")
    return COLS[ds]


def _from(ds: str) -> str:
    return {"txn": "[core].[txn]", "acc": "[dbo].[acc]"}[_cols(ds) and ds]


def test_comparisons_quote_names_and_bind_values() -> None:
    sql, params = compile_where(
        And(args=[Cmp(field="ref", op="eq", value="X'; DROP"), Between(field="booked", low=1, high=2)]),
        "txn", _cols, _from,
    )  # fmt: skip
    assert sql == "([ref] = ? AND [booked] BETWEEN ? AND ?)"
    assert params == ["X'; DROP", 1, 2]


def test_related_becomes_a_subselect_on_a_configured_dataset() -> None:
    sql, params = compile_where(
        Related(dataset="acc", local="acct", remote="acct", where=Cmp(field="owner", op="eq", value="C1")),
        "txn", _cols, _from,
    )  # fmt: skip
    assert sql == "[acct] IN (SELECT [acct] FROM [dbo].[acc] WHERE [owner] = ?)"
    assert params == ["C1"]


def test_unknown_columns_and_datasets_are_refused() -> None:
    with pytest.raises(InvalidRequest):
        compile_where(Cmp(field="nope", op="eq", value=1), "txn", _cols, _from)
    with pytest.raises(InvalidRequest):
        compile_where(Related(dataset="other", local="acct", remote="acct"), "txn", _cols, _from)


def test_empty_in_list_matches_nothing_and_not_or_nest() -> None:
    assert compile_where(InList(field="ref", value=[]), "txn", _cols, _from)[0] == "1 = 0"
    sql, _ = compile_where(
        Not(arg=Or(args=[Cmp(field="ref", op="eq", value=1), Cmp(field="acct", op="ne", value=2)])),
        "txn", _cols, _from,
    )  # fmt: skip
    assert sql == "(NOT ([ref] = ? OR [acct] <> ?))"


def test_too_many_values_for_one_statement_are_refused() -> None:
    with pytest.raises(InvalidRequest):
        compile_where(
            And(args=[InList(field="ref", value=list(range(500))) for _ in range(MAX_PARAMS // 500 + 1)]),
            "txn", _cols, _from,
        )  # fmt: skip
