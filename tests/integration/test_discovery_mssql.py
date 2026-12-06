"""Self-discovery against a real SQL Server 2022 container.

The synthetic world is loaded under renamed columns, with customers behind a view over a base
table that has other column names, accounts behind a synonym, minor-unit amounts, and a wide
table. The connector connects as least-privilege logins; a recording `DbApi` keeps every
statement it sent, and the server's own counters are read before and after.

Not run by default: `pytest -m integration tests/integration/test_discovery_mssql.py`.
"""

from __future__ import annotations

import itertools
import time
from collections.abc import Callable
from typing import Any

import pytest
from ella_connector_sdk import (
    EnvFileSecretResolver,
    PrivilegeGate,
    SearchRequest,
    WriteCapabilityDetected,
)
from ella_connector_sql_server import SqlServerConfig, TdsDb, create_connector
from ella_discovery.model import RunResult, SamplingLimits, ScopeSpec
from ella_discovery.pipeline import PipelineInput, run_pipeline
from ella_discovery.realsources import MssqlServer, RecordingDb, Shaped, write_statements
from ella_discovery.realworld import DB, mssql_dataset_config, shape_mssql
from ella_discovery.testing import Tables
from ella_domain import MemoryAudit

pytestmark = pytest.mark.integration

AS_OF = "2026-06-30"
APP = "ella-readonly"


@pytest.fixture(scope="module")
def shaped(mssql_server: MssqlServer, world_tables: Tables) -> Shaped:
    sh = shape_mssql(world_tables, seed=3)
    sh.load(mssql_server)
    return sh


def _objects(shaped: Shaped) -> dict[str, str]:
    """Dataset name -> qualified name of what the login must be able to read."""
    cfg = mssql_dataset_config(shaped)
    return {n: f"{d['schema']}.{d['table']}" for n, d in cfg.items()}


@pytest.fixture(scope="module")
def ro(mssql_server: MssqlServer, shaped: Shaped) -> str:
    """The account a source owner would create: SELECT on exactly the scoped objects, and on the
    table behind the synonym (a synonym is checked against its target). Nothing else."""
    objs = list(_objects(shaped).values())
    acct = next(o for n, o in _objects(shaped).items() if shaped.kinds.get(n) == "synonym")
    base = f"ledger.{acct.split('.')[1]}_t"
    grants = [f"GRANT SELECT ON OBJECT::{o} TO [ella_ro]" for o in objs]
    grants += [f"GRANT SELECT ON OBJECT::{base} TO [ella_ro]"]
    grants += ["GRANT SELECT ON OBJECT::dbo.wide_extract TO [ella_ro]",
               "GRANT SELECT ON OBJECT::dbo.typed_edge TO [ella_ro]"]  # fmt: skip
    return mssql_server.make_login(DB, "ella_ro", grants)


Build = Callable[..., Any]


@pytest.fixture
def build(mssql_server: MssqlServer, shaped: Shaped) -> Build:
    made: list[Any] = []

    def make(
        user: str, password: str, *, datasets: dict[str, dict[str, str]] | None = None,
        audit: Any = None, gate: PrivilegeGate | None = None, **kw: Any,
    ) -> tuple[Any, RecordingDb]:  # fmt: skip
        config: dict[str, Any] = {
            "host": "127.0.0.1", "port": mssql_server.port, "database": DB, "username": user,
            "password_ref": "env://IT_PW", "allow_plaintext": True, "timeout_s": 15,
            "datasets": datasets or mssql_dataset_config(shaped), **kw,
        }  # fmt: skip
        resolver = EnvFileSecretResolver({"IT_PW": password})
        cfg = SqlServerConfig.model_validate(config)
        db = RecordingDb(
            TdsDb(cfg, resolver.resolve(cfg.password_ref), timeout_s=cfg.timeout_s or 15)
        )
        c = create_connector(
            config, audit=audit or MemoryAudit(), resolver=resolver, gate=gate, db=db
        )
        made.append(c)
        return c, db

    yield make  # type: ignore[misc]
    for c in made:
        c.dispose()


