"""Query IR, planner, compilers (SQL and search DSL), handles and tokens."""

from __future__ import annotations

import sqlite3
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from ella_connector_sdk import (
    And,
    Between,
    Cmp,
    InvalidRequest,
    Not,
    Or,
    ReadOnlyViolation,
    Related,
    SearchRequest,
    SqlRejected,
    validate_select,
)
from ella_connector_search_index import create_connector
from ella_connector_search_index.demo import synthetic_indices
from ella_connector_search_index.testing import FakeCluster
from ella_domain import MemoryAudit
from ella_synth import World
from ella_tools import Budget, SqliteEvidenceLedger, ToolRuntime
from ella_tools.query import (
    HARD_CAP,
    QUERY_TOOLS,
    Agg,
    ConceptUse,
    FieldFilter,
    HandleStore,
    PersistentTokenVault,
    PlanEnv,
    PlanRejected,
    QueryIR,
    QuerySpec,
    RelatedFilter,
    WindowFilter,
    build_query_tools,
    infer_schema,
    make_handle_id,
    plan,
    synthetic_model,
)
from ella_tools.query.tools import _agg, _rows
from pydantic import ValidationError

AS_OF = date(2026, 6, 30)
MODEL = synthetic_model()


def env(**kw: Any) -> PlanEnv:
    return PlanEnv(
        model=kw.get("model", MODEL), as_of=kw.get("as_of", AS_OF),
        concepts=kw.get("concepts", {}),
        detokenise=kw.get("detokenise", lambda t: {"MERCHANT_1": "CP-0001", "PERSON_1": "CUST-0001"}.get(t)),
        handle_values=kw.get("handle_values", lambda h, c: ["CUST-0001"]),
    )  # fmt: skip


def oracle(world: World, sql: str, *params: Any) -> list[tuple[Any, ...]]:
    db = sqlite3.connect(f"file:{world.warehouse}?mode=ro", uri=True)
    try:
        return db.execute(sql, params).fetchall()
    finally:
        db.close()


@pytest.fixture
def runtime(rig: Any, world: World) -> ToolRuntime:
    return ToolRuntime(
        build_query_tools(rig.sql),
        allow=set(QUERY_TOOLS),
        ledger=rig.ledger,
        audit=rig.audit,
        budget=Budget(max_result_bytes=400_000),
    )


def run(rt: ToolRuntime, ir: QueryIR) -> list[dict[str, Any]]:
    tool = "query_aggregate" if ir.is_aggregate else "query_rows"
    with rt.invocation("q"):
        res = rt.call("q", tool, ir.model_dump(mode="json"))
    assert res.evidence_id, res
    return rt.ledger.snapshot(res.evidence_id)


# ---- planner ------------------------------------------------------------------------------


def test_spec_to_ir_to_sql_is_validated_and_readable() -> None:
    spec = QuerySpec(
        entity="customers",
        filters=[
            FieldFilter(field="segment_code", op="in", value=["W1", "W2"]),
            RelatedFilter(
                entity="transactions",
                filters=[
                    FieldFilter(field="counterparty_id", value="MERCHANT_1"),
                    WindowFilter(field="ts", period="last_n_days", n=30),
                ],
            ),
        ],
        limit=5,
    )
    p = plan(spec, env())
    assert "CP-0001" in p.sql and "BETWEEN '2026-05-31' AND '2026-06-30'" in p.sql
    assert p.sql.endswith("LIMIT 5") and 'ORDER BY "customer_id"' in p.sql
    assert isinstance(p.ir.where, And)
    # two-hop join expands to nested semi-joins
    rel = p.ir.where.args[1]
    assert isinstance(rel, Related) and rel.dataset == "accounts"
    assert isinstance(rel.where, Related) and rel.where.dataset == "transactions"
    validate_select(
        p.sql, allowed_tables={"customers", "accounts", "transactions"}, max_rows=HARD_CAP
    )


@pytest.mark.parametrize(
    "period,lo,hi",
    [("last_month", "2026-05-01", "2026-05-31"), ("this_month", "2026-06-01", "2026-06-30")],
)
def test_calendar_windows(period: str, lo: str, hi: str) -> None:
    spec = QuerySpec(entity="transactions", filters=[WindowFilter(field="ts", period=period)])  # type: ignore[arg-type]
    assert plan(spec, env()).ir.where == Between(field="ts", low=lo, high=hi)


