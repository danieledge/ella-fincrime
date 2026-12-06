"""SQLite store for activated mappings and their shadow comparisons.

ELLA's own file; never the source. A release is one approved mapping version moving through
draft, shadow, live and retired. What identifies it (the mapping text and its hash, who wrote,
reviewed and approved it) cannot be changed once written: triggers refuse the update, so that a
bug or a hand-edit cannot rewrite history. Only the state, the sampling rate and the activation
fields move. The pass criteria are fixed when shadow starts. Comparisons hold masked examples
only, never a source value.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterable
from pathlib import Path
from typing import Any

STATES = ("draft", "shadow", "live", "retired")
# What a release may move to. The same table is enforced by a trigger below.
ALLOWED: dict[str, tuple[str, ...]] = {
    "draft": ("shadow", "retired"),
    "shadow": ("live", "retired"),
    "live": ("retired",),
    "retired": (),
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS releases (
  release_id TEXT PRIMARY KEY, connector_id TEXT NOT NULL, version TEXT NOT NULL,
  content_hash TEXT NOT NULL, yaml TEXT NOT NULL, run_id TEXT NOT NULL,
  author TEXT NOT NULL, reviewers TEXT NOT NULL, approved_by TEXT NOT NULL, approved_at TEXT NOT NULL,
  created_by TEXT NOT NULL, created_at TEXT NOT NULL, shadow_skipped INTEGER NOT NULL DEFAULT 0,
  state TEXT NOT NULL,
  activated_by TEXT, activated_at TEXT, promoted_by TEXT, promoted_at TEXT,
  retired_by TEXT, retired_at TEXT, retire_reason TEXT,
  privilege_snapshot TEXT, privilege_at_promotion TEXT,
  settings TEXT, gates TEXT, reference_kind TEXT);
CREATE INDEX IF NOT EXISTS releases_by_connector ON releases (connector_id, state);
CREATE TABLE IF NOT EXISTS transitions (
  id INTEGER PRIMARY KEY AUTOINCREMENT, release_id TEXT NOT NULL, from_state TEXT, to_state TEXT NOT NULL,
  by TEXT NOT NULL, at TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', report_id TEXT);
CREATE TABLE IF NOT EXISTS comparisons (
  id INTEGER PRIMARY KEY AUTOINCREMENT, release_id TEXT NOT NULL, ask_run_id TEXT NOT NULL, ordinal INTEGER NOT NULL,
  at TEXT NOT NULL, label TEXT NOT NULL, entity TEXT NOT NULL, tool TEXT NOT NULL,
  outcome TEXT NOT NULL, kind TEXT NOT NULL DEFAULT '', reference_kind TEXT NOT NULL,
  ref_queries INTEGER NOT NULL, ref_rows INTEGER NOT NULL, ref_ms REAL NOT NULL,
  shadow_queries INTEGER NOT NULL, shadow_rows INTEGER NOT NULL, shadow_ms REAL NOT NULL,
  examples TEXT NOT NULL DEFAULT '[]');
CREATE INDEX IF NOT EXISTS comparisons_by_release ON comparisons (release_id, id);
CREATE TABLE IF NOT EXISTS counters (
  release_id TEXT NOT NULL, name TEXT NOT NULL, value INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (release_id, name));
CREATE TABLE IF NOT EXISTS reports (
  report_id TEXT PRIMARY KEY, release_id TEXT NOT NULL, at TEXT NOT NULL, by TEXT NOT NULL,
  body TEXT NOT NULL, sha256 TEXT NOT NULL);

CREATE TRIGGER IF NOT EXISTS releases_identity_is_fixed
BEFORE UPDATE OF release_id, connector_id, version, content_hash, yaml, run_id, author, reviewers,
  approved_by, approved_at, created_by, created_at, shadow_skipped ON releases
BEGIN SELECT RAISE(ABORT, 'a release is immutable: its mapping and its people cannot change'); END;

CREATE TRIGGER IF NOT EXISTS releases_state_moves_forward
BEFORE UPDATE OF state ON releases
WHEN NOT (
  OLD.state = NEW.state
  OR (OLD.state = 'draft' AND NEW.state IN ('shadow', 'retired'))
  OR (OLD.state = 'shadow' AND NEW.state IN ('live', 'retired'))
  OR (OLD.state = 'live' AND NEW.state = 'retired'))
BEGIN SELECT RAISE(ABORT, 'that state change is not allowed'); END;

CREATE TRIGGER IF NOT EXISTS releases_gates_are_fixed
BEFORE UPDATE OF gates ON releases WHEN OLD.gates IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'the pass criteria are fixed once shadow has started'); END;

CREATE TRIGGER IF NOT EXISTS releases_privilege_snapshot_is_written_once
BEFORE UPDATE OF privilege_snapshot ON releases WHEN OLD.privilege_snapshot IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'the privilege snapshot is written once'); END;

CREATE TRIGGER IF NOT EXISTS releases_are_kept
BEFORE DELETE ON releases BEGIN SELECT RAISE(ABORT, 'releases are kept'); END;

CREATE TRIGGER IF NOT EXISTS transitions_are_append_only_u
BEFORE UPDATE ON transitions BEGIN SELECT RAISE(ABORT, 'the history is append only'); END;
CREATE TRIGGER IF NOT EXISTS transitions_are_append_only_d
BEFORE DELETE ON transitions BEGIN SELECT RAISE(ABORT, 'the history is append only'); END;
CREATE TRIGGER IF NOT EXISTS reports_are_append_only_u
BEFORE UPDATE ON reports BEGIN SELECT RAISE(ABORT, 'a stored report is not edited'); END;
CREATE TRIGGER IF NOT EXISTS reports_are_append_only_d
BEFORE DELETE ON reports BEGIN SELECT RAISE(ABORT, 'a stored report is not edited'); END;
"""

