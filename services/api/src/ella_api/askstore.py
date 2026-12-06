"""Ask run store. Append-only: each run is a list of segments, one per answer or user response."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ella_domain import canonical_json, sha256_hex

_SCHEMA = """
CREATE TABLE IF NOT EXISTS ask_segments (
    run_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    owner TEXT NOT NULL,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL,
    inputs TEXT NOT NULL,
    output TEXT NOT NULL,
    output_sha256 TEXT NOT NULL,
    events TEXT NOT NULL,
    PRIMARY KEY (run_id, seq)
);
CREATE TRIGGER IF NOT EXISTS ask_no_update BEFORE UPDATE ON ask_segments
BEGIN SELECT RAISE(ABORT, 'ask runs are immutable'); END;
CREATE TRIGGER IF NOT EXISTS ask_no_delete BEFORE DELETE ON ask_segments
BEGIN SELECT RAISE(ABORT, 'ask runs are immutable'); END;
"""


class AskStore:
    def __init__(self, path: str | Path) -> None:
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.executescript(_SCHEMA)

    def add(
        self,
        run_id: str,
        owner: str,
        inputs: dict[str, Any],
        output: dict[str, Any],
        events: list[dict[str, Any]],
    ) -> dict[str, Any]:
        text = canonical_json(output)
        with self._lock:
            seq = self._db.execute(
                "SELECT COALESCE(MAX(seq), -1) + 1 FROM ask_segments WHERE run_id=?", (run_id,)
            ).fetchone()[0]
            self._db.execute(
                "INSERT INTO ask_segments VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    run_id, seq, owner, datetime.now(UTC).isoformat(timespec="seconds"),
                    output["status"], canonical_json(inputs), text, sha256_hex(text),
                    json.dumps(events),
                ),
            )  # fmt: skip
        return {"seq": seq, "output_sha256": sha256_hex(text)}

    def latest(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            r = self._db.execute(
                "SELECT seq, owner, created_at, status, inputs, output, output_sha256 "
                "FROM ask_segments WHERE run_id=? ORDER BY seq DESC LIMIT 1",
                (run_id,),
            ).fetchone()
            ev = self._db.execute(
                "SELECT events FROM ask_segments WHERE run_id=? ORDER BY seq", (run_id,)
            ).fetchall()
        if r is None:
            return None
        return {
            "run_id": run_id, "seq": r[0], "owner": r[1], "created_at": r[2], "status": r[3],
            "inputs": json.loads(r[4]), "output_text": r[5], "output": json.loads(r[5]),
            "output_sha256": r[6], "events": [e for (blob,) in ev for e in json.loads(blob)],
        }  # fmt: skip

    def counts(self) -> dict[str, int]:
        """Runs by their latest status. A run that paused for a question and finished later counts once."""
        with self._lock:
            rows = self._db.execute(
                "SELECT s.status, COUNT(*) FROM ask_segments s WHERE s.seq = "
                "(SELECT MAX(seq) FROM ask_segments WHERE run_id = s.run_id) GROUP BY s.status"
            ).fetchall()
        return {str(k): int(v) for k, v in rows}
