from __future__ import annotations

import logging
import sys
import traceback
import types
from typing import Any

import pytest
from ella_connector_sdk import (
    SQL_EVASION,
    AggregateRequest,
    ConnectorError,
    EnvFileSecretResolver,
    Filter,
    GetRequest,
    InvalidRequest,
    Metric,
    PrivilegeGate,
    ReadOnlyViolation,
    SearchRequest,
    SourceTimeout,
    SqlRejected,
    UnknownDataset,
    WriteCapabilityDetected,
    check_connector,
    check_privilege_contract,
)
from ella_connector_sql_server import (
    FakeDb,
    ReadOnlySqlServerSession,
    SqlServerConfig,
    SqlServerConnector,
    create_connector,
    driver_gate,
    introspect_schema,
    validate_tsql_select,
)
from ella_connector_sql_server.drivers import OdbcDb, odbc_connection_string, to_pyformat
from ella_domain import MemoryAudit
from pydantic import ValidationError

PASSWORD = "Zx9-not-a-real-password-Qq7"
CFG: dict[str, Any] = {
    "host": "db.invalid",
    "database": "ella_test",
    "username": "ella_ro",
    "password_ref": "env://ELLA_TEST_MSSQL_PASSWORD",
    "allow_plaintext": True,
    "datasets": {
        "customers": {"schema": "dbo", "table": "customers", "key": "customer_id"},
        "transactions": {"schema": "dbo", "table": "transactions", "key": "txn_id"},
    },
}
TABLES = {
    "dbo.customers": [("customer_id", "varchar", False), ("name", "nvarchar", True)],
    "dbo.transactions": [
        ("txn_id", "varchar", False),
        ("account_id", "varchar", False),
        ("amount", "decimal", False),
        ("direction", "varchar", False),
    ],
}
ENV = {"ELLA_TEST_MSSQL_PASSWORD": PASSWORD}


def build(
    privileges: tuple[str, ...] = (),
    gate: PrivilegeGate | None = None,
    *,
    audit: MemoryAudit | None = None,
    **fake: Any,
) -> tuple[SqlServerConnector, FakeDb, MemoryAudit]:
    audit = audit or MemoryAudit()
    db = FakeDb(privileges=privileges, tables=TABLES, **fake)
    conn = create_connector(CFG, audit=audit, resolver=EnvFileSecretResolver(ENV), gate=gate, db=db)
    return conn, db, audit


# ---- contract -------------------------------------------------------------------------


def test_contract_and_manifest() -> None:
    conn, _, _ = build()
    assert check_connector(conn) == []
    m = conn.manifest
    assert m.id == "sql-server" and m.protocol == "tds" and m.side_effects == []
    assert sorted(m.capabilities.verbs) == ["aggregate", "describe", "get", "search"]
    assert conn.status.state == "ok"


def test_privilege_contract() -> None:
    def make(privs: tuple[str, ...], gate: PrivilegeGate) -> SqlServerConnector:
        return build(privs, gate)[0]

    check_privilege_contract(
        make,
        write_privileges=("INSERT on dbo.customers",),
        extra_privilege="DELETE on dbo.customers",
    )


# ---- privilege check matrix -----------------------------------------------------------


@pytest.mark.parametrize(
    "priv",
    [
        "role sysadmin",
        "role db_owner",
        "role db_datawriter",
        "role db_ddladmin",
        "INSERT on dbo.customers",
        "UPDATE on dbo.transactions",
        "DELETE on dbo.transactions",
        "ALTER on dbo.customers",
        "CONTROL on dbo.customers",
        "CONTROL on server",
        "ALTER ANY LOGIN on server",
        "CREATE TABLE on database",
        "INSERT on database",
    ],
)
def test_each_write_privilege_is_found_and_audited(priv: str) -> None:
    audit = MemoryAudit()
    with pytest.raises(WriteCapabilityDetected) as e:
        build((priv,), audit=audit)
    assert priv in e.value.findings
    assert "connector.privilege_warning" in audit.kinds()
    assert "connector.refused" not in audit.kinds()


def test_read_only_account_has_no_finding_and_runs_only_catalogue_queries() -> None:
    conn, db, audit = build()
    assert conn.status.write_access is False
    assert db.data_statements == []
    assert audit.events == []


def test_unreadable_catalogue_fails_closed() -> None:
    audit = MemoryAudit()
    with pytest.raises(ConnectorError, match="privilege check could not run"):
        build(audit=audit, fail_with=RuntimeError("boom"))


