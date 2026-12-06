"""The write-access warning, applied to the two Phase 0 connectors.

Scenarios (a) to (f) come from the shared contract in the SDK. The battery below runs
write attempts against a connector whose account can write and whose warning has been
acknowledged: the request layer is then the only thing standing in the way.
"""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest
from ella_connector_file_drop import FileDropConnector
from ella_connector_sdk import (
    SQL_EVASION,
    PrivilegeGate,
    ReadOnlyViolation,
    SearchRequest,
    WriteCapabilityDetected,
    check_connector,
    check_privilege_contract,
)
from ella_connector_sql_warehouse import SqlWarehouseConnector
from ella_domain import MemoryAudit
from ella_synth import World

from conftest import file_sha256

PREFIX = "write permission bits set on "


def test_sql_warehouse_privilege_contract(world: World, tmp_path: Path) -> None:
    def build(privs: tuple[str, ...], gate: PrivilegeGate) -> SqlWarehouseConnector:
        # one file, so the finding names the file; different privilege sets get different names
        name = "+".join(p.removeprefix(PREFIX) for p in privs) or "clean.sqlite"
        p = tmp_path / name
        if not p.exists():
            shutil.copy(world.warehouse, p)
        p.chmod(0o666 if privs else 0o444)
        return SqlWarehouseConnector(p, audit=MemoryAudit(), gate=gate)

    check_privilege_contract(
        build,
        write_privileges=(PREFIX + "w.sqlite",),
        extra_privilege=PREFIX + "x.sqlite",
    )


def test_file_drop_privilege_contract(tmp_path: Path) -> None:
    data = {"records": [{"k": "a"}]}
    for n in ("a.json", "b.json", "c.json"):
        (tmp_path / n).write_text(json.dumps(data), encoding="utf-8")

    def build(privs: tuple[str, ...], gate: PrivilegeGate) -> FileDropConnector:
        wanted = {p.removeprefix(PREFIX) for p in privs}
        for n in ("a.json", "b.json", "c.json"):
            (tmp_path / n).chmod(0o666 if n in wanted else 0o444)
        return FileDropConnector(
            tmp_path,
            audit=MemoryAudit(),
            gate=gate,
            datasets={"a": ("a.json", "k"), "b": ("b.json", "k"), "c": ("c.json", "k")},
        )

    check_privilege_contract(
        build, write_privileges=(PREFIX + "a.json",), extra_privilege=PREFIX + "b.json"
    )


def test_contract_checks_pass_for_both_connectors(world: World) -> None:
    for c in (
        SqlWarehouseConnector(world.warehouse, audit=MemoryAudit()),
        FileDropConnector(world.feed_dir, audit=MemoryAudit()),
    ):
        assert check_connector(c) == []


@pytest.fixture
def acknowledged_writable(
    world: World, tmp_path: Path
) -> tuple[SqlWarehouseConnector, MemoryAudit, Path]:
    p = tmp_path / "rw.sqlite"
    shutil.copy(world.warehouse, p)
    p.chmod(0o666)
    audit = MemoryAudit()
    gate = PrivilegeGate(audit=audit)
    try:
        SqlWarehouseConnector(p, audit=audit, gate=gate)
    except WriteCapabilityDetected as e:
        gate.acknowledge(e.finding, actor="root", roles={"admin"}, reason="synthetic test")
    return SqlWarehouseConnector(p, audit=audit, gate=gate), audit, p


def test_evasion_battery_is_blocked_logged_and_never_executed(
    acknowledged_writable: tuple[SqlWarehouseConnector, MemoryAudit, Path],
) -> None:
    conn, audit, path = acknowledged_writable
    assert conn.status.state == "acknowledged" and "acknowledged by root" in conn.status.banner
    before = file_sha256(path)
    session = conn._session  # the last stop before the driver
    for n, sql in enumerate(SQL_EVASION, start=1):
        with pytest.raises(ReadOnlyViolation):
            session.query(sql)
        assert audit.kinds().count("sql.denied") == n, sql
    assert file_sha256(path) == before
    assert conn.search(SearchRequest(dataset="customers", limit=2)).rows  # reads still work


def test_driver_layer_also_blocks_with_the_validator_removed(
    acknowledged_writable: tuple[SqlWarehouseConnector, MemoryAudit, Path],
) -> None:
    conn, audit, path = acknowledged_writable
    before = file_sha256(path)
    conn._session._validator = lambda sql, **_: sql  # type: ignore[assignment]
    for sql in (
        "DELETE FROM customers",
        "DROP TABLE customers",
        "UPDATE accounts SET currency = 'x'",
    ):
        with pytest.raises(ReadOnlyViolation):
            conn._session.query(sql)
    assert audit.kinds().count("driver.write_blocked") == 3
    assert file_sha256(path) == before


def test_a_new_write_privilege_blocks_a_running_connector(tmp_path: Path) -> None:
    now = [datetime(2026, 1, 1, tzinfo=UTC)]
    data = tmp_path / "a.json"
    data.write_text(json.dumps({"records": [{"k": "a"}]}), encoding="utf-8")
    data.chmod(0o666)
    gate = PrivilegeGate(clock=lambda: now[0])
    with pytest.raises(WriteCapabilityDetected) as e:
        FileDropConnector(tmp_path, audit=MemoryAudit(), gate=gate, datasets={"a": ("a.json", "k")})
    gate.acknowledge(e.value.finding, actor="root", roles={"admin"}, reason="legacy share")
    c = FileDropConnector(tmp_path, audit=MemoryAudit(), gate=gate, datasets={"a": ("a.json", "k")})
    assert c.search(SearchRequest(dataset="a")).rows
    now[0] = datetime(2026, 6, 1, tzinfo=UTC)  # past the 90 day expiry
    with pytest.raises(WriteCapabilityDetected):
        c.recheck()
    assert c.status.state == "blocked"
    with pytest.raises(WriteCapabilityDetected):
        c.search(SearchRequest(dataset="a"))