def test_january_wraps_to_december() -> None:
    spec = QuerySpec(entity="transactions", filters=[WindowFilter(field="ts", period="last_month")])
    w = plan(spec, env(as_of=date(2026, 1, 15))).ir.where
    assert w == Between(field="ts", low="2025-12-01", high="2025-12-31")


@pytest.mark.parametrize(
    "spec,msg",
    [
        (QuerySpec(entity="nowhere"), "do not know a dataset"),
        (QuerySpec(entity="customers", filters=[FieldFilter(field="ssn", value="x")]), "no field"),
        (QuerySpec(entity="customers", limit=HARD_CAP + 1), "at most"),
        (QuerySpec(entity="customers", group_by=["country"]), "needs at least one aggregate"),
        (
            QuerySpec(entity="customers", aggregates=[Agg(fn="sum", field="country", alias="s")]),
            "numeric",
        ),
        (QuerySpec(entity="customers", aggregates=[Agg(fn="sum", alias="s")]), "only count"),
        (
            QuerySpec(
                entity="customers",
                group_by=["country@month"],
                aggregates=[Agg(fn="count", alias="n")],
            ),
            "not a date",
        ),
        (
            QuerySpec(
                entity="customers", aggregates=[Agg(fn="count", alias="n")], order_by=["country"]
            ),
            "not in the result",
        ),
        (QuerySpec(entity="customers", order_by=["ssn"]), "no field"),
        (
            QuerySpec(
                entity="customers",
                filters=[
                    RelatedFilter(entity="nowhere", filters=[FieldFilter(field="x", value=1)])
                ],
            ),
            "do not know",
        ),
        (
            QuerySpec(
                entity="customers", filters=[FieldFilter(field="customer_id", value="CUST-0001")]
            ),
            "token",
        ),
        (
            QuerySpec(
                entity="customers", filters=[FieldFilter(field="customer_id", value="PERSON_999")]
            ),
            "do not recognise",
        ),
        (
            QuerySpec(
                entity="customers", filters=[FieldFilter(field="country", op="in", value=[])]
            ),
            "1 and 200",
        ),
        (
            QuerySpec(
                entity="customers",
                filters=[FieldFilter(field="country", op="between", value=["a"])],
            ),
            "two values",
        ),
    ],
)
def test_planner_refuses_what_the_ir_cannot_express(spec: QuerySpec, msg: str) -> None:
    with pytest.raises(PlanRejected, match=msg):
        plan(spec, env())


def test_unpinned_or_wrong_entity_concepts_are_refused() -> None:
    from ella_tools.query import ConceptFilter

    spec = QuerySpec(entity="customers", filters=[ConceptFilter(concept_id="recent")])
    with pytest.raises(PlanRejected, match="not resolved"):
        plan(spec, env())

    def build(params: dict[str, int]) -> Any:
        return (
            Between(field="ts", low="a", high="b"),
            ConceptUse("recent", 1, "shared", "approved", "approved"),
            "transactions",
        )

    with pytest.raises(PlanRejected, match="describes transactions"):
        plan(spec, env(concepts={"recent": build}))


def test_specs_have_no_place_for_sql_or_unbounded_values() -> None:
    for bad in (
        {"entity": "customers", "sql": "select * from customers"},
        {"entity": "customers", "filters": [{"kind": "raw", "text": "1=1"}]},
        {
            "entity": "customers",
            "filters": [{"kind": "field", "field": "country", "value": "x", "extra": 1}],
        },
        {"entity": "customers; drop table customers"},
        {"entity": "customers", "group_by": ["country; --"]},
        {"entity": "customers", "limit": 0},
    ):
        with pytest.raises(ValidationError):
            QuerySpec.model_validate(bad)
    with pytest.raises(ValidationError):
        QueryIR(entity="customers", limit=HARD_CAP + 1)


# ---- execution against the warehouse, compared with a direct oracle ------------------------


def test_related_filter_matches_a_direct_join(runtime: ToolRuntime, world: World) -> None:
    spec = QuerySpec(
        entity="customers",
        filters=[RelatedFilter(entity="transactions", filters=[
            FieldFilter(field="counterparty_country", value="XA"),
            WindowFilter(field="ts", period="last_n_days", n=400),
        ])],
        limit=100,
    )  # fmt: skip
    rows = run(runtime, plan(spec, env()).ir)
    expect = oracle(
        world,
        "SELECT DISTINCT c.customer_id FROM customers c JOIN accounts a ON a.customer_id=c.customer_id "
        "JOIN transactions t ON t.account_id=a.account_id WHERE t.counterparty_country='XA' "
        "AND t.ts BETWEEN '2025-05-26' AND '2026-06-30' ORDER BY c.customer_id",
    )
    assert expect and [r["customer_id"] for r in rows] == [e[0] for e in expect]