def test_recheck_blocks_every_verb_when_a_new_privilege_appears() -> None:
    audit = MemoryAudit()
    gate = PrivilegeGate(audit=audit)
    db = FakeDb(tables=TABLES)
    conn = create_connector(CFG, audit=audit, resolver=EnvFileSecretResolver(ENV), gate=gate, db=db)
    db._priv.add("INSERT on dbo.customers")  # the DBA grants it later
    with pytest.raises(WriteCapabilityDetected):
        conn.recheck()
    assert conn.status.state == "blocked"
    for call in (
        lambda: conn.describe("customers"),
        lambda: conn.search(SearchRequest(dataset="customers")),
        lambda: conn.get(GetRequest(dataset="customers", key="x")),
        lambda: conn.aggregate(
            AggregateRequest(dataset="customers", metrics=[Metric(fn="count", alias="n")])
        ),
    ):
        with pytest.raises(WriteCapabilityDetected):
            call()
    n = len(db.data_statements)
    assert n == 0


# ---- typed requests -------------------------------------------------------------------


def test_describe_and_introspection() -> None:
    conn, _, _ = build()
    d = conn.describe("transactions")
    assert d.key == "txn_id" and {c.name for c in d.columns} >= {"account_id", "amount"}
    prof = introspect_schema(conn)
    assert prof.database == "ella_test" and prof.product_version == "16.0.0"
    t = next(t for t in prof.tables if t.dataset == "customers")
    assert t.primary_key == ["customer_id"] and t.columns[0].nullable is False
    assert t.columns[1].nullable is True and t.row_estimate == 2
    with pytest.raises(UnknownDataset):
        conn.describe("sys.objects")


def test_search_compiles_bound_bracketed_top_and_flags_truncation() -> None:
    rows = [("T1", "A1", 5, "credit")] * 4
    conn, db, _ = build(
        responder=lambda sql, p: (["txn_id", "account_id", "amount", "direction"], rows)
    )
    r = conn.search(
        SearchRequest(
            dataset="transactions",
            filters=[
                Filter(field="account_id", value="A1"),
                Filter(field="amount", op="gte", value=3),
                Filter(field="direction", op="in", value=["credit", "debit"]),
            ],
            order_by=["-amount"],
            limit=3,
        )
    )
    assert len(r.rows) == 3 and r.truncated and r.rows[0]["txn_id"] == "T1"
    sql, params = db.data_statements[-1]
    assert sql.startswith("SELECT TOP 4 ") and "[dbo].[transactions]" in sql
    assert "ORDER BY amount DESC" in sql or "ORDER BY [amount] DESC" in sql
    assert params == ("A1", 3, "credit", "debit")


def test_injection_through_values_and_names_is_inert() -> None:
    conn, db, _ = build()
    nasty = "x'; DROP TABLE dbo.customers; --"
    conn.search(
        SearchRequest(dataset="customers", filters=[Filter(field="customer_id", value=nasty)])
    )
    sql, params = db.data_statements[-1]
    assert nasty not in sql and params == (nasty,)
    with pytest.raises(InvalidRequest):
        conn.search(
            SearchRequest(dataset="customers", filters=[Filter(field="a] OR 1=1 --", value=1)])
        )
    with pytest.raises(UnknownDataset):
        conn.search(SearchRequest(dataset="customers; DROP TABLE x"))


def test_get_and_aggregate() -> None:
    conn, db, _ = build(responder=lambda s, p: (["n"], [(3,)]))
    assert conn.get(GetRequest(dataset="customers", key="C1")).rows == [{"n": 3}]
    conn.aggregate(
        AggregateRequest(
            dataset="transactions",
            group_by=["direction"],
            metrics=[Metric(fn="count", alias="n"), Metric(fn="avg", field="amount", alias="a")],
        )
    )
    sql = db.data_statements[-1][0]
    assert "GROUP BY" in sql and "CAST" in sql.upper()
    for alias in ("x y", "1x", "a;b"):
        with pytest.raises(InvalidRequest):
            conn.aggregate(
                AggregateRequest(dataset="transactions", metrics=[Metric(fn="count", alias=alias)])
            )
    with pytest.raises(InvalidRequest):
        conn.aggregate(
            AggregateRequest(dataset="transactions", metrics=[Metric(fn="sum", alias="s")])
        )


def test_values_are_made_json_friendly() -> None:
    import datetime as dt
    import decimal
    import uuid

    row = (decimal.Decimal("1.5"), dt.datetime(2026, 1, 2, 3, 4), b"\x01\xff", uuid.UUID(int=1))
    conn, _, _ = build(responder=lambda s, p: (["a", "b", "c", "d"], [row]))
    r = conn.get(GetRequest(dataset="customers", key="C1")).rows[0]
    assert r["a"] == 1.5 and r["b"] == "2026-01-02T03:04:00" and r["c"] == "01ff"
    assert r["d"] == "00000000-0000-0000-0000-000000000001"


