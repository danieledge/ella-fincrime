"""SQLite store for concept versions. Versions are immutable; only governance columns change."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

from .model import ConceptDef, ConceptVersion, Scope, Status

_SCHEMA = """
CREATE TABLE IF NOT EXISTS concept_versions (
    scope TEXT NOT NULL,
    owner_key TEXT NOT NULL,
    cid TEXT NOT NULL,
    version INTEGER NOT NULL,
    author TEXT NOT NULL,
    status TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL,
    submitted_at TEXT,
    approved_by TEXT,
    approved_at TEXT,
    retired_at TEXT,
    promoted_from TEXT,
    PRIMARY KEY (scope, owner_key, cid, version)
);
CREATE TRIGGER IF NOT EXISTS concept_no_delete BEFORE DELETE ON concept_versions
BEGIN SELECT RAISE(ABORT, 'concept versions are never deleted'); END;
CREATE TRIGGER IF NOT EXISTS concept_body_immutable
BEFORE UPDATE OF scope, owner_key, cid, version, author, body, created_at ON concept_versions
BEGIN SELECT RAISE(ABORT, 'a concept version is immutable; add a new version'); END;
"""

_COLS = (
    "scope, owner_key, cid, version, author, status, body, created_at, submitted_at, "
    "approved_by, approved_at, retired_at, promoted_from"
)


def _row(r: tuple[object, ...]) -> ConceptVersion:
    return ConceptVersion(
        scope=r[0],  # type: ignore[arg-type]
        owner_subject=str(r[1]),
        version=r[3],  # type: ignore[arg-type]
        author=str(r[4]),
        status=r[5],  # type: ignore[arg-type]
        definition=ConceptDef.model_validate_json(str(r[6])),
        created_at=str(r[7]),
        submitted_at=r[8],  # type: ignore[arg-type]
        approved_by=r[9],  # type: ignore[arg-type]
        approved_at=r[10],  # type: ignore[arg-type]
        retired_at=r[11],  # type: ignore[arg-type]
        promoted_from=r[12],  # type: ignore[arg-type]
    )


class ConceptStore:
    def __init__(self, path: str | Path) -> None:
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.executescript(_SCHEMA)

    def next_version(self, scope: Scope, owner_key: str, cid: str) -> int:
        with self._lock:
            r = self._db.execute(
                "SELECT MAX(version) FROM concept_versions WHERE scope=? AND owner_key=? AND cid=?",
                (scope, owner_key, cid),
            ).fetchone()
        return int(r[0] or 0) + 1

    def add(self, cv: ConceptVersion) -> None:
        with self._lock:
            self._db.execute(
                f"INSERT INTO concept_versions ({_COLS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",  # noqa: S608
                (
                    cv.scope, cv.owner_subject, cv.definition.id, cv.version, cv.author, cv.status,
                    cv.definition.model_dump_json(), cv.created_at, cv.submitted_at,
                    cv.approved_by, cv.approved_at, cv.retired_at, cv.promoted_from,
                ),
            )  # fmt: skip

    def set_state(self, cv: ConceptVersion, **changes: str | None) -> ConceptVersion:
        allowed = {"status", "submitted_at", "approved_by", "approved_at", "retired_at"}
        if set(changes) - allowed:
            raise ValueError("only governance columns may change")
        sets = ", ".join(f"{k}=?" for k in changes)
        with self._lock:
            self._db.execute(
                f"UPDATE concept_versions SET {sets} WHERE scope=? AND owner_key=? AND cid=? AND version=?",  # noqa: S608
                (*changes.values(), cv.scope, cv.owner_subject, cv.definition.id, cv.version),
            )
        return cv.model_copy(update=changes)

    def get(self, scope: Scope, owner_key: str, cid: str, version: int) -> ConceptVersion | None:
        with self._lock:
            r = self._db.execute(
                f"SELECT {_COLS} FROM concept_versions WHERE scope=? AND owner_key=? AND cid=? AND version=?",  # noqa: S608
                (scope, owner_key, cid, version),
            ).fetchone()
        return _row(r) if r else None

    def all(self, *, status: Status | None = None) -> list[ConceptVersion]:
        q = f"SELECT {_COLS} FROM concept_versions"  # noqa: S608
        args: tuple[str, ...] = ()
        if status:
            q += " WHERE status=?"
            args = (status,)
        with self._lock:
            rows = self._db.execute(q + " ORDER BY cid, scope, owner_key, version", args).fetchall()
        return [_row(r) for r in rows]