def primary(v: Any, res: RunResult) -> list[Any]:
    return [p for p in res.proposals if p.entity == v.entity_of.get(p.object) and "@" not in p.key]


def score(shaped: Shaped, res: RunResult) -> tuple[int, int, list[str]]:
    v = shaped.variant
    ps = primary(v, res)
    ok = sum(p.target == v.truth[p.object].get(p.source_field) for p in ps)
    wrong = [
        f"{p.object}.{p.source_field}: {p.target} (truth {v.truth[p.object].get(p.source_field)})"
        for p in ps
        if p.target != v.truth[p.object].get(p.source_field)
    ]
    return ok, len(ps), wrong


TABLES = ["dbo.wide_extract", "dbo.typed_edge"]


def test_read_only_login_discovers_view_synonym_and_minor_units(
    mssql_server: MssqlServer, shaped: Shaped, ro: str, build: Build
) -> None:  # fmt: skip
    audit = MemoryAudit()
    objs = _objects(shaped)
    before = mssql_server.write_counters(
        DB,
        [
            *objs.values(),
            "ledger."
            + objs[next(n for n in objs if shaped.kinds.get(n) == "synonym")].split(".")[1]
            + "_t",
            *TABLES,
        ],
    )
    c, db = build("ella_ro", ro, audit=audit)
    assert c.status.state == "ok" and c.status.verified and not c.status.write_access
    res = run_pipeline(
        PipelineInput(
            c, "ms", ScopeSpec(datasets=shaped.scope, kinds=shaped.kinds, as_of=AS_OF), audit=audit
        )
    )
    v = shaped.variant
    ent = {e.object: e.entity for e in res.entities}
    assert all(ent[o] == v.entity_of[o] for o in shaped.scope), ent
    kinds = {o.name: o.kind for o in res.schema_snapshot.objects}
    assert kinds[next(n for n in objs if shaped.kinds.get(n) == "view")] == "view"
    ok, n, wrong = score(shaped, res)
    print(f"sql server primary mappings {ok}/{n}; wrong: {wrong}")
    assert ok / n >= 0.9, wrong
    # amounts in minor units were recognised from the data and the name
    txn = next(o for o in shaped.scope if v.entity_of[o] == "transactions")
    amt = next(p for p in primary(v, res) if p.object == txn and p.target == "transactions.amount")
    assert amt.transform is not None and amt.transform.kind == "scale"
    # nothing was written, by what the connector sent and by the server's own counters
    assert write_statements([s for _, s in db.statements]) == []
    after = mssql_server.write_counters(DB, list(before))
    assert after == before
    # `writes` here counts pages the server wrote for its own work (sort spills in tempdb); the
    # change counters and checksums above are what show that no data was touched
    print(f"sql server session cost while open: {mssql_server.session_cost(APP)}")


# ---------------------------------------------------------------------------------------------
def test_end_to_end_ask_matches_the_oracle(
    mssql_server: MssqlServer, shaped: Shaped, ro: str, build: Build,
    end_to_end: Callable[..., dict[str, Any]],
) -> None:  # fmt: skip
    c, db = build("ella_ro", ro)
    out = end_to_end(c, shaped.scope, shaped.kinds, shaped.variant.code_maps)
    assert out["activation"].get("ask_bound") is True, out["activation"]
    a = out["ask"]
    assert a.status_code == 200, a.text
    body = a.json()
    assert body["status"] == "done" and not body["assumption"], body
    got = [r["customer_id"] for r in out["rows"]]
    assert got == out["expected"] and len(got) >= 2
    assert out["merchant"] not in out["sql"] and out["token"] in out["sql"]
    assert write_statements([s for _, s in db.statements]) == []
    # the join ran inside the server as one statement, through the view and the synonym
    joined = [
        s for _, s in db.statements if "IN (SELECT" in s.upper() and "ledger" not in s.lower()
    ]
    assert joined, "the relation was compiled into a sub-select"


