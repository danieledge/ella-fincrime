"""Persistent store for write-access acknowledgements. One current row per connector.

History is not kept here: each acknowledgement is also written to the audit log, which is
the record of who acknowledged what and why.
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

from ella_connector_sdk import Acknowledgement


class SqliteAckStore:
    def __init__(self, path: str | Path) -> None:
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS acks (connector_id TEXT PRIMARY KEY, body TEXT NOT NULL)"
        )

    def get(self, connector_id: str) -> Acknowledgement | None:
        with self._lock:
            row = self._db.execute(
                "SELECT body FROM acks WHERE connector_id = ?", (connector_id,)
            ).fetchone()
        return Acknowledgement.model_validate_json(row[0]) if row else None

    def put(self, ack: Acknowledgement) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO acks VALUES (?, ?) "
                "ON CONFLICT(connector_id) DO UPDATE SET body = excluded.body",
                (ack.connector_id, ack.model_dump_json()),
            )

    def delete(self, connector_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM acks WHERE connector_id = ?", (connector_id,))
