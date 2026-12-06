"""Evidence ledger on SQLite. Rows are immutable: triggers reject UPDATE and DELETE."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from ella_domain import EvidenceItem, canonical_json, hash_json

_SCHEMA = """
CREATE TABLE IF NOT EXISTS evidence (
    evidence_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    tool TEXT NOT NULL,
    verb TEXT NOT NULL,
    connector_id TEXT NOT NULL,
    args TEXT NOT NULL,
    args_hash TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    row_count INTEGER NOT NULL,
    truncated INTEGER NOT NULL,
    classification TEXT NOT NULL,
    snapshot TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS evidence_lookup ON evidence (run_id, tool, args_hash);
CREATE TRIGGER IF NOT EXISTS evidence_no_update BEFORE UPDATE ON evidence
BEGIN SELECT RAISE(ABORT, 'evidence is immutable'); END;
CREATE TRIGGER IF NOT EXISTS evidence_no_delete BEFORE DELETE ON evidence
BEGIN SELECT RAISE(ABORT, 'evidence is immutable'); END;
"""

_COLS = (
    "evidence_id, run_id, tool, verb, connector_id, args, args_hash, content_hash, "
    "row_count, truncated, classification"
)


_BY_ID = f"SELECT {_COLS} FROM evidence WHERE evidence_id = ?"  # noqa: S608
_BY_CALL = f"SELECT {_COLS} FROM evidence WHERE run_id=? AND tool=? AND args_hash=? LIMIT 1"  # noqa: S608
_INSERT = f"INSERT OR IGNORE INTO evidence ({_COLS}, snapshot) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)"  # noqa: S608


def _item(r: tuple[Any, ...]) -> EvidenceItem:
    return EvidenceItem(
        evidence_id=r[0],
        run_id=r[1],
        tool=r[2],
        verb=r[3],
        connector_id=r[4],
        args=json.loads(r[5]),
        args_hash=r[6],
        content_hash=r[7],
        row_count=r[8],
        truncated=bool(r[9]),
        classification=r[10],
    )


class SqliteEvidenceLedger:
    """Implements the `EvidenceStore` port."""

    def __init__(self, path: str | Path) -> None:
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.executescript(_SCHEMA)

    def put(self, item: EvidenceItem, snapshot: list[dict[str, Any]]) -> None:
        # Same id means same run, tool, args and content hash, so a repeat insert is a no-op.
        with self._lock:
            self._db.execute(
                _INSERT,
                (
                    item.evidence_id,
                    item.run_id,
                    item.tool,
                    item.verb,
                    item.connector_id,
                    canonical_json(item.args),
                    item.args_hash,
                    item.content_hash,
                    item.row_count,
                    int(item.truncated),
                    item.classification,
                    canonical_json(snapshot),
                ),
            )

    def get(self, evidence_id: str) -> EvidenceItem | None:
        with self._lock:
            r = self._db.execute(
                _BY_ID,
                (evidence_id,),
            ).fetchone()
        return _item(r) if r else None

    def snapshot(self, evidence_id: str) -> list[dict[str, Any]]:
        with self._lock:
            r = self._db.execute(
                "SELECT snapshot FROM evidence WHERE evidence_id = ?", (evidence_id,)
            ).fetchone()
        if r is None:
            raise KeyError(evidence_id)
        rows: list[dict[str, Any]] = json.loads(r[0])
        return rows

    def find(self, run_id: str, tool: str, args_hash: str) -> EvidenceItem | None:
        with self._lock:
            r = self._db.execute(
                _BY_CALL,
                (run_id, tool, args_hash),
            ).fetchone()
        return _item(r) if r else None

    def verify(self, evidence_id: str) -> bool:
        item = self.get(evidence_id)
        if item is None:
            return False
        return hash_json(self.snapshot(evidence_id)) == item.content_hash

    def close(self) -> None:
        self._db.close()