def _write_grants(shaped: Shaped) -> tuple[list[str], str]:
    objs = _objects(shaped)
    syn = next(o for n, o in objs.items() if shaped.kinds.get(n) == "synonym")
    view = next(o for n, o in objs.items() if shaped.kinds.get(n) == "view")
    base = f"ledger.{syn.split('.')[1]}_t"
    reads = [f"GRANT SELECT ON OBJECT::{o} TO [{{u}}]" for o in objs.values()]
    reads.append(f"GRANT SELECT ON OBJECT::{base} TO [{{u}}]")
    del view
    return reads, base


@pytest.mark.parametrize(
    "case", ["db_datawriter", "insert_on_a_table_behind_the_view", "custom_role_with_insert"]
)
def test_write_capable_logins_are_blocked_until_acknowledged_then_warned_and_still_read_only(
    mssql_server: MssqlServer, shaped: Shaped, build: Build, case: str
) -> None:  # fmt: skip
    user = f"ella_w_{case[:8]}"
    reads, _ = _write_grants(shaped)
    grants = [g.format(u=user) for g in reads]
    roles: list[str] = []
    if case == "db_datawriter":
        roles = ["db_datawriter"]
    elif case == "insert_on_a_table_behind_the_view":
        cust = next(n for n in shaped.scope if shaped.kinds.get(n) == "view")
        grants.append(f"GRANT INSERT ON OBJECT::crm.{cust}_base TO [{user}]")
    else:
        mssql_server.run(
            DB, ["CREATE ROLE it_loader", "GRANT INSERT ON SCHEMA::ledger TO it_loader"]
        )
        roles = ["it_loader"]
    pw = mssql_server.make_login(DB, user, grants, roles)
    audit = MemoryAudit()
    gate = PrivilegeGate(audit=audit)
    with pytest.raises(WriteCapabilityDetected) as e:
        build(user, pw, audit=audit, gate=gate)
    assert e.value.findings
    # the grant is on something the connector was never asked to read (the table behind the view,
    # or a whole schema through a role); the check has to find it anyway
    expect = {"db_datawriter": "role db_datawriter", "insert_on_a_table_behind_the_view": "_base",
              "custom_role_with_insert": "ledger"}[case]  # fmt: skip
    assert any(expect in f for f in e.value.findings), e.value.findings
    assert "connector.privilege_warning" in audit.kinds()
    gate.acknowledge(
        e.value.finding, actor="source-owner", roles={"admin"}, reason="integration test"
    )
    objs = list(_objects(shaped).values())
    before = mssql_server.write_counters(DB, objs)
    c, db = build(user, pw, audit=audit, gate=gate)
    assert c.status.state == "acknowledged" and c.status.write_access and c.status.banner
    res = run_pipeline(
        PipelineInput(
            c,
            "ms-w",
            ScopeSpec(datasets=shaped.scope, kinds=shaped.kinds, as_of=AS_OF),
            audit=audit,
        )
    )
    assert (
        res.privilege["write_access"] is True and res.privilege["acknowledged_by"] == "source-owner"
    )
    assert any("write capability" in o and "source-owner" in o for o in res.open_items), (
        res.open_items
    )
    assert res.proposals
    assert write_statements([s for _, s in db.statements]) == []
    assert mssql_server.write_counters(DB, objs) == before


