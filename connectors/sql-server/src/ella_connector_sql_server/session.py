"""The only way a connector runs T-SQL.

Two independent checks sit in front of the driver, and a third thing sits behind it:
  1. the sqlglot validator (`validator.py`), which regenerates the statement;
  2. the driver gate below, a lexical check on the final text that does not use sqlglot:
     it starts with SELECT or WITH, has no statement separator, no comment and no banned
     keyword, and is plain ASCII once quoted names and strings are taken out;
  3. the connection itself: ApplicationIntent=ReadOnly where the driver supports it, and a
     rollback after every statement, so nothing is ever committed from here.
Neither check depends on the other. Replacing the validator in a test leaves the gate, and
the gate has no switch.

Catalogue queries (privilege check, introspection) are fixed templates from `catalogue.py`,
selected by name. They pass the same gate.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable, Sequence
from typing import Any, Protocol

from ella_connector_sdk import (
    ConnectorError,
    ReadOnlyViolation,
    Secret,
    SourceTimeout,
    SqlRejected,
)
from ella_domain import AuditSink, sha256_hex

from .catalogue import TEMPLATES
from .validator import validate_tsql_select


class DbApi(Protocol):
    """What a driver adapter provides. Nothing else of the driver is reachable."""

    def execute(
        self, sql: str, params: Sequence[Any], *, fetch: int
    ) -> tuple[list[str], list[tuple[Any, ...]]]: ...

    def close(self) -> None: ...


Validator = Callable[..., str]

_QUOTED = re.compile(r"'(?:[^']|'')*'|\[(?:[^\]]|\]\])*\]|\"(?:[^\"]|\"\")*\"")
_BANNED = re.compile(
    r"\b(?:INSERT|UPDATE|DELETE|MERGE|DROP|ALTER|CREATE|TRUNCATE|EXEC|EXECUTE|INTO|GRANT|REVOKE|"
    r"DENY|BULK|WAITFOR|OPENROWSET|OPENQUERY|OPENDATASOURCE|OPENJSON|DECLARE|DBCC|BACKUP|RESTORE|"
    r"SHUTDOWN|KILL|RECONFIGURE|READTEXT|WRITETEXT|UPDATETEXT|PRINT|RAISERROR|THROW|BEGIN|COMMIT|"
    r"ROLLBACK|SAVE|USE|SET|GO|OUTPUT)\b|\b(?:XP|SP)_\w*",
    re.IGNORECASE,
)
_START = re.compile(r"^\s*(?:SELECT|WITH)\b", re.IGNORECASE)


def driver_gate(sql: str) -> None:
    """Raise SqlRejected unless `sql` looks like one plain read. Deliberately blunt."""
    bare = _QUOTED.sub("_Q_", sql)
    if not _START.match(bare):
        raise SqlRejected("driver gate: statement does not start with SELECT or WITH")
    if ";" in bare:
        raise SqlRejected("driver gate: statement separator")
    if "--" in bare or "/*" in bare or "*/" in bare:
        raise SqlRejected("driver gate: comment")
    if not bare.isascii():
        raise SqlRejected("driver gate: non-ASCII text outside quoted names")
    if re.search(r"\w+(?:\.\w+){2,}", bare):
        raise SqlRejected("driver gate: three or four part name")
    if re.search(r"\bNEXT\s+VALUE\s+FOR\b", bare, re.IGNORECASE):
        raise SqlRejected("driver gate: sequence")
    m = _BANNED.search(bare)
    if m:
        raise SqlRejected(f"driver gate: keyword {m.group(0).upper()}")


class ReadOnlySqlServerSession:
    def __init__(
        self,
        db: DbApi,
        *,
        connector_id: str,
        allowed_tables: frozenset[str],
        max_rows: int,
        audit: AuditSink,
        secrets: Sequence[Secret] = (),
        validator: Validator = validate_tsql_select,
    ) -> None:
        self._db = db
        self._id = connector_id
        self._tables = allowed_tables
        self._max_rows = max_rows
        self._audit = audit
        self._secrets = tuple(secrets)
        self._lock = threading.Lock()
        # Replacing the validator is for tests that need to reach the gate.
        self._validator = validator

    def _scrub(self, text: str) -> str:
        for s in self._secrets:
            text = s.scrub(text)
        return text[:300]

    def _run(
        self, sql: str, params: Sequence[Any], fetch: int
    ) -> tuple[list[str], list[tuple[Any, ...]]]:
        try:
            with self._lock:
                return self._db.execute(sql, tuple(params), fetch=fetch)
        except ConnectorError:
            raise
        except Exception as e:
            raise ConnectorError(
                f"database error: {type(e).__name__}: {self._scrub(str(e))}"
            ) from None

    def query(
        self, sql: str, params: Sequence[Any] = ()
    ) -> tuple[list[str], list[tuple[Any, ...]], str]:
        """Validate, gate, run. Returns (columns, rows, fingerprint); at most max_rows + 1 rows."""
        digest = sha256_hex(sql)[:16]
        layer = "validator"
        try:
            safe = self._validator(sql, allowed_tables=self._tables, max_rows=self._max_rows + 1)
            layer = "driver-gate"
            driver_gate(safe)
        except ReadOnlyViolation as e:
            self._audit.record(
                "sql.denied",
                {"connector": self._id, "statement": digest, "layer": layer, "reason": str(e)},
            )
            raise
        try:
            cols, rows = self._run(safe, params, self._max_rows + 1)
        except SourceTimeout:
            self._audit.record("sql.timeout", {"connector": self._id, "statement": digest})
            raise
        return cols, rows, sha256_hex(safe)[:16]

    def catalogue(
        self, name: str, params: Sequence[Any] = ()
    ) -> tuple[list[str], list[tuple[Any, ...]]]:
        """Run one fixed catalogue template by name. There is no way to pass SQL text."""
        sql = TEMPLATES.get(name)
        if sql is None:
            raise ReadOnlyViolation(f"unknown catalogue template {name!r}")
        driver_gate(sql)
        return self._run(sql, params, 5000)

    def close(self) -> None:
        self._db.close()