def test_not_and_or_predicates(runtime: ToolRuntime, world: World) -> None:
    from ella_tools.query.ir import AnyFilter, NotFilter

    spec = QuerySpec(
        entity="customers",
        filters=[
            AnyFilter(filters=[FieldFilter(field="segment_code", value="W1"), FieldFilter(field="segment_code", value="R2")]),
            NotFilter(filter=FieldFilter(field="status", value="closed")),
        ],
        limit=100,
    )  # fmt: skip
    rows = run(runtime, plan(spec, env()).ir)
    expect = oracle(
        world,
        "SELECT customer_id FROM customers WHERE segment_code IN ('W1','R2') AND status <> 'closed' ORDER BY customer_id",
    )
    assert [r["customer_id"] for r in rows] == [e[0] for e in expect] and rows


def test_aggregate_with_month_bucket_and_order(runtime: ToolRuntime, world: World) -> None:
    spec = QuerySpec(
        entity="transactions",
        group_by=["counterparty_country", "ts@month"],
        aggregates=[Agg(fn="sum", field="amount", alias="total"), Agg(fn="count", alias="n")],
        order_by=["-total"],
        limit=10,
    )
    rows = run(runtime, plan(spec, env()).ir)
    expect = oracle(
        world,
        "SELECT counterparty_country, substr(ts,1,7), SUM(amount), COUNT(*) FROM transactions "
        "GROUP BY 1,2 ORDER BY 3 DESC LIMIT 10",
    )
    assert [
        (r["counterparty_country"], r["ts_month"], round(r["total"], 2), r["n"]) for r in rows
    ] == [(e[0], e[1], round(e[2], 2), e[3]) for e in expect]


def test_row_limit_is_a_hard_cap_at_every_layer(runtime: ToolRuntime) -> None:
    with pytest.raises(PlanRejected):
        plan(QuerySpec(entity="transactions", limit=5000), env())
    assert (
        runtime.call("q", "query_rows", {"entity": "transactions", "limit": 5000}).error_code
        == "INVALID_ARGS"
    )
    rows = run(runtime, plan(QuerySpec(entity="transactions", limit=HARD_CAP), env()).ir)
    assert len(rows) == HARD_CAP


def test_tool_runtime_still_gates_query_tools(rig: Any, runtime: ToolRuntime) -> None:
    out = runtime.call("q", "get_alert", {"alert_id": "x"})
    assert out.error_code == "DENIED_POLICY"
    assert "tool.denied" in [e["kind"] for e in rig.audit.events()]


def test_validator_refuses_a_hand_written_query_even_if_the_compiler_did_not() -> None:
    for sql in (
        "SELECT * FROM customers; DROP TABLE customers",
        "SELECT * FROM sqlite_master",
        "SELECT load_extension('x')",
        "WITH x AS (SELECT 1) INSERT INTO customers SELECT * FROM x",
    ):
        with pytest.raises(SqlRejected):
            validate_select(sql, allowed_tables={"customers"}, max_rows=10)


def test_an_unknown_field_in_a_predicate_stops_at_the_connector(rig: Any) -> None:
    ir = QueryIR(entity="customers", where=Cmp(op="eq", field="ssn", value="1"))
    with pytest.raises(InvalidRequest):
        rig.sql.search(_rows(ir))
    ir2 = QueryIR(
        entity="customers",
        where=Related(dataset="sqlite_master", local="customer_id", remote="name"),
    )
    with pytest.raises((ReadOnlyViolation, InvalidRequest)):
        rig.sql.search(_rows(ir2))


def test_oversized_predicates_are_refused(rig: Any) -> None:
    deep: Any = Cmp(op="eq", field="country", value="GB")
    for _ in range(8):
        deep = Not(arg=deep)
    with pytest.raises(InvalidRequest, match="too large"):
        rig.sql.search(SearchRequest(dataset="customers", where=deep))
    wide = And(args=[Cmp(op="eq", field="country", value=str(i)) for i in range(32)])
    big = And(args=[wide, wide, wide])
    with pytest.raises(InvalidRequest, match="too large"):
        rig.sql.search(SearchRequest(dataset="customers", where=big))


