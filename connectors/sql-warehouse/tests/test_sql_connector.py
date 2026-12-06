from __future__ import annotations

import pytest
from ella_connector_sdk import (
    AggregateRequest,
    Filter,
    GetRequest,
    InvalidRequest,
    Metric,
    SearchRequest,
)
from ella_connector_sql_warehouse import SqlWarehouseConnector
from ella_domain import MemoryAudit
from ella_synth import World


@pytest.fixture
def conn(world: World) -> SqlWarehouseConnector:
    return SqlWarehouseConnector(world.warehouse, audit=MemoryAudit())


def test_describe_lists_columns_and_key(conn: SqlWarehouseConnector) -> None:
    d = conn.describe("transactions")
    assert d.key == "txn_id"
    assert {c.name for c in d.columns} >= {"account_id", "ts", "amount", "direction"}


def test_search_filters_orders_and_flags_truncation(conn: SqlWarehouseConnector) -> None:
    r = conn.search(
        SearchRequest(
            dataset="transactions",
            filters=[
                Filter(field="account_id", value="ACC-0001"),
                Filter(field="ts", op="gte", value="2026-06-01"),
            ],
            order_by=["-ts"],
            limit=3,
        )
    )
    assert len(r.rows) == 3 and r.truncated
    assert r.rows[0]["ts"] >= r.rows[1]["ts"] >= r.rows[2]["ts"]
    assert all(x["account_id"] == "ACC-0001" for x in r.rows)


def test_in_filter_and_empty_in(conn: SqlWarehouseConnector) -> None:
    ids = ["CUST-0001", "CUST-0002"]
    r = conn.search(
        SearchRequest(
            dataset="customers", filters=[Filter(field="customer_id", op="in", value=ids)]
        )
    )
    assert sorted(x["customer_id"] for x in r.rows) == ids
    r = conn.search(
        SearchRequest(dataset="customers", filters=[Filter(field="customer_id", op="in", value=[])])
    )
    assert r.rows == []


def test_get_by_key(conn: SqlWarehouseConnector) -> None:
    r = conn.get(GetRequest(dataset="customers", key="CUST-0001"))
    assert len(r.rows) == 1 and r.rows[0]["customer_id"] == "CUST-0001"
    assert conn.get(GetRequest(dataset="customers", key="nope")).rows == []


def test_aggregate_group_and_metrics(conn: SqlWarehouseConnector) -> None:
    r = conn.aggregate(
        AggregateRequest(
            dataset="transactions",
            group_by=["direction"],
            metrics=[
                Metric(fn="count", alias="n"),
                Metric(fn="sum", field="amount", alias="total"),
            ],
            filters=[Filter(field="account_id", value="ACC-0001")],
        )
    )
    assert {x["direction"] for x in r.rows} <= {"credit", "debit"}
    assert all(x["n"] > 0 and x["total"] > 0 for x in r.rows)


@pytest.mark.parametrize("alias", ["x y", "1x", "a;b", "a" * 40])
def test_bad_aliases_are_rejected(conn: SqlWarehouseConnector, alias: str) -> None:
    with pytest.raises(InvalidRequest):
        conn.aggregate(
            AggregateRequest(dataset="transactions", metrics=[Metric(fn="count", alias=alias)])
        )


def test_sum_star_is_rejected(conn: SqlWarehouseConnector) -> None:
    with pytest.raises(InvalidRequest):
        conn.aggregate(
            AggregateRequest(dataset="transactions", metrics=[Metric(fn="sum", alias="s")])
        )
