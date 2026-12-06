"""The typed objects the pipeline produces and the review queue holds."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ItemType = Literal["concept", "code_list", "field_def", "lineage", "term"]
Origin = Literal["static_code", "structured", "static_doc"]
State = Literal["pending", "accepted", "rejected", "unchanged"]
Tier = Literal["A", "B", "C"]
Band = Literal["high", "medium", "low"]
DraftSource = Literal["source", "machine", "person"]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Cite(_M):
    """Where a fact came from. Hashes bind it to the exact bytes that were read."""

    kind: Literal["code", "document", "structured"]
    path: str
    sha256: str
    start_line: int | None = None
    end_line: int | None = None
    page: int | None = None
    pointer: str = ""  # structured: a JSON pointer into the artefact
    quote: str = ""  # redacted text of the cited span, short
    commit: str | None = None


class Signal(_M):
    name: str
    effect: float
    note: str = ""


class Item(_M):
    id: str
    run_id: str
    type: ItemType
    key: str  # stable across runs, used for the diff
    title: str
    origin: Origin
    payload: dict[str, Any]
    citations: list[Cite]
    fingerprint: str  # hash of the parts that matter for the diff, not of the wording
    drafted: dict[str, DraftSource] = Field(default_factory=dict)  # field -> who wrote it
    flags: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    validation: dict[str, Any] | None = None
    signals: list[Signal] = Field(default_factory=list)
    confidence: float = 0.0
    band: Band = "low"
    tier: Tier = "C"
    impact: int = 0
    conflict_ids: list[str] = Field(default_factory=list)
    links: list[dict[str, Any]] = Field(default_factory=list)  # document <-> code links
    state: State = "pending"
    decided_by: str | None = None
    decided_at: str | None = None
    reject_reason: str = ""
    accepted_ref: str | None = None  # the concept version created, as scope:id@version
    batch_id: str | None = None
    needs_revalidation: bool = False
    changes: dict[str, Any] | None = None
    carried_from: str | None = None

    @property
    def machine_drafted(self) -> bool:
        return any(v == "machine" for v in self.drafted.values())


class Conflict(_M):
    id: str
    run_id: str
    kind: str  # basis_differs values_differ threshold_differs status_differs code_vs_code
    severity: Literal["high", "medium"]
    item_ids: list[str]
    summary: str
    document: dict[str, Any]  # what the document says, with its citation
    code: dict[str, Any]  # what the code selects, with its citation
    data: dict[str, Any] = Field(default_factory=dict)  # row counts of each side where computable
    default_taken: str = "code"
    rule: str = (
        "A stored flag or code wins for which rows a term selects; the disagreement is always "
        "raised to the owner, and triage use is blocked until the owner records a decision."
    )
    triage_blocked: bool = True
    status: Literal["open", "resolved"] = "open"
    resolution: dict[str, Any] | None = None


class Batch(_M):
    id: str
    run_id: str
    type: ItemType
    source: str  # artefact path
    item_ids: list[str]
    status: Literal["open", "sampled", "passed", "failed", "accepted"] = "open"
    seed: int | None = None
    sample_ids: list[str] = Field(default_factory=list)
    reviews: dict[str, dict[str, str]] = Field(default_factory=dict)  # item id -> verdict, note
    allowed_errors: int = 0
    qa: dict[str, Any] | None = None  # the recorded result


class Run(_M):
    id: str
    created_by: str
    creator_roles: list[str]
    created_at: str
    source: str  # name of the knowledge source; re-ingest compares runs with the same name
    status: Literal["running", "done", "paused_secrets", "failed"] = "running"
    error: str = ""
    upload_sha256: str = ""
    retention: dict[str, Any] = Field(default_factory=dict)
    inventory: dict[str, Any] = Field(default_factory=dict)
    scanners: str = ""
    secret_findings: int = 0
    options: dict[str, Any] = Field(default_factory=dict)
    counts: dict[str, Any] = Field(default_factory=dict)
    baseline_run: str | None = None
    diff: dict[str, Any] | None = None
    gaps: list[dict[str, Any]] = Field(default_factory=list)
    model_use: dict[str, Any] = Field(default_factory=dict)
    as_of: str = ""