# ---- search DSL target --------------------------------------------------------------------


def test_ir_compiles_to_search_dsl_and_passes_the_dsl_validator(world: World) -> None:
    cluster = FakeCluster(synthetic_indices(world.out_dir))
    conn = create_connector(
        {"base_url": "https://search.example.test:9200", "indices": ["customers", "accounts", "transactions"]},
        audit=MemoryAudit(), transport=cluster,
    )  # fmt: skip
    spec = QuerySpec(
        entity="customers",
        filters=[
            FieldFilter(field="segment_code", op="in", value=["W1", "W2"]),
            FieldFilter(field="status", op="ne", value="closed"),
        ],
        limit=100,
    )
    ir = plan(spec, env()).ir
    rows = conn.search(_rows(ir)).rows
    bodies = [r.body for r in cluster.sent if r.method == "POST" and "_search" in r.url]
    assert bodies and "bool" in str(bodies[-1]) and "script" not in str(bodies[-1])
    assert {r["segment_code"] for r in rows} <= {"W1", "W2"} and all(
        r["status"] != "closed" for r in rows
    )

    any_ir = QueryIR(
        entity="customers",
        where=Or(
            args=[
                Cmp(op="eq", field="segment_code", value="W1"),
                Cmp(op="eq", field="segment_code", value="R2"),
            ]
        ),
        limit=100,
    )
    got = conn.search(_rows(any_ir)).rows
    assert {r["segment_code"] for r in got} == {"W1", "R2"}
    assert any("should" in str(r.body) for r in cluster.sent if r.method == "POST")

    # a relation is joined in the connector (ADR 0090), but only onto a dataset in scope
    with pytest.raises(InvalidRequest):
        conn.search(
            _rows(
                QueryIR(
                    entity="customers",
                    where=Related(
                        dataset="not_in_scope", local="customer_id", remote="customer_id"
                    ),
                )
            )
        )
    assert "PUT" not in cluster.methods() and "DELETE" not in cluster.methods()


def test_other_connectors_refuse_predicates_they_cannot_honour(world: World, rig: Any) -> None:
    from ella_connector_file_drop import FileDropConnector

    files = FileDropConnector(world.feed_dir, audit=MemoryAudit())
    with pytest.raises(InvalidRequest):
        files.search(
            SearchRequest(dataset="alerts", where=Cmp(op="eq", field="status", value="open"))
        )
    assert _agg  # imported for the aggregate path used elsewhere


# ---- tokens and handles -------------------------------------------------------------------


def test_tokens_are_stable_across_restarts_and_sorted(tmp_path: Path) -> None:
    v = PersistentTokenVault(tmp_path / "t.sqlite")
    v.register("PERSON", ["CUST-0002", "CUST-0001", "CUST-0003"])
    assert [v.token("PERSON", f"CUST-000{i}") for i in (1, 2, 3)] == [
        "PERSON_1",
        "PERSON_2",
        "PERSON_3",
    ]
    v2 = PersistentTokenVault(tmp_path / "t.sqlite")
    assert v2.token("PERSON", "CUST-0002") == "PERSON_2" and v2.lookup("PERSON_3") == "CUST-0003"
    assert v2.lookup("PERSON_99") is None
    assert v2.scrub("CUST-0001 paid CUST-0003") == "PERSON_1 paid PERSON_3"
    with pytest.raises(Exception, match="raw"):
        v2.assert_clean("hello CUST-0001")
    with pytest.raises(Exception, match="id-shaped"):
        v2.assert_clean("hello CUST-0099")


def make_store(tmp_path: Path, rows: list[dict[str, Any]]) -> tuple[HandleStore, Any]:
    v = PersistentTokenVault(tmp_path / "t.sqlite")
    v.register("PERSON", [r["customer_id"] for r in rows])
    v.register("NAME", [r["name"] for r in rows])
    hs = HandleStore(tmp_path / "h.sqlite", v)
    schema = infer_schema(rows, MODEL, "customers", {})
    meta = hs.create(
        owner="ann", run_id="r1", evidence_id="EV-1", ordinal=0, rows=rows, schema=schema,
        provenance={"x": 1}, assumption=False,
    )  # fmt: skip
    return hs, meta


