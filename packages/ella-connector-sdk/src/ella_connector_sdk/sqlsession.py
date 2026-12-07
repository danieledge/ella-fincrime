"""Read-only SQLite access. Layer (a): the driver.

Three things are stacked here, none of which relies on the SQL validator:
  1. the file is opened with mode=ro, so SQLite itself refuses writes;
  2. PRAGMA query_only is on;
  3. an authorizer allows only SELECT-class actions and denies ATTACH, PRAGMA and the rest.
Before use, `connect_checked` looks for write capability without attempting a write and
refuses to proceed if it finds any.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import quote

from ella_domain import AuditSink, sha256_hex

from .errors import ReadOnlyViolation, SourceTimeout, WriteCapabilityDetected
from .privileges import PrivilegeGate, PrivilegeMonitor
from .sqlguard import validate_select

_ALLOWED_ACTIONS = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_RECURSIVE}
_DENIED_FUNCTIONS = {"load_extension", "readfile", "writefile", "edit", "fts3_tokenizer"}
_DESCRIBE_PRAGMAS = {"table_info", "table_xinfo"}


def _authorizer(
    action: int, arg1: str | None, arg2: str | None, db: str | None, src: str | None
) -> int:
    if action in _ALLOWED_ACTIONS:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION:
        return (
            sqlite3.SQLITE_DENY if (arg2 or "").lower() in _DENIED_FUNCTIONS else sqlite3.SQLITE_OK
        )
    if action == sqlite3.SQLITE_PRAGMA and (arg1 or "").lower() in _DESCRIBE_PRAGMAS:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def open_readonly_sqlite(path: str | Path) -> sqlite3.Connection:
    """Open for reading only. Raises FileNotFoundError rather than creating a file."""
    p = Path(path).resolve()
    if not p.is_file():
        raise FileNotFoundError(str(p))
    conn = sqlite3.connect(
        f"file:{quote(str(p))}?mode=ro", uri=True, check_same_thread=False, isolation_level=None
    )
    conn.execute("PRAGMA query_only = ON")
    return conn


def write_capability_findings(path: str | Path, conn: sqlite3.Connection) -> list[str]:
    """Look for ways this connection could write, without trying to write."""
    findings: list[str] = []
    if Path(path).stat().st_mode & 0o222:
        findings.append(f"write permission bits set on {Path(path).name}")
    try:
        row = conn.execute("PRAGMA query_only").fetchone()
    except sqlite3.DatabaseError:
        row = (1,)  # the authorizer refuses PRAGMA, so it is already installed
    if not row or row[0] != 1:
        findings.append("query_only is not enabled")
    return findings


def connect_checked(
    path: str | Path,
    *,
    audit: AuditSink,
    connector_id: str,
    gate: PrivilegeGate | None = None,
) -> sqlite3.Connection:
    """Open read-only and run the privilege check. Raises unless clean or acknowledged."""
    return connect_with_monitor(path, audit=audit, connector_id=connector_id, gate=gate)[0]


def connect_with_monitor(
    path: str | Path,
    *,
    audit: AuditSink,
    connector_id: str,
    gate: PrivilegeGate | None = None,
) -> tuple[sqlite3.Connection, PrivilegeMonitor]:
    conn = open_readonly_sqlite(path)
    monitor = PrivilegeMonitor(
        connector_id,
        gate or PrivilegeGate(audit=audit),
        lambda: write_capability_findings(path, conn),
    )
    try:
        monitor.check()
    except WriteCapabilityDetected:
        conn.close()
        raise
    conn.set_authorizer(_authorizer)
    return conn, monitor


Validator = Callable[..., str]


class ReadOnlySqlSession:
    """The only way a connector runs SQL. No executemany, no cursor, no autocommit toggle."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        *,
        connector_id: str,
        allowed_tables: frozenset[str],
        max_rows: int,
        timeout_s: float,
        audit: AuditSink,
        validator: Validator = validate_select,
    ) -> None:
        self._conn = conn
        self._id = connector_id
        self._tables = allowed_tables
        self._max_rows = max_rows
        self._timeout = timeout_s
        self._audit = audit
        self._lock = threading.Lock()
        # Replacing the validator is for tests that need to reach the driver layer.
        self._validator = validator

    def query(
        self, sql: str, params: Sequence[Any] = ()
    ) -> tuple[list[str], list[tuple[Any, ...]], str]:
        """Validate, run, and return (columns, rows, fingerprint). Fetches at most max_rows + 1."""
        digest = sha256_hex(sql)[:16]
        try:
            safe = self._validator(sql, allowed_tables=self._tables, max_rows=self._max_rows + 1)
        except ReadOnlyViolation as e:
            self._audit.record(
                "sql.denied", {"connector": self._id, "statement": digest, "reason": str(e)}
            )
            raise
        try:
            with self._lock:
                deadline = time.monotonic() + self._timeout
                self._conn.set_progress_handler(
                    lambda: 1 if time.monotonic() > deadline else 0, 2000
                )
                try:
                    cur = self._conn.execute(safe, tuple(params))
                    cols = [d[0] for d in cur.description or []]
                    rows = cur.fetchmany(self._max_rows + 1)
                finally:
                    self._conn.set_progress_handler(None, 0)
        except sqlite3.DatabaseError as e:
            msg = str(e).lower()
            if "interrupted" in msg:
                self._audit.record("sql.timeout", {"connector": self._id, "statement": digest})
                raise SourceTimeout("query exceeded the time limit") from e
            if any(
                s in msg for s in ("readonly", "not authorized", "query_only", "attempt to write")
            ):
                self._audit.record(
                    "driver.write_blocked",
                    {"connector": self._id, "statement": digest, "error": str(e)},
                )
                raise ReadOnlyViolation(f"driver refused: {e}") from e
            raise
        return cols, rows, sha256_hex(safe)[:16]

    @property
    def lock(self) -> threading.Lock:
        """Held for every use of the shared connection. Query installs a progress handler, and
        changing it while another thread is mid-statement on the same connection can deadlock,
        so anything else that touches the connection takes this lock too."""
        return self._lock

    def table_columns(self, table: str) -> list[tuple[str, str]]:
        """Fixed describe template. The table name must be an approved dataset."""
        if table not in self._tables:
            raise ReadOnlyViolation(f"{table!r} is not an approved dataset")
        with self._lock:
            rows = self._conn.execute(f'PRAGMA table_info("{table}")').fetchall()
        return [(r[1], r[2]) for r in rows]

    def close(self) -> None:
        self._conn.close()