_JSON = ("reviewers", "privilege_snapshot", "privilege_at_promotion", "settings", "gates")
_MUTABLE = {
    "state",
    "activated_by",
    "activated_at",
    "promoted_by",
    "promoted_at",
    "retired_by",
    "retired_at",
    "retire_reason",
    "privilege_snapshot",
    "privilege_at_promotion",
    "settings",
    "gates",
    "reference_kind",
}


class ShadowStore:
    def __init__(self, path: str | Path) -> None:
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._db.executescript(_SCHEMA)

    # ---- releases ------------------------------------------------------------------------
    def add_release(self, row: dict[str, Any]) -> None:
        cols = (
            "release_id", "connector_id", "version", "content_hash", "yaml", "run_id", "author",
            "reviewers", "approved_by", "approved_at", "created_by", "created_at", "shadow_skipped",
            "state",
        )  # fmt: skip
        vals = [json.dumps(row[c]) if c == "reviewers" else row[c] for c in cols]
        with self._lock:
            self._db.execute(
                f"INSERT INTO releases ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",  # noqa: S608
                vals,
            )

    def update_release(self, release_id: str, **cols: Any) -> None:
        if not set(cols) <= _MUTABLE:
            raise ValueError("unknown release column")
        sets = ", ".join(f"{k}=?" for k in cols)
        vals = [json.dumps(v) if k in _JSON and v is not None else v for k, v in cols.items()]
        with self._lock:
            self._db.execute(f"UPDATE releases SET {sets} WHERE release_id=?", (*vals, release_id))  # noqa: S608

    def release(self, release_id: str) -> dict[str, Any] | None:
        with self._lock:
            r = self._db.execute(
                "SELECT * FROM releases WHERE release_id=?", (release_id,)
            ).fetchone()
        return self._rel(r) if r else None

    def releases(
        self, connector_id: str | None = None, states: Iterable[str] | None = None
    ) -> list[dict[str, Any]]:
        q, args = "SELECT * FROM releases", []
        where = []
        if connector_id:
            where.append("connector_id=?")
            args.append(connector_id)
        if states:
            st = list(states)
            where.append(f"state IN ({', '.join('?' * len(st))})")
            args += st
        if where:
            q += " WHERE " + " AND ".join(where)
        with self._lock:
            rows = self._db.execute(q + " ORDER BY created_at DESC, release_id", args).fetchall()
        return [self._rel(r) for r in rows]

    @staticmethod
    def _rel(r: sqlite3.Row) -> dict[str, Any]:
        d = dict(r)
        for k in _JSON:
            d[k] = json.loads(d[k]) if d.get(k) else None
        d["shadow_skipped"] = bool(d["shadow_skipped"])
        return d

    # ---- history -------------------------------------------------------------------------
    def add_transition(
        self,
        release_id: str,
        from_state: str | None,
        to_state: str,
        by: str,
        at: str,
        note: str = "",
        report_id: str | None = None,
    ) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO transitions (release_id, from_state, to_state, by, at, note, report_id)"
                " VALUES (?,?,?,?,?,?,?)",
                (release_id, from_state, to_state, by, at, note, report_id),
            )

    def transitions(self, release_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT from_state, to_state, by, at, note, report_id FROM transitions"
                " WHERE release_id=? ORDER BY id",
                (release_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    # ---- comparisons and counters --------------------------------------------------------
    def add_comparison(self, release_id: str, c: dict[str, Any]) -> None:
        cols = (
            "ask_run_id", "ordinal", "at", "label", "entity", "tool", "outcome", "kind",
            "reference_kind", "ref_queries", "ref_rows", "ref_ms", "shadow_queries", "shadow_rows",
            "shadow_ms",
        )  # fmt: skip
        with self._lock:
            self._db.execute(
                f"INSERT INTO comparisons (release_id, examples, {', '.join(cols)})"  # noqa: S608
                f" VALUES (?, ?, {', '.join('?' * len(cols))})",
                (release_id, json.dumps(c.get("examples", [])), *[c[k] for k in cols]),
            )

    def comparisons(
        self, release_id: str, *, outcome: str | None = None, limit: int = 100, offset: int = 0
    ) -> list[dict[str, Any]]:
        q, args = "SELECT * FROM comparisons WHERE release_id=?", [release_id]
        if outcome:
            q += " AND outcome=?"
            args.append(outcome)
        with self._lock:
            rows = self._db.execute(
                q + " ORDER BY id DESC LIMIT ? OFFSET ?", [*args, limit, offset]
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["examples"] = json.loads(d["examples"])
            out.append(d)
        return out

    def all_comparisons(self, release_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM comparisons WHERE release_id=? ORDER BY id", (release_id,)
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["examples"] = json.loads(d["examples"])
            out.append(d)
        return out

    def bump(self, release_id: str, name: str, by: int = 1) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO counters (release_id, name, value) VALUES (?,?,?)"
                " ON CONFLICT(release_id, name) DO UPDATE SET value = value + excluded.value",
                (release_id, name, by),
            )

    def counters(self, release_id: str) -> dict[str, int]:
        with self._lock:
            rows = self._db.execute(
                "SELECT name, value FROM counters WHERE release_id=?", (release_id,)
            ).fetchall()
        return {r["name"]: int(r["value"]) for r in rows}

    # ---- stored reports ------------------------------------------------------------------
    def add_report(
        self, report_id: str, release_id: str, at: str, by: str, body: str, sha: str
    ) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO reports (report_id, release_id, at, by, body, sha256) VALUES (?,?,?,?,?,?)",
                (report_id, release_id, at, by, body, sha),
            )

    def reports(self, release_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT report_id, at, by, body, sha256 FROM reports WHERE release_id=? ORDER BY at, report_id",
                (release_id,),
            ).fetchall()
        return [{**dict(r), "body": json.loads(r["body"])} for r in rows]

    def report(self, report_id: str) -> dict[str, Any] | None:
        with self._lock:
            r = self._db.execute("SELECT * FROM reports WHERE report_id=?", (report_id,)).fetchone()
        return {**dict(r), "body": json.loads(r["body"])} if r else None
