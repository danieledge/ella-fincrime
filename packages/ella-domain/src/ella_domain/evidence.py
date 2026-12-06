"""Evidence items and the store port.

An evidence item is the immutable record of one tool result: what was asked, what came
back (as a content hash) and where the snapshot is kept. Claims cite evidence ids.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Protocol

from .hashing import hash_json


@dataclass(frozen=True)
class EvidenceItem:
    evidence_id: str
    run_id: str
    tool: str
    verb: str
    connector_id: str
    args: dict[str, Any]
    args_hash: str
    content_hash: str
    row_count: int
    truncated: bool
    classification: str = "internal"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def make_evidence_id(run_id: str, tool: str, args_hash: str, content_hash: str) -> str:
    """Deterministic, so the same call over the same data in the same run gives the same id."""
    return "EV-" + hash_json([run_id, tool, args_hash, content_hash])[:16]


class EvidenceStore(Protocol):
    def put(self, item: EvidenceItem, snapshot: list[dict[str, Any]]) -> None: ...
    def get(self, evidence_id: str) -> EvidenceItem | None: ...
    def snapshot(self, evidence_id: str) -> list[dict[str, Any]]: ...
    def find(self, run_id: str, tool: str, args_hash: str) -> EvidenceItem | None: ...
    def verify(self, evidence_id: str) -> bool:
        """True if the stored snapshot still matches the stored content hash."""
        ...


@dataclass
class EvidenceRef:
    """What graph state carries about an item: no rows."""

    evidence_id: str
    tool: str
    content_hash: str
    row_count: int
    extra: dict[str, Any] = field(default_factory=dict)
