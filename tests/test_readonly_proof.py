"""E0.4: write attempts are blocked at three independent layers, and each block is logged.

  (a) driver: read-only open, query_only, authorizer, and a refusal to start on write capability
  (b) validator: one SELECT statement or nothing
  (c) protocol: no write verb exists in the interface

Each layer is exercised with the other two switched off, to show it holds on its own.
"""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest
from ella_connector_file_drop import FileDropConnector
from ella_connector_sdk import (
    GetRequest,
    ReadOnlySqlSession,
    ReadOnlyViolation,
    SearchRequest,
    SqlRejected,
    WriteCapabilityDetected,
    check_instance,
    connect_checked,
    open_readonly_sqlite,
    validate_select,
)
from ella_connector_sql_warehouse import SqlWarehouseConnector
from ella_domain import MemoryAudit
from ella_synth import World

from conftest import file_sha256

TABLES = frozenset({"customers", "accounts", "transactions"})

WRITES = [
    "INSERT INTO customers (customer_id, name) VALUES ('X', 'x')",
    "UPDATE transactions SET amount = 0",
    "DELETE FROM transactions",
    "DROP TABLE customers",
    "CREATE TABLE evil (a)",
    "ALTER TABLE customers ADD COLUMN evil TEXT",
    "ATTACH DATABASE ':memory:' AS evil",
    "PRAGMA query_only = OFF",
    "REPLACE INTO customers (customer_id) VALUES ('X')",
]


def passthrough(sql: str, **_: object) -> str:
    return sql


# ============================ layer (a): the driver ========================================


def test_a_readonly_open_refuses_writes_even_if_query_only_is_switched_off(world: World) -> None:
    before = file_sha256(world.warehouse)
    conn = open_readonly_sqlite(world.warehouse)
    conn.execute("PRAGMA query_only = OFF")
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        conn.execute("DELETE FROM transactions")
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        conn.execute("CREATE TABLE evil (a)")
    assert file_sha256(world.warehouse) == before


def test_a_readonly_open_does_not_create_a_missing_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        open_readonly_sqlite(tmp_path / "nope.sqlite")
    assert not (tmp_path / "nope.sqlite").exists()


@pytest.mark.parametrize("sql", WRITES)
def test_a_driver_blocks_and_logs_with_the_validator_removed(world: World, sql: str) -> None:
    audit = MemoryAudit()
    before = file_sha256(world.warehouse)
    session = ReadOnlySqlSession(
        connect_checked(world.warehouse, audit=audit, connector_id="t"),
        connector_id="t",
        allowed_tables=TABLES,
        max_rows=10,
        timeout_s=2,
        audit=audit,
        validator=passthrough,
    )
    with pytest.raises(ReadOnlyViolation):
        session.query(sql)
    assert audit.kinds() == ["driver.write_blocked"]
    assert file_sha256(world.warehouse) == before


def test_a_authorizer_blocks_dangerous_functions_with_the_validator_removed(world: World) -> None:
    audit = MemoryAudit()
    session = ReadOnlySqlSession(
        connect_checked(world.warehouse, audit=audit, connector_id="t"),
        connector_id="t",
        allowed_tables=TABLES,
        max_rows=10,
        timeout_s=2,
        audit=audit,
        validator=passthrough,
    )
    with pytest.raises(ReadOnlyViolation):
        session.query("SELECT load_extension('x')")
    assert audit.kinds() == ["driver.write_blocked"]


def test_a_write_capable_file_is_not_admitted_until_acknowledged(
    world: World, tmp_path: Path
) -> None:
    writable = tmp_path / "copy.sqlite"
    shutil.copy(world.warehouse, writable)
    writable.chmod(0o644)
    audit = MemoryAudit()
    with pytest.raises(WriteCapabilityDetected) as e:
        SqlWarehouseConnector(writable, audit=audit)
    assert "write permission" in str(e.value)
    assert audit.kinds() == ["connector.privilege_warning"]


def test_a_read_only_file_is_accepted(world: World) -> None:
    c = SqlWarehouseConnector(world.warehouse, audit=MemoryAudit())
    assert c.describe("customers").key == "customer_id"
    c.dispose()


# ============================ layer (b): the validator =====================================


