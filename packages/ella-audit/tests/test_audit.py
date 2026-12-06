from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from ella_audit import AuditLog


def fixed_clock() -> str:
    return "2026-12-06T00:00:00+00:00"


@pytest.fixture
def log(tmp_path: Path) -> AuditLog:
    lg = AuditLog(tmp_path / "audit.sqlite", clock=fixed_clock)
    for i in range(5):
        lg.record("tool.call", {"n": i})
    return lg


def raw(tmp_path: Path) -> sqlite3.Connection:
    return sqlite3.connect(tmp_path / "audit.sqlite", isolation_level=None)


def test_clean_chain_verifies(log: AuditLog) -> None:
    r = log.verify()
    assert r.ok and r.checked == 5
    assert log.head()[0] == 5


def test_triggers_reject_update_and_delete(log: AuditLog, tmp_path: Path) -> None:
    db = raw(tmp_path)
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        db.execute("UPDATE audit_event SET payload='{}' WHERE seq=2")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        db.execute("DELETE FROM audit_event WHERE seq=2")


def test_modified_row_fails_verification_even_without_triggers(
    log: AuditLog, tmp_path: Path
) -> None:
    db = raw(tmp_path)
    db.execute("DROP TRIGGER audit_no_update")
    db.execute("UPDATE audit_event SET payload='{\"n\":99}' WHERE seq=3")
    r = log.verify()
    assert not r.ok and r.first_bad_seq == 3 and "hash" in r.reason


def test_rehashed_row_breaks_the_next_link(log: AuditLog, tmp_path: Path) -> None:
    """An attacker who recomputes one row's hash still breaks prev_hash of the next row."""
    from ella_audit.log import _digest

    db = raw(tmp_path)
    db.execute("DROP TRIGGER audit_no_update")
    seq, ts, kind, prev = db.execute(
        "SELECT seq, ts, kind, prev_hash FROM audit_event WHERE seq=2"
    ).fetchone()
    body = '{"n":42}'
    db.execute(
        "UPDATE audit_event SET payload=?, hash=? WHERE seq=2",
        (body, _digest(seq, ts, kind, body, prev)),
    )
    r = log.verify()
    assert not r.ok and r.first_bad_seq == 3 and "prev_hash" in r.reason


def test_deleted_row_is_detected(log: AuditLog, tmp_path: Path) -> None:
    db = raw(tmp_path)
    db.execute("DROP TRIGGER audit_no_delete")
    db.execute("DELETE FROM audit_event WHERE seq=3")
    r = log.verify()
    assert not r.ok and "sequence" in r.reason


def test_truncated_tail_is_caught_by_anchored_head(log: AuditLog, tmp_path: Path) -> None:
    anchor = log.head()
    db = raw(tmp_path)
    db.execute("DROP TRIGGER audit_no_delete")
    db.execute("DELETE FROM audit_event WHERE seq=5")
    assert log.verify().ok  # the chain alone cannot see a cut tail
    r = log.verify(expected_head=anchor)
    assert not r.ok and "anchored" in r.reason


def test_append_after_reopen_continues_chain(tmp_path: Path) -> None:
    a = AuditLog(tmp_path / "x.sqlite")
    a.record("k", {"a": 1})
    a.close()
    b = AuditLog(tmp_path / "x.sqlite")
    b.record("k", {"a": 2})
    assert b.verify().ok and b.head()[0] == 2
