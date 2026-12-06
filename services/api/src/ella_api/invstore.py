"""Investigation boards and notebooks, kept in ELLA's own SQLite file.

An investigation holds pinned items (an evidence record or a view spec) in an order the analyst
chooses, and annotations in the analyst's own words. Nothing here writes to a source system or
to a case manager. Annotations are append-only, like the rest of what a person says to ELLA.
Items can be removed and reordered, because the board is a working surface and not a record of
what was decided; the audit log keeps who did what.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_SCHEMA = """
CREATE TABLE IF NOT EXISTS investigations (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, alert_id TEXT, owner TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS inv_items (
    item_id INTEGER PRIMARY KEY AUTOINCREMENT, inv_id TEXT NOT NULL, kind TEXT NOT NULL,
    position INTEGER NOT NULL, title TEXT NOT NULL, evidence_id TEXT, spec TEXT,
    tool TEXT, row_count INTEGER, content_hash TEXT, source TEXT NOT NULL,
    added_by TEXT NOT NULL, added_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS inv_annotations (
    annotation_id INTEGER PRIMARY KEY AUTOINCREMENT, inv_id TEXT NOT NULL, item_id INTEGER,
    author TEXT NOT NULL, initials TEXT NOT NULL, text TEXT NOT NULL, at TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS inv_annotations_no_update BEFORE UPDATE ON inv_annotations
BEGIN SELECT RAISE(ABORT, 'annotations are append-only'); END;
CREATE TRIGGER IF NOT EXISTS inv_annotations_no_delete BEFORE DELETE ON inv_annotations
BEGIN SELECT RAISE(ABORT, 'annotations are append-only'); END;
"""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def initials_of(subject: str) -> str:
    """Two capital letters from a subject such as `ann.analyst@firm` or `ann`."""
    local = subject.split("@", 1)[0]
    parts = [p for p in re.split(r"[^A-Za-z0-9]+", local) if p]
    if len(parts) >= 2:
        return (parts[0][0] + parts[1][0]).upper()
    return (parts[0][:2] if parts else "??").upper()


class InvestigationStore:
    def __init__(self, path: str | Path) -> None:
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.executescript(_SCHEMA)

    # ---- investigations -------------------------------------------------------------------
    def create(self, owner: str, title: str, alert_id: str | None) -> dict[str, Any]:
        iid = "INV-" + uuid.uuid4().hex[:10]
        with self._lock:
            self._db.execute(
                "INSERT INTO investigations VALUES (?,?,?,?,?)",
                (iid, title, alert_id, owner, _now()),
            )
        return self.header(iid) or {}

    def header(self, inv_id: str) -> dict[str, Any] | None:
        with self._lock:
            r = self._db.execute(
                "SELECT id, title, alert_id, owner, created_at FROM investigations WHERE id=?",
                (inv_id,),
            ).fetchone()
        if r is None:
            return None
        return {"investigation_id": r[0], "title": r[1], "alert_id": r[2], "owner": r[3],
                "created_at": r[4]}  # fmt: skip

    def for_alert(self, owner: str, alert_id: str) -> str | None:
        with self._lock:
            r = self._db.execute(
                "SELECT id FROM investigations WHERE owner=? AND alert_id=? ORDER BY rowid LIMIT 1",
                (owner, alert_id),
            ).fetchone()
        return str(r[0]) if r else None

    def summaries(self, owner: str | None) -> list[dict[str, Any]]:
        sql = (
            "SELECT i.id, i.title, i.alert_id, i.created_at, "
            "(SELECT COUNT(*) FROM inv_items x WHERE x.inv_id=i.id), "
            "(SELECT COUNT(*) FROM inv_annotations a WHERE a.inv_id=i.id) FROM investigations i"
        )
        args: tuple[Any, ...] = ()
        if owner is not None:
            sql += " WHERE i.owner=?"
            args = (owner,)
        with self._lock:
            rows = self._db.execute(sql + " ORDER BY i.rowid DESC", args).fetchall()
        return [
            {"investigation_id": r[0], "title": r[1], "alert_id": r[2], "created_at": r[3],
             "items": r[4], "annotations": r[5]}
            for r in rows
        ]  # fmt: skip

    # ---- items ------------------------------------------------------------------------------
    def add_item(
        self, inv_id: str, by: str, *, kind: str, title: str, source: str,
        evidence_id: str | None = None, spec: dict[str, Any] | None = None,
        tool: str | None = None, row_count: int | None = None, content_hash: str | None = None,
    ) -> dict[str, Any] | None:  # fmt: skip
        """None when the same evidence record or view is already on the board."""
        spec_text = json.dumps(spec, sort_keys=True) if spec is not None else None
        with self._lock:
            dup = self._db.execute(
                "SELECT 1 FROM inv_items WHERE inv_id=? AND kind=? AND "
                "COALESCE(evidence_id,'')=COALESCE(?,'') AND COALESCE(spec,'')=COALESCE(?,'')",
                (inv_id, kind, evidence_id, spec_text),
            ).fetchone()
            if dup:
                return None
            pos = self._db.execute(
                "SELECT COALESCE(MAX(position), 0) + 1 FROM inv_items WHERE inv_id=?", (inv_id,)
            ).fetchone()[0]
            cur = self._db.execute(
                "INSERT INTO inv_items (inv_id, kind, position, title, evidence_id, spec, tool, "
                "row_count, content_hash, source, added_by, added_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (inv_id, kind, pos, title, evidence_id, spec_text, tool, row_count, content_hash,
                 source, by, _now()),
            )  # fmt: skip
            item_id = cur.lastrowid
        return self.item(inv_id, int(item_id or 0))

    def item(self, inv_id: str, item_id: int) -> dict[str, Any] | None:
        return next((i for i in self.items(inv_id) if i["item_id"] == item_id), None)

    def items(self, inv_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT item_id, kind, position, title, evidence_id, spec, tool, row_count, "
                "content_hash, source, added_by, added_at FROM inv_items WHERE inv_id=? "
                "ORDER BY position, item_id",
                (inv_id,),
            ).fetchall()
        return [
            {"item_id": r[0], "kind": r[1], "position": n, "title": r[3], "evidence_id": r[4],
             "spec": json.loads(r[5]) if r[5] else None, "tool": r[6], "row_count": r[7],
             "content_hash": r[8], "source": r[9], "added_by": r[10], "added_at": r[11]}
            for n, r in enumerate(rows, start=1)
        ]  # fmt: skip

    def remove_item(self, inv_id: str, item_id: int) -> bool:
        with self._lock:
            cur = self._db.execute(
                "DELETE FROM inv_items WHERE inv_id=? AND item_id=?", (inv_id, item_id)
            )
            return cur.rowcount > 0

    def move(self, inv_id: str, item_id: int, direction: str) -> bool:
        """Swap with the neighbour. False when the item is not there or is already at the end."""
        items = self.items(inv_id)
        ids = [i["item_id"] for i in items]
        if item_id not in ids:
            return False
        at = ids.index(item_id)
        to = at - 1 if direction == "up" else at + 1
        if to < 0 or to >= len(ids):
            return False
        ids[at], ids[to] = ids[to], ids[at]
        with self._lock:
            self._db.execute("BEGIN")
            try:
                for n, i in enumerate(ids, start=1):
                    self._db.execute(
                        "UPDATE inv_items SET position=? WHERE inv_id=? AND item_id=?",
                        (n, inv_id, i),
                    )
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        return True

    # ---- annotations ------------------------------------------------------------------------
    def annotate(self, inv_id: str, author: str, text: str, item_id: int | None) -> dict[str, Any]:
        at = _now()
        ini = initials_of(author)
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO inv_annotations (inv_id, item_id, author, initials, text, at) "
                "VALUES (?,?,?,?,?,?)",
                (inv_id, item_id, author, ini, text, at),
            )
        return {"annotation_id": int(cur.lastrowid or 0), "item_id": item_id, "author": author,
                "initials": ini, "text": text, "at": at}  # fmt: skip

    def annotations(self, inv_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT annotation_id, item_id, author, initials, text, at FROM inv_annotations "
                "WHERE inv_id=? ORDER BY annotation_id",
                (inv_id,),
            ).fetchall()
        return [
            {"annotation_id": r[0], "item_id": r[1], "author": r[2], "initials": r[3],
             "text": r[4], "at": r[5]}
            for r in rows
        ]  # fmt: skip
