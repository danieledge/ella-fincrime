"""The translation layer: canonical requests in, source requests out, canonical rows back."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

import pytest
from ella_connector_sdk import (
    AggregateRequest,
    And,
    Between,
    Cmp,
    Filter,
    GetRequest,
    InList,
    InvalidRequest,
    Metric,
    Not,
    Or,
    Related,
    SearchRequest,
    UnknownDataset,
)
from ella_discovery import MappedConnector, build_doc
from ella_discovery.model import Decision, Transform
from ella_discovery.testing import Tables, Variant, discover, make_variant, sql_connector
from ella_domain import MemoryAudit

SEEDS = range(1, 9)
QUARTER = "2026-03-31"


def accepted(v: Variant, tmp: Path, tables_: Tables) -> tuple[MappedConnector, Variant]:
    res = discover(v, tmp)
    dec = {
        p.key: Decision(key=p.key, action="accept", by="t", at="")
        for p in res.proposals
        if p.target
    }
    # the reviewer supplies code meanings that the vocabulary does not know
    for p in res.proposals:
        if p.target in v.code_maps and p.validation and not p.validation.ok:
            dec[p.key] = Decision(
                key=p.key,
                action="edit",
                target=p.target,
                transform=Transform(kind="code_map", mapping=v.code_maps[p.target]),
                by="t",
                at="",
            )
    doc = build_doc("src", "r", res, dec, v.scope)
    return MappedConnector(sql_connector(v, MemoryAudit()), doc), v


@pytest.mark.parametrize("seed", SEEDS)
def test_rows_come_back_in_canonical_terms(tmp_path: Path, tables: Tables, seed: int) -> None:
    v = make_variant(
        tables,
        seed,
        "sql",
        "dev",
        "clean",
        multi_currency=seed % 2 == 0,
        explicit_minor=seed % 3 == 0,
        minor=seed % 3 == 0,
    )
    mc, _ = accepted(v, tmp_path, tables)
    assert set(mc.datasets) == {"customers", "accounts", "transactions"}
    # the connector returns at most 1000 rows, so compare the first quarter
    got = {
        r["txn_id"]: r
        for r in mc.search(
            SearchRequest(
                dataset="transactions", where=Cmp(op="lte", field="ts", value=QUARTER), limit=5000
            )
        ).rows
    }
    want = {r["txn_id"]: r for r in tables["transactions"] if r["ts"] <= QUARTER}
    assert len(want) > 300
    assert set(got) == set(want)
    for k, w in want.items():
        g = got[k]
        assert (
            g["ts"] == w["ts"] and g["direction"] == w["direction"] and g["channel"] == w["channel"]
        )
        assert (
            g["account_id"] == w["account_id"]
            and g["counterparty_country"] == w["counterparty_country"]
        )
        # minor units round to the currency's exponent, so the comparison is to a cent (a unit for JPY)
        assert abs(g["amount"] - w["amount"]) <= (0.5 if seed % 2 == 0 else 0.0051), (
            g["amount"],
            w["amount"],
        )


def test_every_amount_and_time_form_is_covered(tmp_path: Path, tables: Tables) -> None:
    seen: set[str] = set()
    for seed in range(1, 40):
        v = make_variant(tables, seed, "sql", "dev", "clean", multi_currency=seed % 2 == 0)
        seen |= set(v.expect_transform.values())
    assert {"identity", "scale", "scale_by_currency", "date_prefix", "epoch_s"} <= seen


@pytest.mark.parametrize("seed", SEEDS)
def test_filters_round_trip(tmp_path: Path, tables: Tables, seed: int) -> None:
    v = make_variant(
        tables, seed, "sql", "dev", "clean", multi_currency=seed % 2 == 0, explicit_minor=True
    )
    mc, _ = accepted(v, tmp_path, tables)
    txns = tables["transactions"]
    day = "2026-04-10"
    want = {t["txn_id"] for t in txns if t["ts"] == day}
    got = {
        r["txn_id"]
        for r in mc.search(
            SearchRequest(
                dataset="transactions", where=Between(field="ts", low=day, high=day), limit=5000
            )
        ).rows
    }
    assert got == want and want
    lo, hi = "2026-03-01", "2026-03-20"
    want = {t["txn_id"] for t in txns if lo <= t["ts"] <= hi}
    got = {
        r["txn_id"]
        for r in mc.search(
            SearchRequest(
                dataset="transactions",
                where=And(
                    args=[Cmp(op="gte", field="ts", value=lo), Cmp(op="lte", field="ts", value=hi)]
                ),
                limit=5000,
            )
        ).rows
    }
    assert got == want
    win = Between(field="ts", low="2026-02-01", high="2026-03-15")
    want = {
        t["txn_id"]
        for t in txns
        if t["direction"] == "debit"
        and t["channel"] in {"cash", "card"}
        and "2026-02-01" <= t["ts"] <= "2026-03-15"
    }
    where = And(
        args=[
            win,
            Cmp(op="eq", field="direction", value="debit"),
            InList(field="channel", value=["cash", "card"]),
        ]
    )
    assert {
        r["txn_id"]
        for r in mc.search(SearchRequest(dataset="transactions", where=where, limit=5000)).rows
    } == want
    want = {
        t["txn_id"]
        for t in txns
        if t["direction"] != "debit" and "2026-02-01" <= t["ts"] <= "2026-03-15"
    }
    where = And(args=[win, Not(arg=Cmp(op="eq", field="direction", value="debit"))])
    assert {
        r["txn_id"]
        for r in mc.search(SearchRequest(dataset="transactions", where=where, limit=5000)).rows
    } == want
    big = {
        t["txn_id"] for t in txns if t["amount"] >= 5000 and "2026-02-01" <= t["ts"] <= "2026-03-15"
    }
    where = And(args=[win, Cmp(op="gte", field="amount", value=5000)])
    got = {
        r["txn_id"]
        for r in mc.search(SearchRequest(dataset="transactions", where=where, limit=5000)).rows
    }
    if seed % 2:  # one currency: exact; mixed currencies convert by exponent per row
        assert got == big
    else:
        assert len(got) > 0 and abs(len(got) - len(big)) <= 3


def test_related_predicates_and_aggregates(tmp_path: Path, tables: Tables) -> None:
    v = make_variant(tables, 4, "sql", "dev", "clean", explicit_minor=True)
    mc, _ = accepted(v, tmp_path, tables)
    cust = tables["customers"][0]["customer_id"]
    accounts = {a["account_id"] for a in tables["accounts"] if a["customer_id"] == cust}
    where = Related(
        dataset="accounts",
        local="account_id",
        remote="account_id",
        where=Cmp(op="eq", field="customer_id", value=cust),
    )
    got = mc.search(
        SearchRequest(dataset="transactions", where=where, fields=["account_id"], limit=5000)
    ).rows
    assert {r["account_id"] for r in got} <= accounts and got
    agg = mc.aggregate(
        AggregateRequest(
            dataset="transactions",
            group_by=["direction"],
            metrics=[
                Metric(fn="sum", field="amount", alias="total"),
                Metric(fn="count", field="*", alias="n"),
            ],
        )
    )
    want: dict[str, float] = defaultdict(float)
    for t in tables["transactions"]:
        want[t["direction"]] += t["amount"]
    for r in agg.rows:
        assert abs(r["total"] - want[r["direction"]]) < 0.5 and r["direction"] in {
            "debit",
            "credit",
        }
    month = mc.aggregate(
        AggregateRequest(
            dataset="transactions",
            group_by=["ts@month"],
            metrics=[Metric(fn="count", field="*", alias="n")],
            limit=50,
        )
    )
    assert sum(r["n"] for r in month.rows) == len(
        tables["transactions"]
    )  # aggregates are not row-capped
    one = mc.get(GetRequest(dataset="customers", key=cust)).rows
    assert (
        one and one[0]["customer_id"] == cust and one[0]["risk_rating"] in {"low", "medium", "high"}
    )


def test_unsafe_requests_are_refused_not_guessed(tmp_path: Path, tables: Tables) -> None:
    v = make_variant(tables, 2, "sql", "dev", "clean", multi_currency=True, explicit_minor=True)
    mc, _ = accepted(v, tmp_path, tables)
    with pytest.raises(UnknownDataset):
        mc.search(SearchRequest(dataset="alerts"))
    with pytest.raises(InvalidRequest):  # a name that is not canonical
        mc.search(SearchRequest(dataset="transactions", fields=["amt_minor"]))
    with pytest.raises(InvalidRequest):  # a sum over amounts in mixed exponents
        mc.aggregate(
            AggregateRequest(
                dataset="transactions", metrics=[Metric(fn="sum", field="amount", alias="t")]
            )
        )
    with pytest.raises(InvalidRequest):
        mc.search(
            SearchRequest(
                dataset="transactions", filters=[Filter(field="amount", op="gt", value=1)], limit=1
            )
        )
    with pytest.raises(InvalidRequest):
        mc.aggregate(
            AggregateRequest(
                dataset="transactions",
                group_by=["ts"],
                metrics=[Metric(fn="count", field="*", alias="n")],
            )
        )
    assert Or  # imported for the predicate set above


def test_only_the_four_read_verbs_reach_the_source(tmp_path: Path, tables: Tables) -> None:
    v = make_variant(tables, 6, "sql", "dev", "clean", explicit_minor=True)
    mc, _ = accepted(v, tmp_path, tables)
    assert not any(hasattr(mc, n) for n in ("insert", "update", "delete", "execute", "write"))
    assert {n for n in dir(mc) if not n.startswith("_")} >= {
        "describe",
        "search",
        "get",
        "aggregate",
        "dispose",
        "manifest",
    }
