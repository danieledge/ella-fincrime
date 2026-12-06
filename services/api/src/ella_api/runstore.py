"""Run store: the assistant's own record of runs. Insert and read only."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ella_domain import canonical_json, sha256_hex

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    alert_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL,
    inputs TEXT NOT NULL,
    output TEXT NOT NULL,
    output_sha256 TEXT NOT NULL,
    created_by TEXT NOT NULL DEFAULT ''
);
CREATE TRIGGER IF NOT EXISTS runs_no_update BEFORE UPDATE ON runs
BEGIN SELECT RAISE(ABORT, 'runs are immutable'); END;
CREATE TRIGGER IF NOT EXISTS runs_no_delete BEFORE DELETE ON runs
BEGIN SELECT RAISE(ABORT, 'runs are immutable'); END;
"""


class RunStore:
    def __init__(self, path: str | Path) -> None:
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.executescript(_SCHEMA)
        cols = {r[1] for r in self._db.execute("PRAGMA table_info(runs)")}
        if "created_by" not in cols:  # store from before authentication; owner is unknown
            self._db.execute("ALTER TABLE runs ADD COLUMN created_by TEXT NOT NULL DEFAULT ''")

    def add(
        self,
        run_id: str,
        alert_id: str,
        inputs: dict[str, Any],
        output: dict[str, Any],
        created_by: str,
    ) -> str:
        text = canonical_json(output)
        with self._lock:
            self._db.execute(
                "INSERT INTO runs (run_id, alert_id, created_at, status, inputs, output, output_sha256, created_by) VALUES (?,?,?,?,?,?,?,?)",
                (
                    run_id,
                    alert_id,
                    datetime.now(UTC).isoformat(timespec="seconds"),
                    output["status"],
                    canonical_json(inputs),
                    text,
                    sha256_hex(text),
                    created_by,
                ),
            )
        return text

    def get(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            r = self._db.execute(
                "SELECT run_id, alert_id, created_at, status, inputs, output, output_sha256, created_by "
                "FROM runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
        if r is None:
            return None
        return {
            "run_id": r[0],
            "alert_id": r[1],
            "created_at": r[2],
            "status": r[3],
            "inputs": json.loads(r[4]),
            "output_text": r[5],
            "output": json.loads(r[5]),
            "output_sha256": r[6],
            "created_by": r[7],
        }

    def latest_for(self, alert_id: str, subject: str | None) -> dict[str, Any] | None:
        """The newest run on an alert, by one analyst (or by anyone when `subject` is None)."""
        sql = "SELECT run_id FROM runs WHERE alert_id = ?"
        args: list[Any] = [alert_id]
        if subject is not None:
            sql += " AND created_by = ?"
            args.append(subject)
        with self._lock:
            r = self._db.execute(sql + " ORDER BY rowid DESC LIMIT 1", args).fetchone()
        return self.get(r[0]) if r else None

    def version_of(self, run_id: str) -> int:
        """1 for the first run on an alert by that analyst, 2 for the next, and so on."""
        with self._lock:
            r = self._db.execute(
                "SELECT COUNT(*) FROM runs WHERE rowid <= (SELECT rowid FROM runs WHERE run_id=?) "
                "AND alert_id = (SELECT alert_id FROM runs WHERE run_id=?) "
                "AND created_by = (SELECT created_by FROM runs WHERE run_id=?)",
                (run_id, run_id, run_id),
            ).fetchone()
        return int(r[0])

    def stats(self) -> list[dict[str, Any]]:
        """One light row per run, for dashboards: no claims, no evidence."""
        with self._lock:
            rows = self._db.execute(
                "SELECT run_id, alert_id, created_at, status, output FROM runs ORDER BY rowid"
            ).fetchall()
        out = []
        for r in rows:
            rec = json.loads(r[4])["recommendation"]
            out.append({
                "run_id": r[0], "alert_id": r[1], "created_at": r[2], "status": r[3],
                "disposition": rec["disposition"], "needs_human": rec["needs_human"],
            })  # fmt: skip
        return out
