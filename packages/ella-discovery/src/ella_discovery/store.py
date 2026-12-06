"""SQLite store for runs, reviewer decisions, mapping versions and drift reports.

ELLA's own file; never the source. A run's result is statistics and masks as JSON. Versions
are immutable once approved: only their state changes (approved, active, superseded). The salt
used to hash value sketches is created here once and never leaves the file.
"""

from __future__ import annotations

import json
import secrets
import sqlite3
import threading
from pathlib import Path
from typing import Any

from .model import Decision

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY, connector_id TEXT NOT NULL, created_by TEXT NOT NULL, created_at TEXT NOT NULL,
  status TEXT NOT NULL, scope TEXT NOT NULL, limits TEXT NOT NULL, progress TEXT NOT NULL DEFAULT '{}',
  result TEXT, error TEXT, base_version TEXT, qa TEXT, finished_at TEXT);
CREATE TABLE IF NOT EXISTS decisions (
  run_id TEXT NOT NULL, key TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY (run_id, key));
CREATE TABLE IF NOT EXISTS versions (
  connector_id TEXT NOT NULL, version TEXT NOT NULL, state TEXT NOT NULL, yaml TEXT NOT NULL,
  content_hash TEXT NOT NULL, run_id TEXT NOT NULL, created_by TEXT NOT NULL, approved_by TEXT NOT NULL,
  approved_at TEXT NOT NULL, diff TEXT NOT NULL, reviewers TEXT NOT NULL, activated_by TEXT, activated_at TEXT,
  drift TEXT, PRIMARY KEY (connector_id, version));
CREATE TABLE IF NOT EXISTS drift (
  id INTEGER PRIMARY KEY AUTOINCREMENT, connector_id TEXT NOT NULL, created_at TEXT NOT NULL, report TEXT NOT NULL);
"""


class DiscoveryStore:
    def __init__(self, path: str | Path) -> None:
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._db.executescript(_SCHEMA)
            if self.get_meta("salt") is None:
                self._set_meta("salt", secrets.token_hex(16))

    # ---- meta ----------------------------------------------------------------------------
    def get_meta(self, k: str) -> str | None:
        with self._lock:
            r = self._db.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
        return str(r["v"]) if r else None

    def _set_meta(self, k: str, v: str) -> None:
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO meta (k, v) VALUES (?, ?)", (k, v))

    @property
    def salt(self) -> bytes:
        return bytes.fromhex(self.get_meta("salt") or "")

    # ---- runs ----------------------------------------------------------------------------
    def create_run(
        self,
        run_id: str,
        connector_id: str,
        who: str,
        at: str,
        scope: dict[str, Any],
        limits: dict[str, Any],
        base_version: str | None,
    ) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO runs (run_id, connector_id, created_by, created_at, status, scope, limits, base_version)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (
                    run_id,
                    connector_id,
                    who,
                    at,
                    "queued",
                    json.dumps(scope),
                    json.dumps(limits),
                    base_version,
                ),
            )

    def update_run(self, run_id: str, **cols: Any) -> None:
        allowed = {"status", "progress", "result", "error", "qa", "finished_at"}
        if not set(cols) <= allowed:
            raise ValueError("unknown run column")
        sets = ", ".join(f"{k}=?" for k in cols)
        vals = [v if isinstance(v, str) or v is None else json.dumps(v) for v in cols.values()]
        with self._lock:
            self._db.execute(f"UPDATE runs SET {sets} WHERE run_id=?", (*vals, run_id))  # noqa: S608

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            r = self._db.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
        return self._run(r) if r else None

    def list_runs(self, connector_id: str | None = None) -> list[dict[str, Any]]:
        q, a = "SELECT * FROM runs", tuple[str, ...]()
        if connector_id:
            q, a = q + " WHERE connector_id=?", (connector_id,)
        with self._lock:
            rows = self._db.execute(q + " ORDER BY created_at DESC", a).fetchall()
        return [{k: v for k, v in self._run(r).items() if k != "result"} for r in rows]

    @staticmethod
    def _run(r: sqlite3.Row) -> dict[str, Any]:
        d = dict(r)
        for k in ("scope", "limits", "progress", "qa"):
            d[k] = json.loads(d[k]) if d.get(k) else None
        return d

    # ---- decisions -----------------------------------------------------------------------
    def set_decision(self, run_id: str, d: Decision) -> None:
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO decisions (run_id, key, body) VALUES (?,?,?)",
                (run_id, d.key, d.model_dump_json()),
            )

    def decisions(self, run_id: str) -> dict[str, Decision]:
        with self._lock:
            rows = self._db.execute(
                "SELECT body FROM decisions WHERE run_id=?", (run_id,)
            ).fetchall()
        out = [Decision.model_validate_json(r["body"]) for r in rows]
        return {d.key: d for d in out}

    # ---- versions ------------------------------------------------------------------------
    def add_version(self, row: dict[str, Any]) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO versions (connector_id, version, state, yaml, content_hash, run_id, created_by, approved_by,"
                " approved_at, diff, reviewers) VALUES (:connector_id,:version,:state,:yaml,:content_hash,:run_id,"
                ":created_by,:approved_by,:approved_at,:diff,:reviewers)",
                {**row, "diff": json.dumps(row["diff"]), "reviewers": json.dumps(row["reviewers"])},
            )

    def versions(self, connector_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM versions WHERE connector_id=? ORDER BY approved_at, version",
                (connector_id,),
            ).fetchall()
        return [self._ver(r) for r in rows]

    def version(self, connector_id: str, version: str) -> dict[str, Any] | None:
        with self._lock:
            r = self._db.execute(
                "SELECT * FROM versions WHERE connector_id=? AND version=?", (connector_id, version)
            ).fetchone()
        return self._ver(r) if r else None

    def active(self, connector_id: str) -> dict[str, Any] | None:
        with self._lock:
            r = self._db.execute(
                "SELECT * FROM versions WHERE connector_id=? AND state='active'", (connector_id,)
            ).fetchone()
        return self._ver(r) if r else None

    def all_active(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM versions WHERE state='active'").fetchall()
        return [self._ver(r) for r in rows]

    def set_state(self, connector_id: str, version: str, state: str, **extra: Any) -> None:
        allowed = {"activated_by", "activated_at", "drift"}
        sets = ["state=?"]
        vals: list[Any] = [state]
        for k, v in extra.items():
            if k not in allowed:
                raise ValueError("unknown version column")
            sets.append(f"{k}=?")
            vals.append(v if isinstance(v, str) or v is None else json.dumps(v))
        with self._lock:
            self._db.execute(
                f"UPDATE versions SET {', '.join(sets)} WHERE connector_id=? AND version=?",  # noqa: S608
                (*vals, connector_id, version),
            )

    @staticmethod
    def _ver(r: sqlite3.Row) -> dict[str, Any]:
        d = dict(r)
        d["diff"] = json.loads(d["diff"])
        d["reviewers"] = json.loads(d["reviewers"])
        d["drift"] = json.loads(d["drift"]) if d.get("drift") else None
        return d

    # ---- drift ---------------------------------------------------------------------------
    def add_drift(self, connector_id: str, at: str, report: dict[str, Any]) -> int:
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO drift (connector_id, created_at, report) VALUES (?,?,?)",
                (connector_id, at, json.dumps(report)),
            )
        return int(cur.lastrowid or 0)

    def drift_reports(self, connector_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM drift WHERE connector_id=? ORDER BY id DESC", (connector_id,)
            ).fetchall()
        return [
            {"id": r["id"], "created_at": r["created_at"], **json.loads(r["report"])} for r in rows
        ]
