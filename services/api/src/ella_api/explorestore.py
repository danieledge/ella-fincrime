"""Exploration runs, their events and the promotions made from them.

Events are written as they happen, already scrubbed, so a screen that joins late or reloads sees
the same run, and a finished run can be replayed from here without a model or a source.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY, owner TEXT NOT NULL, source TEXT NOT NULL, use_case TEXT NOT NULL,
    question TEXT NOT NULL, model_id TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL,
    finished_at TEXT);
CREATE TABLE IF NOT EXISTS events (
    run_id TEXT NOT NULL, n INTEGER NOT NULL, body TEXT NOT NULL, PRIMARY KEY (run_id, n));
CREATE TABLE IF NOT EXISTS promotions (
    concept_id TEXT NOT NULL, scope TEXT NOT NULL, version INTEGER NOT NULL, run_id TEXT NOT NULL,
    finding_id TEXT NOT NULL, origin TEXT NOT NULL, subject_field TEXT NOT NULL,
    min_count INTEGER NOT NULL, author TEXT NOT NULL, PRIMARY KEY (concept_id, scope, version, author));
"""
_RUN_COLS = (
    "run_id", "owner", "source", "use_case", "question", "model_id", "status", "created_at",
    "finished_at",
)  # fmt: skip


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class ExploreStore:
    def __init__(self, path: str | Path) -> None:
        self._lock = threading.RLock()
        self.changed = threading.Condition(self._lock)
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.executescript(_SCHEMA)
        # a run left "running" by a process that has gone will never finish
        self._db.execute("UPDATE runs SET status='interrupted' WHERE status='running'")

    def add_run(
        self, run_id: str, owner: str, source: str, use_case: str, question: str, model_id: str
    ) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO runs VALUES (?,?,?,?,?,?,?,?,?)",
                (run_id, owner, source, use_case, question, model_id, "running", _now(), None),
            )

    def finish(self, run_id: str, status: str) -> None:
        with self.changed:
            self._db.execute(
                "UPDATE runs SET status=?, finished_at=? WHERE run_id=?", (status, _now(), run_id)
            )
            self.changed.notify_all()

    def append(self, run_id: str, event: dict[str, Any]) -> None:
        """Store one event. `n` is its place in the run, assigned here."""
        with self.changed:
            n = self._db.execute(
                "SELECT COALESCE(MAX(n), -1) + 1 FROM events WHERE run_id=?", (run_id,)
            ).fetchone()[0]
            self._db.execute(
                "INSERT INTO events VALUES (?,?,?)",
                (run_id, n, json.dumps({**event, "seq": n}, default=str)),
            )
            self.changed.notify_all()

    def events(self, run_id: str, after: int = -1) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT body FROM events WHERE run_id=? AND n>? ORDER BY n", (run_id, after)
            ).fetchall()
        return [json.loads(r[0]) for r in rows]

    def run(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            r = self._db.execute(
                f"SELECT {','.join(_RUN_COLS)} FROM runs WHERE run_id=?",  # noqa: S608
                (run_id,),
            ).fetchone()
        return dict(zip(_RUN_COLS, r, strict=True)) if r else None

    def runs(self, owner: str | None, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                f"SELECT {','.join(_RUN_COLS)} FROM runs WHERE (? IS NULL OR owner=?) "  # noqa: S608
                "ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (owner, owner, limit),
            ).fetchall()
        return [dict(zip(_RUN_COLS, r, strict=True)) for r in rows]

    def running(self, owner: str | None = None) -> int:
        return sum(r["status"] == "running" for r in self.runs(owner, 200))

    def add_promotion(self, **row: Any) -> None:
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO promotions VALUES (:concept_id, :scope, :version, :run_id, "
                ":finding_id, :origin, :subject_field, :min_count, :author)",
                row,
            )

    def promotion(
        self, concept_id: str, scope: str, version: int, author: str
    ) -> dict[str, Any] | None:
        with self._lock:
            cur = self._db.execute(
                "SELECT * FROM promotions WHERE concept_id=? AND scope=? AND version=? AND author=?",
                (concept_id, scope, version, author),
            )
            r = cur.fetchone()
            return dict(zip([c[0] for c in cur.description], r, strict=True)) if r else None
