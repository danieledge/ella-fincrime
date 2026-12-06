"""The assistant's own record of what analysts did with a triage run.

Four append-only tables in the API's own SQLite file: the analyst's provisional view, their
outcome feedback, their notes, and the token map a triage run used. Nothing here touches a
source system or an alert queue. Rows are never updated or deleted.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_SCHEMA = """
CREATE TABLE IF NOT EXISTS assessments (
    run_id TEXT NOT NULL, subject TEXT NOT NULL, alert_id TEXT NOT NULL,
    view TEXT NOT NULL, reason TEXT NOT NULL, recorded_at TEXT NOT NULL,
    PRIMARY KEY (run_id, subject)
);
CREATE TABLE IF NOT EXISTS outcomes (
    run_id TEXT NOT NULL, subject TEXT NOT NULL, alert_id TEXT NOT NULL,
    body TEXT NOT NULL, recorded_at TEXT NOT NULL,
    PRIMARY KEY (run_id, subject)
);
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, alert_id TEXT NOT NULL, subject TEXT NOT NULL,
    text TEXT NOT NULL, recorded_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS run_tokens (
    run_id TEXT PRIMARY KEY, tokens TEXT NOT NULL
);
"""
_TABLES = ("assessments", "outcomes", "notes", "run_tokens")
_TRIGGERS = "".join(
    f"CREATE TRIGGER IF NOT EXISTS {t}_no_update BEFORE UPDATE ON {t} "
    f"BEGIN SELECT RAISE(ABORT, '{t} are append-only'); END;"
    f"CREATE TRIGGER IF NOT EXISTS {t}_no_delete BEFORE DELETE ON {t} "
    f"BEGIN SELECT RAISE(ABORT, '{t} are append-only'); END;"
    for t in _TABLES
)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class WorkStore:
    def __init__(self, path: str | Path) -> None:
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.executescript(_SCHEMA + _TRIGGERS)

    # ---- provisional view -----------------------------------------------------------------
    def add_assessment(
        self, run_id: str, subject: str, alert_id: str, view: str, reason: str
    ) -> dict[str, Any] | None:
        """None when this analyst already recorded a view for the run."""
        at = _now()
        with self._lock:
            try:
                self._db.execute(
                    "INSERT INTO assessments VALUES (?,?,?,?,?,?)",
                    (run_id, subject, alert_id, view, reason, at),
                )
            except sqlite3.IntegrityError:
                return None
        return {"view": view, "reason": reason, "recorded_at": at}

    def assessment(self, run_id: str, subject: str) -> dict[str, Any] | None:
        with self._lock:
            r = self._db.execute(
                "SELECT view, reason, recorded_at FROM assessments WHERE run_id=? AND subject=?",
                (run_id, subject),
            ).fetchone()
        return {"view": r[0], "reason": r[1], "recorded_at": r[2]} if r else None

    # ---- outcome feedback -----------------------------------------------------------------
    def add_outcome(
        self, run_id: str, subject: str, alert_id: str, body: dict[str, Any]
    ) -> dict[str, Any] | None:
        at = _now()
        with self._lock:
            try:
                self._db.execute(
                    "INSERT INTO outcomes VALUES (?,?,?,?,?)",
                    (run_id, subject, alert_id, json.dumps(body, sort_keys=True), at),
                )
            except sqlite3.IntegrityError:
                return None
        return {**body, "recorded_at": at}

    def outcome(self, run_id: str, subject: str) -> dict[str, Any] | None:
        with self._lock:
            r = self._db.execute(
                "SELECT body, recorded_at FROM outcomes WHERE run_id=? AND subject=?",
                (run_id, subject),
            ).fetchone()
        return {**json.loads(r[0]), "recorded_at": r[1]} if r else None

    # ---- notes ----------------------------------------------------------------------------
    def add_note(self, alert_id: str, subject: str, text: str) -> dict[str, Any]:
        at = _now()
        with self._lock:
            self._db.execute(
                "INSERT INTO notes (alert_id, subject, text, recorded_at) VALUES (?,?,?,?)",
                (alert_id, subject, text, at),
            )
        return {"text": text, "recorded_at": at}

    def notes(self, alert_id: str, subject: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT text, recorded_at FROM notes WHERE alert_id=? AND subject=? ORDER BY id",
                (alert_id, subject),
            ).fetchall()
        return [{"text": t, "recorded_at": a} for t, a in rows]

    # ---- token map of a triage run --------------------------------------------------------
    def put_tokens(self, run_id: str, raw_to_token: dict[str, str]) -> None:
        with self._lock:
            self._db.execute(
                "INSERT OR IGNORE INTO run_tokens VALUES (?,?)",
                (run_id, json.dumps(raw_to_token, sort_keys=True)),
            )

    def tokens(self, run_id: str) -> dict[str, str]:
        with self._lock:
            r = self._db.execute(
                "SELECT tokens FROM run_tokens WHERE run_id=?", (run_id,)
            ).fetchone()
        return dict(json.loads(r[0])) if r else {}

    # ---- read-only aggregates for the governance screen -----------------------------------
    def assessments_all(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT run_id, subject, view, recorded_at FROM assessments ORDER BY rowid"
            ).fetchall()
        return [{"run_id": a, "subject": b, "view": c, "recorded_at": d} for a, b, c, d in rows]

    def outcomes_all(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT run_id, body, recorded_at FROM outcomes ORDER BY rowid"
            ).fetchall()
        return [{"run_id": a, **json.loads(b), "recorded_at": c} for a, b, c in rows]