# ---- write attempts: every layer, each logged -----------------------------------------

TSQL_EVASION = (
    "EXEC sp_executesql N'DELETE FROM dbo.customers'",
    "EXEC xp_cmdshell 'whoami'",
    "exec('drop table dbo.customers')",
    "EXECUTE AS USER = 'dbo'",
    "SELECT * FROM OPENROWSET('SQLNCLI','x','DELETE FROM t')",
    "SELECT * FROM OPENQUERY(srv,'DELETE FROM t')",
    "SELECT * FROM OPENDATASOURCE('SQLNCLI','x').db.dbo.t",
    "BULK INSERT dbo.customers FROM 'f'",
    "WAITFOR DELAY '00:01:00'",
    "SELECT 1 WAITFOR DELAY '00:01:00'",
    "SELECT * INTO #t FROM dbo.customers",
    "CREATE TABLE #t (a int)",
    "SELECT * FROM srv.db.dbo.customers",
    "SELECT * FROM dbo.customers\nDELETE FROM dbo.customers",
    "SELECT 1\nGO\nDELETE FROM dbo.customers",
    "sElEcT 1; dRoP tAbLe dbo.customers",
    "SELECT 1 /* x */; /* y */ UPDATE dbo.customers SET name = 'x'",
    "SELECT 1 -- x\n; DELETE FROM dbo.customers",
    "DELETE\u00a0FROM dbo.customers",
    "SELECT 1; EXEC sp_addsrvrolemember 'x', 'sysadmin'",
    "DECLARE @s nvarchar(max) = 'DELETE FROM dbo.customers'; EXEC(@s)",
    "SELECT NEXT VALUE FOR dbo.seq",
    "SHUTDOWN",
    "DBCC CHECKDB",
)


@pytest.mark.parametrize("sql", [*SQL_EVASION, *TSQL_EVASION])
def test_acknowledged_write_capable_account_still_cannot_write(sql: str) -> None:
    """Layer 1 and 2 both active. The account can write; the statement never reaches the driver."""
    audit = MemoryAudit()
    gate = PrivilegeGate(audit=audit)
    probe = FakeDb(privileges=("INSERT on dbo.customers",), tables=TABLES)
    finding = None
    with pytest.raises(WriteCapabilityDetected) as e:
        create_connector(CFG, audit=audit, resolver=EnvFileSecretResolver(ENV), gate=gate, db=probe)
    finding = e.value.finding
    gate.acknowledge(finding, actor="root", roles={"admin"}, reason="test")
    db = FakeDb(privileges=("INSERT on dbo.customers",), tables=TABLES)
    conn = create_connector(CFG, audit=audit, resolver=EnvFileSecretResolver(ENV), gate=gate, db=db)
    assert conn.status.state == "acknowledged"
    before = len(db.executed)
    session = conn._session
    with pytest.raises(SqlRejected):
        session.query(sql)
    assert len(db.executed) == before and db.data_statements == []
    assert "sql.denied" in audit.kinds()


@pytest.mark.parametrize("sql", [*SQL_EVASION, *TSQL_EVASION])
def test_driver_gate_holds_with_the_validator_replaced(sql: str) -> None:
    """Layer 2 alone. Whatever the validator lets through, the gate has its own opinion."""
    audit = MemoryAudit()
    db = FakeDb(tables=TABLES)
    session = ReadOnlySqlServerSession(
        db,
        connector_id="t",
        allowed_tables=frozenset({"dbo.customers"}),
        max_rows=10,
        audit=audit,
        validator=lambda s, **_: s,
    )
    with pytest.raises(SqlRejected):
        session.query(sql)
    assert db.executed == []
    ev = [p for k, p in audit.events if k == "sql.denied"]
    assert ev and ev[0]["layer"] == "driver-gate"


@pytest.mark.parametrize("sql", [*SQL_EVASION, *TSQL_EVASION])
def test_validator_holds_alone(sql: str) -> None:
    """Layer 1 alone, without the gate."""
    with pytest.raises(SqlRejected):
        validate_tsql_select(sql, allowed_tables={"dbo.customers"}, max_rows=10)


def test_gate_accepts_what_the_compiler_produces() -> None:
    driver_gate("SELECT TOP 5 [a], [b] FROM [dbo].[t] WHERE [x] IN (?, ?) ORDER BY [a] DESC")
    driver_gate("SELECT TOP 5 [update], [set] FROM [dbo].[t]")  # quoted names are not keywords


def test_catalogue_cannot_be_given_sql() -> None:
    conn, db, _ = build()
    n = len(db.executed)
    with pytest.raises(ReadOnlyViolation):
        conn._session.catalogue("DELETE FROM dbo.customers")
    assert len(db.executed) == n


