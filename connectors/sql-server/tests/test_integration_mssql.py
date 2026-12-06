"""Needs docker and a real SQL Server. Not run by default: `pytest -m integration`.

Starts mcr.microsoft.com/mssql/server:2022-latest on localhost:11433 with a password made
up at run time, creates synthetic tables, a read-only login and a db_owner login, and checks
the connector's privilege check and request layer against the real server.
"""

from __future__ import annotations

import secrets
import shutil
import subprocess
import time
from collections.abc import Iterator
from typing import Any

import pytest
from ella_connector_sdk import (
    EnvFileSecretResolver,
    GetRequest,
    PrivilegeGate,
    SearchRequest,
    SqlRejected,
    WriteCapabilityDetected,
)
from ella_connector_sql_server import create_connector, introspect_schema
from ella_domain import MemoryAudit

pytestmark = pytest.mark.integration

NAME = "ella-it-mssql"
PORT = 11433
IMAGE = "mcr.microsoft.com/mssql/server:2022-latest"


def _docker(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        [shutil.which("docker") or "docker", *args],
        capture_output=True,
        text=True,
        check=check,
        timeout=600,
    )


def _connect(password: str, user: str = "sa", database: str = "master") -> Any:
    import pytds

    return pytds.connect(
        dsn="127.0.0.1", port=PORT, user=user, password=password, database=database,
        autocommit=True, login_timeout=5,
    )  # fmt: skip


@pytest.fixture(scope="module")
def server() -> Iterator[dict[str, str]]:
    if not shutil.which("docker"):
        pytest.skip("docker is not installed")
    pw = "Aa1!" + secrets.token_urlsafe(18).replace("-", "x").replace("_", "y")
    _docker("rm", "-f", NAME, check=False)
    _docker(
        "run", "-d", "--name", NAME, "-p", f"127.0.0.1:{PORT}:1433",
        "-e", "ACCEPT_EULA=Y", "-e", f"MSSQL_SA_PASSWORD={pw}", "-e", "MSSQL_MEMORY_LIMIT_MB=1536",
        IMAGE,
    )  # fmt: skip
    try:
        deadline = time.monotonic() + 240
        last: Exception | None = None
        while time.monotonic() < deadline:
            try:
                _connect(pw).close()
                break
            except Exception as e:
                last = e
                time.sleep(3)
        else:
            logs = _docker("logs", "--tail", "20", NAME, check=False)
            pytest.fail(f"server did not come up: {type(last).__name__}\n{logs.stdout[-800:]}")
        ro_pw = "Bb2!" + secrets.token_urlsafe(18).replace("-", "x").replace("_", "y")
        ow_pw = "Cc3!" + secrets.token_urlsafe(18).replace("-", "x").replace("_", "y")
        c = _connect(pw)
        cur = c.cursor()
        for stmt in (
            "CREATE DATABASE ella_it",
            f"CREATE LOGIN ella_ro WITH PASSWORD = '{ro_pw}', CHECK_POLICY = OFF",
            f"CREATE LOGIN ella_owner WITH PASSWORD = '{ow_pw}', CHECK_POLICY = OFF",
        ):
            cur.execute(stmt)
        c.close()
        c = _connect(pw, database="ella_it")
        cur = c.cursor()
        for stmt in (
            "CREATE TABLE dbo.customers (customer_id varchar(20) NOT NULL PRIMARY KEY, name nvarchar(80) NULL)",
            "CREATE TABLE dbo.transactions (txn_id varchar(20) NOT NULL PRIMARY KEY, "
            "customer_id varchar(20) NOT NULL REFERENCES dbo.customers(customer_id), "
            "amount decimal(12,2) NOT NULL, direction varchar(6) NOT NULL)",
            "INSERT INTO dbo.customers VALUES ('C1', 'Synthetic One'), ('C2', 'Synthetic Two')",
            "INSERT INTO dbo.transactions VALUES ('T1','C1',10.50,'credit'), "
            "('T2','C1',99.00,'debit'), ('T3','C2',5.25,'credit')",
            "CREATE USER ella_ro FOR LOGIN ella_ro",
            "ALTER ROLE db_datareader ADD MEMBER ella_ro",
            "CREATE USER ella_owner FOR LOGIN ella_owner",
            "ALTER ROLE db_owner ADD MEMBER ella_owner",
        ):
            cur.execute(stmt)
        c.close()
        yield {"sa": pw, "ro": ro_pw, "owner": ow_pw}
    finally:
        _docker("rm", "-f", NAME, check=False)