# ---------------------------------------------------------------------------------------------
def test_column_permissions_and_an_unreadable_table_are_reported_not_fatal(
    mssql_server: MssqlServer, shaped: Shaped, build: Build
) -> None:  # fmt: skip
    v = shaped.variant
    objs = _objects(shaped)
    txn = next(n for n in shaped.scope if v.entity_of[n] == "transactions")
    acct = next(n for n in shaped.scope if v.entity_of[n] == "accounts")
    view = next(n for n in shaped.scope if v.entity_of[n] == "customers")
    hide = [
        f
        for f, a in v.truth[txn].items()
        if a in {"transactions.counterparty_name", "transactions.description"}
    ]
    keep = [f for f in v.truth[txn] if f not in hide]
    grants = [
        f"GRANT SELECT ({', '.join(f'[{k}]' for k in keep)}) ON OBJECT::{objs[txn]} TO [ella_cols]",
        f"GRANT SELECT ON OBJECT::{objs[view]} TO [ella_cols]",
    ]  # the account has nothing at all on the accounts synonym
    pw = mssql_server.make_login(DB, "ella_cols", grants)
    cfg = {n: d for n, d in mssql_dataset_config(shaped).items() if n != acct}
    audit = MemoryAudit()
    c, _ = build("ella_cols", pw, datasets=cfg, audit=audit)
    res = run_pipeline(
        PipelineInput(
            c,
            "ms-c",
            ScopeSpec(datasets=[txn, view, acct], kinds=shaped.kinds, as_of=AS_OF),
            audit=audit,
        )
    )
    snap = {o.name: o for o in res.schema_snapshot.objects}
    # the object that is not in the connector's scope is a named gap
    assert not snap[acct].visible and any(acct in g for g in res.gaps), res.gaps
    # columns the login cannot select are not described at all, so they are never mapped; what
    # remains is still read and mapped
    shown = {f.path for f in snap[txn].fields}
    assert not (set(hide) & shown) and set(keep) <= shown, (hide, shown)
    assert any("may not select" in g and all(h in g for h in hide) for g in res.gaps), res.gaps
    mapped = {
        p.target
        for p in res.proposals
        if p.object == txn and p.entity == "transactions" and p.target
    }
    assert "transactions.amount" in mapped
    assert not any(p.source_field in hide for p in res.proposals if p.object == txn)
    cov = res.coverage.model_dump_json()
    assert "degraded" in cov or "not_supported" in cov, "coverage reflects the missing columns"


def test_login_with_no_rights_on_a_scoped_table_gets_a_clear_refusal(
    mssql_server: MssqlServer, shaped: Shaped, build: Build
) -> None:  # fmt: skip
    objs = _objects(shaped)
    first = next(iter(objs))
    pw = mssql_server.make_login(
        DB, "ella_blind", [f"GRANT SELECT ON OBJECT::{objs[first]} TO [ella_blind]"]
    )
    with pytest.raises(Exception, match="no visible columns"):
        build("ella_blind", pw)


def test_types_a_connector_has_to_carry(
    mssql_server: MssqlServer, shaped: Shaped, ro: str, build: Build
) -> None:  # fmt: skip
    ds = {"typed_edge": {"schema": "dbo", "table": "typed_edge", "key": "edge_id"}}
    c, _ = build("ella_ro", ro, datasets=ds)
    rows = c.search(SearchRequest(dataset="typed_edge", order_by=["edge_id"])).rows
    e1, e2, e3 = rows
    # datetimeoffset keeps its offset, so the local calendar date of the record is not lost
    assert e1["seen_at"].startswith("2026-06-29T23:30:00") and e1["seen_at"].endswith("+02:00")
    assert e2["seen_at"].endswith("-05:00")
    # money and decimals arrive as numbers; a 38 digit decimal keeps its digits as text
    assert e1["price"] == pytest.approx(1234.5678)
    assert str(e1["fee"]).startswith("12345678901234567890.123456789")
    assert e3["seen_at"] is None and e1["flag"] in (True, 1)
    res = run_pipeline(PipelineInput(c, "ms-t", ScopeSpec(datasets=["typed_edge"], as_of=AS_OF)))
    prof = res.profiles["typed_edge"].columns
    assert prof["seen_at"].inferred in {"datetime", "date"}
    assert any("offset" in f for f in res.profiles["typed_edge"].flags), res.profiles[
        "typed_edge"
    ].flags


