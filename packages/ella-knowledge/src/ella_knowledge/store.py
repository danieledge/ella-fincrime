"""SQLite store for runs, items, conflicts, batches and the redacted copies of what was read.

The store holds the redacted text of every file that was read (so a citation can open the lines
it cites), never the original bytes and never a secret value. Each run records a retention
marker; the sweep for files no item cites is a separate job and is not part of this slice.
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Any

from .model import Batch, Conflict, Item, Run

_SCHEMA = """
CREATE TABLE IF NOT EXISTS kb_runs (id TEXT PRIMARY KEY, source TEXT NOT NULL, created_by TEXT NOT NULL,
  created_at TEXT NOT NULL, status TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS kb_items (id TEXT PRIMARY KEY, run_id TEXT NOT NULL, type TEXT NOT NULL,
  tier TEXT NOT NULL, state TEXT NOT NULL, key TEXT NOT NULL, body TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS kb_items_run ON kb_items (run_id, type, tier, state);
CREATE TABLE IF NOT EXISTS kb_conflicts (id TEXT PRIMARY KEY, run_id TEXT NOT NULL, status TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS kb_batches (id TEXT PRIMARY KEY, run_id TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS kb_artefacts (run_id TEXT NOT NULL, path TEXT NOT NULL, sha256 TEXT NOT NULL,
  kind TEXT NOT NULL, size INTEGER NOT NULL, text TEXT NOT NULL, page_starts TEXT NOT NULL,
  PRIMARY KEY (run_id, path));
CREATE TABLE IF NOT EXISTS kb_findings (run_id TEXT NOT NULL, path TEXT NOT NULL, line INTEGER NOT NULL,
  rule TEXT NOT NULL, digest TEXT NOT NULL, source TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS kb_decisions (seq INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL,
  run_id TEXT NOT NULL, item_id TEXT, action TEXT NOT NULL, actor TEXT NOT NULL, detail TEXT NOT NULL);
"""


class KnowledgeStore:
    def __init__(self, path: str | Path) -> None:
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.executescript(_SCHEMA)

    # ---- runs -----------------------------------------------------------------------------
    def put_run(self, r: Run) -> None:
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO kb_runs VALUES (?,?,?,?,?,?)",
                (r.id, r.source, r.created_by, r.created_at, r.status, r.model_dump_json()),
            )

    def run(self, run_id: str) -> Run | None:
        with self._lock:
            row = self._db.execute("SELECT body FROM kb_runs WHERE id=?", (run_id,)).fetchone()
        return Run.model_validate_json(row[0]) if row else None

    def runs(self, *, created_by: str | None = None, source: str | None = None) -> list[Run]:
        q, args = "SELECT body FROM kb_runs WHERE 1=1", []
        if created_by:
            q += " AND created_by=?"
            args.append(created_by)
        if source:
            q += " AND source=?"
            args.append(source)
        with self._lock:
            rows = self._db.execute(q + " ORDER BY created_at DESC, id", args).fetchall()
        return [Run.model_validate_json(r[0]) for r in rows]

    # ---- items ----------------------------------------------------------------------------
    def put_item(self, i: Item) -> None:
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO kb_items VALUES (?,?,?,?,?,?,?)",
                (i.id, i.run_id, i.type, i.tier, i.state, i.key, i.model_dump_json()),
            )

    def item(self, item_id: str) -> Item | None:
        with self._lock:
            row = self._db.execute("SELECT body FROM kb_items WHERE id=?", (item_id,)).fetchone()
        return Item.model_validate_json(row[0]) if row else None

    def items(
        self,
        run_id: str,
        *,
        type: str | None = None,
        tier: str | None = None,
        state: str | None = None,
    ) -> list[Item]:
        q, args = "SELECT body FROM kb_items WHERE run_id=?", [run_id]
        for col, v in (("type", type), ("tier", tier), ("state", state)):
            if v:
                q += f" AND {col}=?"
                args.append(v)
        with self._lock:
            rows = self._db.execute(q + " ORDER BY id", args).fetchall()
        return [Item.model_validate_json(r[0]) for r in rows]

    # ---- conflicts and batches --------------------------------------------------------------
    def put_conflict(self, c: Conflict) -> None:
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO kb_conflicts VALUES (?,?,?,?)",
                (c.id, c.run_id, c.status, c.model_dump_json()),
            )

    def conflict(self, cid: str) -> Conflict | None:
        with self._lock:
            row = self._db.execute("SELECT body FROM kb_conflicts WHERE id=?", (cid,)).fetchone()
        return Conflict.model_validate_json(row[0]) if row else None

    def conflicts(self, run_id: str, status: str | None = None) -> list[Conflict]:
        q, args = "SELECT body FROM kb_conflicts WHERE run_id=?", [run_id]
        if status:
            q += " AND status=?"
            args.append(status)
        with self._lock:
            rows = self._db.execute(q + " ORDER BY id", args).fetchall()
        return [Conflict.model_validate_json(r[0]) for r in rows]

    def put_batch(self, b: Batch) -> None:
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO kb_batches VALUES (?,?,?)",
                (b.id, b.run_id, b.model_dump_json()),
            )

    def batch(self, bid: str) -> Batch | None:
        with self._lock:
            row = self._db.execute("SELECT body FROM kb_batches WHERE id=?", (bid,)).fetchone()
        return Batch.model_validate_json(row[0]) if row else None

    def batches(self, run_id: str) -> list[Batch]:
        with self._lock:
            rows = self._db.execute(
                "SELECT body FROM kb_batches WHERE run_id=? ORDER BY id", (run_id,)
            ).fetchall()
        return [Batch.model_validate_json(r[0]) for r in rows]

    # ---- artefacts, findings, decisions ------------------------------------------------------
    def put_artefact(
        self,
        run_id: str,
        path: str,
        sha256: str,
        kind: str,
        size: int,
        text: str,
        page_starts: list[int],
    ) -> None:
        import json

        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO kb_artefacts VALUES (?,?,?,?,?,?,?)",
                (run_id, path, sha256, kind, size, text, json.dumps(page_starts)),
            )

    def artefacts(self, run_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT path, sha256, kind, size FROM kb_artefacts WHERE run_id=? ORDER BY path",
                (run_id,),
            ).fetchall()
        return [{"path": r[0], "sha256": r[1], "kind": r[2], "size": r[3]} for r in rows]

    def artefact_text(self, run_id: str, path: str) -> str | None:
        with self._lock:
            row = self._db.execute(
                "SELECT text FROM kb_artefacts WHERE run_id=? AND path=?", (run_id, path)
            ).fetchone()
        return str(row[0]) if row else None

    def put_findings(self, run_id: str, rows: list[tuple[str, int, str, str, str]]) -> None:
        with self._lock:
            self._db.executemany(
                "INSERT INTO kb_findings VALUES (?,?,?,?,?,?)", [(run_id, *r) for r in rows]
            )

    def findings(self, run_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT path, line, rule, digest, source FROM kb_findings WHERE run_id=? ORDER BY path, line",
                (run_id,),
            ).fetchall()
        return [
            {"path": r[0], "line": r[1], "rule": r[2], "digest": r[3], "source": r[4]} for r in rows
        ]

    def log(
        self, run_id: str, item_id: str | None, action: str, actor: str, detail: str, ts: str
    ) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO kb_decisions (ts, run_id, item_id, action, actor, detail) VALUES (?,?,?,?,?,?)",
                (ts, run_id, item_id, action, actor, detail),
            )

    def decisions(self, run_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT ts, item_id, action, actor, detail FROM kb_decisions WHERE run_id=? ORDER BY seq",
                (run_id,),
            ).fetchall()
        return [
            {"ts": r[0], "item_id": r[1], "action": r[2], "actor": r[3], "detail": r[4]}
            for r in rows
        ]