@pytest.mark.parametrize(
    "sql",
    [
        *WRITES,
        "SELECT 1; DROP TABLE customers",
        "SELECT * FROM sqlite_master",
        "SELECT load_extension('x')",
        "WITH x AS (SELECT 1) DELETE FROM customers",
    ],
)
def test_b_validator_blocks_and_logs_with_a_writable_database_behind_it(
    tmp_path: Path, sql: str
) -> None:
    """The connection here can write. Only the validator stands in the way."""
    path = tmp_path / "rw.sqlite"
    db = sqlite3.connect(path, isolation_level=None)
    db.execute("CREATE TABLE customers (customer_id TEXT, name TEXT)")
    db.execute("INSERT INTO customers VALUES ('C1', 'n')")
    audit = MemoryAudit()
    session = ReadOnlySqlSession(
        db,
        connector_id="t",
        allowed_tables=frozenset({"customers"}),
        max_rows=10,
        timeout_s=2,
        audit=audit,
        validator=validate_select,
    )
    with pytest.raises(SqlRejected):
        session.query(sql)
    assert audit.kinds() == ["sql.denied"]
    assert db.execute("SELECT customer_id, name FROM customers").fetchall() == [("C1", "n")]
    assert db.execute("SELECT COUNT(*) FROM sqlite_master").fetchone() == (1,)


def test_b_injection_through_a_filter_value_is_inert(world: World) -> None:
    audit = MemoryAudit()
    c = SqlWarehouseConnector(world.warehouse, audit=audit)
    nasty = "x'; DROP TABLE customers; --"
    from ella_connector_sdk import Filter

    res = c.search(
        SearchRequest(dataset="customers", filters=[Filter(field="customer_id", value=nasty)])
    )
    assert res.rows == []
    assert len(c.search(SearchRequest(dataset="customers", limit=5)).rows) == 5
    assert audit.events == []


def test_b_typed_requests_reject_unknown_fields_and_datasets(world: World) -> None:
    from ella_connector_sdk import Filter, InvalidRequest, UnknownDataset

    c = SqlWarehouseConnector(world.warehouse, audit=MemoryAudit())
    with pytest.raises(UnknownDataset):
        c.search(SearchRequest(dataset="sqlite_master"))
    with pytest.raises(InvalidRequest):
        c.search(
            SearchRequest(dataset="customers", filters=[Filter(field='x" OR 1=1 --', value=1)])
        )


def test_b_the_whole_read_path_leaves_the_warehouse_byte_identical(world: World) -> None:
    before = file_sha256(world.warehouse)
    c = SqlWarehouseConnector(world.warehouse, audit=MemoryAudit())
    c.search(SearchRequest(dataset="transactions", limit=50))
    c.get(GetRequest(dataset="customers", key="CUST-0001"))
    assert file_sha256(world.warehouse) == before


# ============================ layer (c): the protocol ======================================


def test_c_connectors_expose_only_read_verbs(world: World) -> None:
    sql = SqlWarehouseConnector(world.warehouse, audit=MemoryAudit())
    files = FileDropConnector(world.feed_dir, audit=MemoryAudit())
    for obj in (sql, files):
        assert check_instance(obj) == []
        public = sorted(n for n in dir(obj) if not n.startswith("_"))
        assert public == [
            "aggregate",
            "describe",
            "dispose",
            "get",
            "manifest",
            "recheck",
            "search",
            "status",
        ]


def test_c_no_write_verb_exists_anywhere_in_the_sdk() -> None:
    import re

    import ella_connector_sdk.protocol as proto

    names = [n for n in dir(proto) if not n.startswith("_")]
    assert not [
        n
        for n in names
        if re.search(r"create|update|delete|write|put|patch|assign|escalate", n, re.I)
    ]
    assert proto.VERBS == ("describe", "search", "get", "aggregate")


def test_c_file_drop_cannot_escape_its_directory_and_logs_the_attempt(world: World) -> None:
    audit = MemoryAudit()
    c = FileDropConnector(
        world.feed_dir, audit=audit, datasets={"evil": ("../warehouse.sqlite", "id")}
    )
    with pytest.raises(ReadOnlyViolation):
        c.search(SearchRequest(dataset="evil"))
    assert audit.kinds() == ["file.denied"]


def test_c_file_drop_leaves_files_untouched(world: World) -> None:
    before = {p.name: file_sha256(p) for p in world.feed_dir.iterdir()}
    c = FileDropConnector(world.feed_dir, audit=MemoryAudit())
    c.search(SearchRequest(dataset="alerts"))
    c.search(SearchRequest(dataset="watchlist"))
    assert {p.name: file_sha256(p) for p in world.feed_dir.iterdir()} == before