def test_wide_table_is_profiled_in_full_and_flagged(
    mssql_server: MssqlServer, shaped: Shaped, ro: str, build: Build
) -> None:  # fmt: skip
    ds = {"wide_extract": {"schema": "dbo", "table": "wide_extract", "key": "row_id"}}
    c, _ = build("ella_ro", ro, datasets=ds)
    res = run_pipeline(PipelineInput(c, "ms-w", ScopeSpec(datasets=["wide_extract"], as_of=AS_OF)))
    obj = res.schema_snapshot.objects[0]
    assert len(obj.fields) == 121 and any("wide: 121 columns" in f for f in obj.flags)
    assert len(res.profiles["wide_extract"].columns) == 121
    # nothing in a table of meaningless columns may be eligible for a bulk accept (a target that is
    # not critical, not flagged, validated and at the confidence floor)
    eligible = [
        (p.source_field, p.target)
        for p in res.proposals
        if p.object == "wide_extract" and p.target and not p.critical and not p.needs_you
        and p.confidence >= 0.9 and (p.validation is None or p.validation.ok)
    ]  # fmt: skip
    assert not eligible, eligible
    ent = next(e for e in res.entities if e.object == "wide_extract")
    assert ent.entity is None or ent.needs_you, ent


# ---------------------------------------------------------------------------------------------
ROWS = 1_500_000


def _big(table: str, with_index: bool) -> list[str]:
    ix = f"CREATE INDEX ix_{table}_booked ON dbo.{table} (booked)" if with_index else "SELECT 1"
    return [
        f"CREATE TABLE dbo.{table} (txn_id varchar(16) NOT NULL PRIMARY KEY, acct varchar(12) NULL, "
        "booked datetime2(0) NULL, amt_minor bigint NULL, party varchar(10) NULL, note varchar(80) NULL)",
        f"INSERT INTO dbo.{table} SELECT TOP ({ROWS}) 'B' + RIGHT('0000000' + CAST(n AS varchar(10)), 7), "
        "'A' + RIGHT('00000' + CAST(n % 20000 AS varchar(10)), 5), "
        "DATEADD(second, -(n * 7) % 15000000, '2026-06-30T23:00:00'), 100 + (n * 37) % 250000, "
        "'P' + RIGHT('0000' + CAST(n % 5000 AS varchar(10)), 4), 'synthetic movement ' + CAST(n AS varchar(10)) "
        "FROM (SELECT ROW_NUMBER() OVER (ORDER BY (SELECT NULL)) AS n FROM sys.all_columns a CROSS JOIN sys.all_columns b) t",
        ix,
    ]  # fmt: skip


def _cost_run(
    srv: MssqlServer, build: Build, ro: str, table: str, app: str, limits: SamplingLimits
) -> tuple[RunResult, dict[str, int], float, RecordingDb]:  # fmt: skip
    ds = {table: {"schema": "dbo", "table": table, "key": "txn_id"}}
    c, db = build("ella_ro", ro, datasets=ds, application_name=app)
    t0 = time.monotonic()
    res = run_pipeline(
        PipelineInput(c, table, ScopeSpec(datasets=[table], as_of=AS_OF), limits=limits)
    )
    wall = time.monotonic() - t0
    return res, srv.session_cost(app), wall, db


@pytest.fixture(scope="module")
def big(mssql_server: MssqlServer, ro: str) -> None:
    mssql_server.run(DB, [*_big("big_nx", False), *_big("big_ix", True)])
    mssql_server.run(
        DB,
        [
            # a view whose every read is a huge computation: the stand-in for a view over joins
            "CREATE VIEW dbo.slow_vw AS SELECT CHECKSUM(a.txn_id, b.txn_id) AS ref, a.booked AS booked_at, "
            "a.txn_id AS left_id FROM dbo.big_nx a CROSS JOIN dbo.big_nx b",
            "GRANT SELECT ON OBJECT::dbo.big_nx TO [ella_ro]",
            "GRANT SELECT ON OBJECT::dbo.big_ix TO [ella_ro]",
            "GRANT SELECT ON OBJECT::dbo.slow_vw TO [ella_ro]",
        ],
    )


