"""Audit sink port. The hash-chained implementation lives in ella-audit."""

from __future__ import annotations

from typing import Any, Protocol


class AuditSink(Protocol):
    def record(self, kind: str, payload: dict[str, Any]) -> int:
        """Append one event and return its sequence number. Must raise if it cannot persist."""
        ...


class MemoryAudit:
    """Keeps events in a list. For tests and for code that has no log configured."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def record(self, kind: str, payload: dict[str, Any]) -> int:
        self.events.append((kind, dict(payload)))
        return len(self.events)

    def kinds(self) -> list[str]:
        return [k for k, _ in self.events]