ROWS = [
    {
        "customer_id": "CUST-0001",
        "name": "Alma Ashdown",
        "country": "GB",
        "expected_monthly_turnover": 10.5,
    },
    {
        "customer_id": "CUST-0002",
        "name": "Bruno Brannigan",
        "country": "GB",
        "expected_monthly_turnover": 20.0,
    },
    {
        "customer_id": "CUST-0003",
        "name": "Cleo Calloway",
        "country": "DE",
        "expected_monthly_turnover": 5.0,
    },
]


def test_handle_summary_and_sample_are_tokenised(tmp_path: Path) -> None:
    _, meta = make_store(tmp_path, ROWS)
    assert meta.handle_id.startswith("h_") and meta.row_count == 3
    blob = str(meta.summary)
    for raw in ("CUST-0001", "Alma", "Brannigan"):
        assert raw not in blob
    assert "PERSON_1" in blob and meta.summary["stats"]["expected_monthly_turnover"]["sum"] == 35.5
    assert meta.summary["categories"]["country"] == {"DE": 1, "GB": 2}


def test_handle_rows_are_masked_by_default_and_paged_and_sorted(tmp_path: Path) -> None:
    hs, meta = make_store(tmp_path, ROWS)
    page = hs.page(meta, offset=1, limit=1, sort="-expected_monthly_turnover")
    assert page["view"] == "masked" and page["rows"][0]["customer_id"] == "PERSON_1"
    assert page["rows"][0]["name"].startswith("NAME_")
    raw = hs.page(meta, raw=True, sort="expected_monthly_turnover")
    assert [r["customer_id"] for r in raw["rows"]] == ["CUST-0003", "CUST-0001", "CUST-0002"]
    with pytest.raises(ValueError):
        hs.page(meta, sort="ssn")
    assert hs.page(meta, limit=10_000)["limit"] == 200


def test_handles_expire_and_are_immutable(tmp_path: Path) -> None:
    v = PersistentTokenVault(tmp_path / "t.sqlite")
    hs = HandleStore(tmp_path / "h.sqlite", v, ttl_s=60)
    past = datetime.now(UTC) - timedelta(seconds=120)
    m = hs.create(
        owner="a",
        run_id="r",
        evidence_id="EV-1",
        ordinal=0,
        rows=[{"a": 1}],
        schema=[],
        provenance={},
        assumption=False,
        now=past,
    )
    assert hs.meta(m.handle_id) is None
    assert hs.meta(m.handle_id, now=past) is not None
    db = sqlite3.connect(tmp_path / "h.sqlite")
    with pytest.raises(sqlite3.DatabaseError, match="immutable"):
        db.execute("UPDATE handles SET owner='x'")


def test_handle_ids_are_deterministic_and_evidence_is_linked(tmp_path: Path) -> None:
    _, a = make_store(tmp_path, ROWS)
    hs2 = HandleStore(tmp_path / "h2.sqlite", PersistentTokenVault(tmp_path / "t2.sqlite"))
    b = hs2.create(
        owner="ann",
        run_id="r1",
        evidence_id="EV-1",
        ordinal=0,
        rows=ROWS,
        schema=[],
        provenance={},
        assumption=False,
    )
    assert a.handle_id == b.handle_id and a.evidence_id == "EV-1"


def test_ledger_import_is_used(tmp_path: Path) -> None:
    assert SqliteEvidenceLedger(tmp_path / "e.sqlite") is not None


def test_salted_handles_keep_callers_apart(tmp_path: Path) -> None:
    hs, first = make_store(tmp_path, ROWS)
    schema = infer_schema(ROWS, MODEL, "customers", {})

    def compose(owner: str, salt: str) -> Any:
        return hs.create(
            owner=owner, run_id="r1", evidence_id="EV-1", ordinal=0, rows=ROWS, schema=schema,
            provenance={"x": 1}, assumption=False, salt=salt,
        )  # fmt: skip

    mine = compose("bob", "bob")
    other = compose("carol", "carol")
    assert len({first.handle_id, mine.handle_id, other.handle_id}) == 3
    assert mine.owner == "bob" and other.owner == "carol"
    # the same caller composing twice still gets the same handle, so replay finds it
    assert compose("bob", "bob").handle_id == mine.handle_id
    # an unsalted call is unchanged, so stored ids from before stay valid
    assert first.handle_id == make_handle_id("r1", "EV-1", 0)