def _cfg(user: str) -> dict[str, Any]:
    return {
        "host": "127.0.0.1",
        "port": PORT,
        "database": "ella_it",
        "username": user,
        "password_ref": "env://IT_PASSWORD",
        "allow_plaintext": True,
        "timeout_s": 10,
        "datasets": {
            "customers": {"schema": "dbo", "table": "customers", "key": "customer_id"},
            "transactions": {"schema": "dbo", "table": "transactions", "key": "txn_id"},
        },
    }


def _build(server: dict[str, str], who: str, user: str, gate: PrivilegeGate | None = None) -> Any:
    audit = MemoryAudit()
    conn = create_connector(
        _cfg(user),
        audit=audit,
        resolver=EnvFileSecretResolver({"IT_PASSWORD": server[who]}),
        gate=gate,
    )
    return conn, audit


def test_read_only_login_is_accepted_and_reads_work(server: dict[str, str]) -> None:
    conn, audit = _build(server, "ro", "ella_ro")
    try:
        assert conn.status.state == "ok", conn.status
        rows = conn.search(SearchRequest(dataset="transactions", order_by=["txn_id"])).rows
        assert [r["txn_id"] for r in rows] == ["T1", "T2", "T3"]
        assert rows[0]["amount"] == 10.5
        assert (
            conn.get(GetRequest(dataset="customers", key="C2")).rows[0]["name"] == "Synthetic Two"
        )
        prof = introspect_schema(conn)
        t = next(t for t in prof.tables if t.dataset == "transactions")
        assert t.primary_key == ["txn_id"] and t.foreign_keys[0].ref_table == "customers"
        assert t.row_estimate == 3
        with pytest.raises(SqlRejected):
            conn._session.query("DELETE FROM dbo.customers")
        assert "sql.denied" in audit.kinds()
    finally:
        conn.dispose()
    # the account cannot write even if the connector were bypassed
    c = _connect(server["ro"], "ella_ro", "ella_it")
    with pytest.raises(Exception, match=r"(?i)permission"):
        c.cursor().execute("DELETE FROM dbo.customers")
    c.close()


@pytest.mark.parametrize(("who", "user"), [("owner", "ella_owner"), ("sa", "sa")])
def test_write_capable_logins_are_refused_until_acknowledged(
    server: dict[str, str], who: str, user: str
) -> None:
    audit = MemoryAudit()
    gate = PrivilegeGate(audit=audit)
    with pytest.raises(WriteCapabilityDetected) as e:
        create_connector(
            _cfg(user) | {"database": "ella_it"},
            audit=audit,
            resolver=EnvFileSecretResolver({"IT_PASSWORD": server[who]}),
            gate=gate,
        )
    assert any("role" in f or "on " in f for f in e.value.findings)
    assert "connector.privilege_warning" in audit.kinds()
    gate.acknowledge(e.value.finding, actor="it", roles={"admin"}, reason="integration test")
    conn = create_connector(
        _cfg(user),
        audit=audit,
        resolver=EnvFileSecretResolver({"IT_PASSWORD": server[who]}),
        gate=gate,
    )
    try:
        assert conn.status.state == "acknowledged"
        with pytest.raises(SqlRejected):
            conn._session.query("DELETE FROM dbo.customers")
        assert len(conn.search(SearchRequest(dataset="customers")).rows) == 2
    finally:
        conn.dispose()