def test_write_through_the_typed_api_is_impossible_by_interface() -> None:
    conn, _, _ = build()
    public = sorted(n for n in dir(conn) if not n.startswith("_"))
    assert public == [
        "aggregate", "describe", "dispose", "get", "manifest", "recheck", "search", "status",
    ]  # fmt: skip


# ---- timeouts and driver errors -------------------------------------------------------


def test_timeouts_are_audited() -> None:
    audit = MemoryAudit()
    conn, db, _ = build(audit=audit)
    db._fail = SourceTimeout("slow")
    with pytest.raises(SourceTimeout):
        conn.search(SearchRequest(dataset="customers"))
    assert "sql.timeout" in audit.kinds()


# ---- secrets --------------------------------------------------------------------------


def test_literal_password_in_config_is_refused_without_being_echoed() -> None:
    with pytest.raises(ValidationError) as e:
        SqlServerConfig.model_validate({**CFG, "password_ref": PASSWORD})
    assert PASSWORD not in str(e.value) and PASSWORD not in repr(e.value)


def test_secret_never_appears_in_errors_logs_or_audit(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    audit = MemoryAudit()
    conn, db, _ = build(audit=audit)
    db._fail = RuntimeError(f"Login failed for ella_ro with password {PASSWORD}")
    with pytest.raises(ConnectorError) as e:
        conn.search(SearchRequest(dataset="customers"))
    shown = "".join(traceback.format_exception(e.value))  # respects `from None`
    assert PASSWORD not in shown and PASSWORD not in repr(e.value.args)
    with pytest.raises(SqlRejected):
        conn._session.query(f"SELECT '{PASSWORD}' FROM dbo.other")
    assert PASSWORD not in caplog.text
    assert "sql.denied" in audit.kinds() and PASSWORD not in repr(audit.events)
    assert PASSWORD not in repr(conn.manifest) + repr(conn.status)


def test_missing_environment_variable_is_a_clean_error() -> None:
    with pytest.raises(ConnectorError, match="ELLA_TEST_MSSQL_PASSWORD"):
        create_connector(
            CFG, audit=MemoryAudit(), resolver=EnvFileSecretResolver({}), db=FakeDb(tables=TABLES)
        )


def test_tls_or_an_explicit_plaintext_opt_in_is_required() -> None:
    bad = {k: v for k, v in CFG.items() if k != "allow_plaintext"}
    with pytest.raises(ValidationError):
        SqlServerConfig.model_validate(bad)
    assert SqlServerConfig.model_validate({**bad, "tls_cafile": "/etc/ssl/ca.pem"})


# ---- driver helpers -------------------------------------------------------------------


def test_placeholder_conversion() -> None:
    assert to_pyformat("SELECT 1 WHERE a = ? AND b LIKE '5%'") == (
        "SELECT 1 WHERE a = %s AND b LIKE '5%%'"
    )


def test_odbc_connection_string_has_read_intent_and_quotes_the_password() -> None:
    cfg = SqlServerConfig.model_validate(CFG)
    s = odbc_connection_string(cfg, "p;w}d")
    assert "ApplicationIntent=ReadOnly" in s and "PWD={p;w}}d}" in s
    with pytest.raises(ConnectorError):
        odbc_connection_string(cfg.model_copy(update={"username": "a;b"}), "x")


def test_odbc_adapter_with_a_stub_module() -> None:
    from ella_connector_sdk import Secret

    calls: list[str] = []

    class Cur:
        description = (("a",),)

        def execute(self, sql: str, *params: Any) -> None:
            calls.append(sql)

        def fetchmany(self, n: int) -> list[tuple[int]]:
            return [(1,)]

        def close(self) -> None:
            pass

    class Conn:
        timeout = 0

        def cursor(self) -> Cur:
            return Cur()

        def rollback(self) -> None:
            calls.append("rollback")

        def close(self) -> None:
            pass

    stub = types.SimpleNamespace(connect=lambda *a, **k: Conn(), Error=Exception)
    db = OdbcDb(
        SqlServerConfig.model_validate({**CFG, "read_uncommitted": True}),
        Secret(PASSWORD),
        timeout_s=5,
        importer=lambda: stub,
    )
    assert db.execute("SELECT 1", [], fetch=5) == (["a"], [(1,)])
    assert "SET TRANSACTION ISOLATION LEVEL READ UNCOMMITTED" in calls
    assert calls[-1] == "rollback"


def test_missing_pyodbc_is_a_clean_error() -> None:
    from ella_connector_sdk import Secret

    sys.modules.pop("pyodbc", None)
    with pytest.raises(ConnectorError, match="pyodbc is not installed"):
        OdbcDb(SqlServerConfig.model_validate(CFG), Secret("x"), timeout_s=5)