def test_huge_table_sampling_cost_and_limits(
    mssql_server: MssqlServer, shaped: Shaped, ro: str, big: None, build: Build,
    capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    limits = SamplingLimits(
        rows_per_object=300, max_queries=30, max_rows_total=3_000, throttle_s=0.1
    )
    out: dict[str, Any] = {}
    res_nx: RunResult | None = None
    for table in ("big_nx", "big_ix"):
        res, cost, wall, db = _cost_run(mssql_server, build, ro, table, f"it-{table}", limits)
        data = [
            (t, s)
            for t, s in db.statements
            if "FROM [dbo].[" in s and "INFORMATION_SCHEMA" not in s
        ]
        out[table] = {
            "statements": len(data), "rows_read": sum(q.rows for q in res.query_log),
            "wall_s": round(wall, 2), **{k: cost[k] for k in ("cpu_ms", "logical_reads", "elapsed_ms")},
        }  # fmt: skip
        # every statement is capped: TOP n+1, no scan without a limit
        assert all(" TOP " in s.upper() for _, s in data), [s for _, s in data][:3]
        with capsys.disabled():
            for (_, s), d in zip(db.statements, db.durations, strict=False):
                if "FROM [dbo].[" in s and "INFORMATION_SCHEMA" not in s:
                    print(f"   {table} {d * 1000:6.0f} ms  {s[:150]}")
        if table == "big_nx":
            res_nx = res
        assert (
            len(res.query_log) <= limits.max_queries
            and out[table]["rows_read"] <= limits.max_rows_total
        )
        assert (
            res.schema_snapshot.objects[0].row_estimate == ROWS
        )  # from sys.partitions, no COUNT(*)
        assert not any("COUNT(" in s.upper() for _, s in data)
        gaps = [b - a for (a, _), (b, _) in itertools.pairwise(data)]
        assert gaps and min(gaps) >= limits.throttle_s * 0.9, min(gaps)
    with capsys.disabled():
        print(f"\nLOAD sql server {ROWS} rows: {out}")
    # With the scan guard the unindexed table is sampled by its key, so no statement sorts the
    # whole table. Without it the same run read about 47,000 pages and took about 960 ms for the
    # "newest first" statement alone (measured on this data before the guard existed).
    assert out["big_nx"]["logical_reads"] < 30_000, out
    # the sample by key is a different sample from "newest by time"; the report says so
    assert res_nx is not None and any(
        "no index" in x["slice"] for x in res_nx.profiles["big_nx"].strata
    )


def test_a_view_that_never_finishes_times_out_and_the_server_stops_the_work(
    mssql_server: MssqlServer, ro: str, big: None, build: Build
) -> None:  # fmt: skip
    ds = {"slow_vw": {"schema": "dbo", "table": "slow_vw", "key": "ref"}}
    audit = MemoryAudit()
    c, db = build("ella_ro", ro, datasets=ds, audit=audit, timeout_s=2, application_name="it-slow")
    t0 = time.monotonic()
    res = run_pipeline(
        PipelineInput(
            c,
            "slow",
            ScopeSpec(datasets=["slow_vw"], kinds={"slow_vw": "view"}, as_of=AS_OF),
            audit=audit,
        )
    )
    took = time.monotonic() - t0
    data = [s for _, s in db.statements if "slow_vw" in s and "INFORMATION_SCHEMA" not in s]
    # each attempt was cut at the connector's timeout; three failures in a row open the circuit, but
    # a fast success in between (a lookup the view can answer early) resets that count
    assert 1 <= len(data) <= 8, len(data)
    assert took < 30, took
    assert any("slow_vw" in g or "slow_vw" in o for g in res.gaps for o in [g]), (
        res.gaps,
        res.open_items,
    )
    assert "sql.timeout" in audit.kinds()
    # and the server is not left computing for a client that has gone: no request of ours is running
    time.sleep(1.0)
    running = mssql_server.query(
        "master",
        "SELECT COUNT(*) FROM sys.dm_exec_requests r JOIN sys.dm_exec_sessions s ON s.session_id = r.session_id "
        "WHERE s.program_name = %s AND r.session_id <> @@SPID",
        ["it-slow"],
    )[0][0]
    assert running == 0
