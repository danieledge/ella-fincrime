"""Hash-chained audit log on SQLite.

Each row stores the hash of the row before it and its own hash over a canonical
serialisation, so an edited, removed or reordered row breaks the chain. Triggers reject
UPDATE and DELETE, but the verifier does not rely on them: someone who can drop a trigger
can still be caught by the chain, as long as the head hash was anchored somewhere else.

Not done in this slice: signed checkpoints and external anchoring. `head()` returns what
would be anchored.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ella_domain import canonical_json, sha256_hex

GENESIS = "0" * 64

_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_event (
    seq INTEGER PRIMARY KEY,
    ts TEXT NOT NULL,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    hash TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_event
BEGIN SELECT RAISE(ABORT, 'audit_event is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_event
BEGIN SELECT RAISE(ABORT, 'audit_event is append-only'); END;
"""


@dataclass(frozen=True)
class VerifyResult:
    ok: bool
    checked: int
    first_bad_seq: int | None = None
    reason: str = ""


def _digest(seq: int, ts: str, kind: str, payload: str, prev_hash: str) -> str:
    return sha256_hex(
        canonical_json({"seq": seq, "ts": ts, "kind": kind, "payload": payload, "prev": prev_hash})
    )


def _utcnow() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


class AuditLog:
    """Implements the `AuditSink` port. Raises if an event cannot be persisted."""

    def __init__(self, path: str | Path, clock: Callable[[], str] = _utcnow) -> None:
        self._path = str(path)
        self._clock = clock
        self._lock = threading.Lock()
        self._db = sqlite3.connect(self._path, check_same_thread=False, isolation_level=None)
        self._db.executescript(_SCHEMA)

    def record(self, kind: str, payload: dict[str, Any]) -> int:
        body = canonical_json(payload)
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._db.execute(
                    "SELECT seq, hash FROM audit_event ORDER BY seq DESC LIMIT 1"
                ).fetchone()
                seq, prev = (row[0] + 1, row[1]) if row else (1, GENESIS)
                ts = self._clock()
                self._db.execute(
                    "INSERT INTO audit_event (seq, ts, kind, payload, prev_hash, hash) VALUES (?,?,?,?,?,?)",
                    (seq, ts, kind, body, prev, _digest(seq, ts, kind, body, prev)),
                )
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
        return seq

    def head(self) -> tuple[int, str]:
        """Sequence number and hash of the last event. This is what an external anchor would store."""
        with self._lock:
            row = self._db.execute(
                "SELECT seq, hash FROM audit_event ORDER BY seq DESC LIMIT 1"
            ).fetchone()
        return (row[0], row[1]) if row else (0, GENESIS)

    def events(self, kind: str | None = None) -> list[dict[str, Any]]:
        import json

        with self._lock:
            if kind is None:
                rows = self._db.execute(
                    "SELECT seq, ts, kind, payload FROM audit_event ORDER BY seq"
                ).fetchall()
            else:
                rows = self._db.execute(
                    "SELECT seq, ts, kind, payload FROM audit_event WHERE kind = ? ORDER BY seq",
                    (kind,),
                ).fetchall()
        return [{"seq": r[0], "ts": r[1], "kind": r[2], "payload": json.loads(r[3])} for r in rows]

    def verify(self, expected_head: tuple[int, str] | None = None) -> VerifyResult:
        with self._lock:
            rows = self._db.execute(
                "SELECT seq, ts, kind, payload, prev_hash, hash FROM audit_event ORDER BY seq"
            ).fetchall()
        prev = GENESIS
        expect_seq = 1
        for seq, ts, kind, payload, prev_hash, h in rows:
            if seq != expect_seq:
                return VerifyResult(False, expect_seq - 1, expect_seq, "gap or reorder in sequence")
            if prev_hash != prev:
                return VerifyResult(
                    False, expect_seq - 1, seq, "prev_hash does not match previous row"
                )
            if _digest(seq, ts, kind, payload, prev_hash) != h:
                return VerifyResult(
                    False, expect_seq - 1, seq, "row content does not match its hash"
                )
            prev = h
            expect_seq += 1
        if expected_head is not None:
            seq_n, hash_n = expected_head
            last = (len(rows), prev if rows else GENESIS)
            if last != (seq_n, hash_n):
                return VerifyResult(
                    False,
                    len(rows),
                    None,
                    "head differs from the anchored head (truncated or rewritten)",
                )
        return VerifyResult(True, len(rows))

    def close(self) -> None:
        self._db.close()
