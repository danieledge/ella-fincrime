"""The run record: everything needed to re-run each query and to see what the model saw.

All text in a record is already masked: model-written statements are scrubbed before they are
stored, and `model_saw` is the exact string the model received, which was masked and scanned
before it was sent. Raw rows are not in the record. They live in the handle store under the
owner's authorisation. `content_hash` is a hash of the raw rows, so a replay can tell whether
the source answered the same way without the record holding the data.
"""

from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class QueryRecord:
    id: str
    step: int
    source: str
    kind: str  # sql | search
    text: str  # what the model wrote, scrubbed
    executed: str  # what was sent: regenerated from the validated parse tree
    fingerprint: str
    row_count: int
    truncated: bool
    handle: str
    content_hash: str
    estimate: int | None
    suppressed_groups: int = 0
    tokens_resolved: int = 0
    duration_s: float = 0.0
    basis: str = "exploratory"


@dataclass
class StepRecord:
    seq: int
    tool: str
    args: dict[str, Any]  # scrubbed
    status: str  # ok | refused | error | budget
    code: str = ""  # refusal or error code
    summary: str = ""
    model_saw: str = ""
    handle: str = ""
    flags: list[str] = field(default_factory=list)


@dataclass
class FindingRecord:
    id: str
    title: str
    statement: str
    confidence: str
    handles: list[str]
    queries: list[str]
    caveats: list[str]
    basis: str
    flags: list[str]
    step: int
    concept_draft: dict[str, Any] | None = None
    figures: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class NoteRecord:
    id: str
    kind: str  # note | hypothesis | dead_end | plan | assumption
    text: str
    status: str = "open"  # open | confirmed | rejected
    step: int = 0


@dataclass
class RunRecord:
    run_id: str
    subject: str
    mode: str
    task: str
    prompt_version: str
    model_id: str = ""
    started_at: str = field(default_factory=now_iso)
    finished_at: str = ""
    status: str = "running"
    status_detail: str = ""
    steps: list[StepRecord] = field(default_factory=list)
    queries: list[QueryRecord] = field(default_factory=list)
    findings: list[FindingRecord] = field(default_factory=list)
    notes: list[NoteRecord] = field(default_factory=list)
    views: list[dict[str, Any]] = field(default_factory=list)
    handles: list[str] = field(default_factory=list)
    children: list[str] = field(default_factory=list)
    parent: str = ""
    usage: dict[str, float] = field(default_factory=dict)
    answer: str = ""
    audit_head: list[Any] = field(default_factory=list)
    code_runs: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> RunRecord:
        d = dict(d)
        return cls(
            **{
                **d,
                "steps": [StepRecord(**s) for s in d.get("steps", [])],
                "queries": [QueryRecord(**q) for q in d.get("queries", [])],
                "findings": [FindingRecord(**f) for f in d.get("findings", [])],
                "notes": [NoteRecord(**n) for n in d.get("notes", [])],
            }
        )


class RunStore:
    """One JSON file per run. Not append-only by itself; the audit log carries the hash of
    each saved record so a changed file is detectable."""

    def __init__(self, directory: str | Path) -> None:
        self._dir = Path(directory)
        self._dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def path(self, run_id: str) -> Path:
        if not run_id.replace("-", "").replace("_", "").isalnum():
            raise ValueError("bad run id")
        return self._dir / f"{run_id}.json"

    def save(self, rec: RunRecord) -> str:
        from ella_domain import canonical_json, sha256_hex

        body = canonical_json(rec.to_dict())
        with self._lock:
            self.path(rec.run_id).write_text(body, encoding="utf-8")
        return sha256_hex(body)

    def load(self, run_id: str) -> RunRecord:
        return RunRecord.from_dict(json.loads(self.path(run_id).read_text(encoding="utf-8")))
