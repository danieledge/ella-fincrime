"""Request and response models for the routes the web app depends on.

The TypeScript client is generated from the OpenAPI document these models produce
(`scripts/gen_api_client.sh`), so a field added or renamed here shows up in the web build.
Models for older routes allow extra fields: they describe what the web reads, not everything
the record holds.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

Disposition = Literal[
    "CLOSE_FALSE_POSITIVE",
    "REQUEST_INFORMATION",
    "INSUFFICIENT_EVIDENCE",
    "ESCALATE",
    "SAR_CONSIDERATION",
]
ProvisionalView = Literal[
    "CLOSE_FALSE_POSITIVE",
    "REQUEST_INFORMATION",
    "INSUFFICIENT_EVIDENCE",
    "ESCALATE",
    "SAR_CONSIDERATION",
    "NOT_SURE",
]


class _Out(BaseModel):
    model_config = ConfigDict(extra="allow")


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---- alerts, connectors, status --------------------------------------------------------------
class AlertRow(_Out):
    alert_id: str
    scenario: str
    customer_id: str
    account_id: str
    created_date: str
    window_start: str
    window_end: str
    score: float
    status: str


class WhoAmI(_Out):
    subject: str
    roles: list[str]
    is_admin: bool
    is_approver: bool
    ack_default_days: int
    ack_max_days: int


class GrantView(_Out):
    privilege: str
    object: str


class ConnectorView(_Out):
    id: str
    state: Literal["ok", "acknowledged", "blocked"]
    write_access: bool
    verified: bool
    banner: str | None = None
    acknowledged_by: str | None = None
    acknowledged_at: str | None = None
    expires_at: str | None = None
    fingerprint: str | None = None  # of the privilege set an acknowledgement is bound to
    grant_count: int = 0  # how many write privileges were found; the list is for administrators
    privileges: list[str] | None = None  # administrators only
    grants: list[GrantView] | None = None  # administrators only, object names masked
    reason: str | None = None  # administrators only


class SourceStatus(ConnectorView):
    datasets: list[str]
    connector_class: str
    classification: str


class ModelInfo(_Out):
    id: str
    tier: Literal["scripted", "hosted"]


class MaskingInfo(_Out):
    default: Literal["masked"]
    raw_allowed: bool


class FreeTextNoticeItem(_Out):
    code: Literal["free_text_withheld", "free_text_redacted", "free_text_redactor_failed"]
    source: str
    chars: int
    occurrences: int
    reason: str
    replaced: dict[str, int] | None = None


class FreeTextNotice(_Out):
    """What the free-text policy did in one run. Codes, field names and counts, never the text."""

    state: Literal["none", "redacted", "withheld", "redactor_failed"]
    qualified: bool
    gate_reason: str
    instruction_text: Literal["scrub", "gate"]
    pipeline: str | None = None
    notices: list[FreeTextNoticeItem]


class FreeTextGateView(_Out):
    qualified: bool
    reason: str
    instruction_text: Literal["scrub", "gate"]
    pipeline: str | None = None
    gate: dict[str, Any] | None = None  # administrators only
    components: list[dict[str, Any]] | None = None  # administrators only
    measured: dict[str, Any] | None = None  # administrators only


class StatusView(_Out):
    read_only: Literal[True]
    advisory: Literal[True]
    as_of: str
    model: ModelInfo
    masking: MaskingInfo
    connectors: list[SourceStatus]
    attention: list[str]
    free_text: FreeTextGateView | None = None


# ---- mapping review --------------------------------------------------------------------------
class MappingRow(_Out):
    dataset: str
    source_field: str
    source_type: str
    canonical_field: str
    role: str
    type: str
    token_family: str
    status: Literal["matched", "missing_in_source", "unmapped_source_field"]


class MappingReview(_Out):
    source: str
    read_only: Literal[True]
    basis: str
    scanned_datasets: list[str]
    rows: list[MappingRow]
    counts: dict[str, int]


# ---- handles ---------------------------------------------------------------------------------
class HandleColumn(_Out):
    name: str
    role: str
    type: str
    surrogate: str


class HandleRowsPage(_Out):
    handle: str
    view: Literal["masked", "raw"]
    offset: int
    limit: int
    row_count: int
    columns: list[HandleColumn]
    rows: list[dict[str, Any]]


class HandleMetaView(_Out):
    handle: str
    run_id: str
    created_at: str
    expires_at: str
    evidence_id: str
    row_count: int
    assumption: bool
    schema_: list[HandleColumn] = Field(alias="schema")
    summary: dict[str, Any]
    provenance: dict[str, Any]
    view: Literal["masked", "raw"] = "masked"

    model_config = ConfigDict(extra="allow", populate_by_name=True)


class NeighboursBody(_In):
    node: str = Field(min_length=3, max_length=40, pattern=r"^[A-Z]+_\d+$")
    limit: int = Field(default=50, ge=1, le=200)


class NeighboursResult(_Out):
    nodes: str  # handle
    edges: str  # handle
    node_count: int
    edge_count: int
    evidence_id: str


# ---- evidence snapshot ------------------------------------------------------------------------
class EvidenceSnapshot(_Out):
    evidence_id: str
    run_id: str
    tool: str
    connector: str
    content_hash: str
    intact: bool
    row_count: int
    truncated: bool
    offset: int
    limit: int
    columns: list[str]
    rows: list[dict[str, Any]]
    view: Literal["masked"] = "masked"


# ---- triage workspace -------------------------------------------------------------------------
class AlertFacts(_Out):
    alert_id: str
    scenario: str
    rule_text: str
    status: str
    score: float
    created_date: str
    window_start: str
    window_end: str
    customer: str  # token
    account: str  # token


class EvidenceEntry(_Out):
    evidence_id: str
    tool: str
    row_count: int
    content_hash: str


class RunInfo(_Out):
    run_id: str
    created_at: str
    status: str
    model_id: str
    prompt_version: str


class Assessment(_Out):
    view: ProvisionalView
    reason: str
    recorded_at: str


class OutcomeFeedback(_Out):
    agrees: bool
    differs_because: str | None = None
    reviewed_evidence_ids: list[str] = []
    independent_review: bool = False
    final_disposition: Disposition | None = None
    recorded_at: str


class NoteEntry(_Out):
    text: str
    recorded_at: str


class TriageWorkspace(_Out):
    alert: AlertFacts
    explain: list[str]
    run: RunInfo | None
    evidence: list[EvidenceEntry]
    claims: list[dict[str, Any]]
    indicator_hits: list[dict[str, Any]]
    not_evaluated: list[str]
    coverage: dict[str, str]
    assessment: Assessment | None
    revealed: bool
    recommendation: dict[str, Any] | None
    feedback: OutcomeFeedback | None
    notes: list[NoteEntry]
    free_text_notice: FreeTextNotice | None = None


class AssessmentBody(_In):
    run_id: str = Field(max_length=64)
    view: ProvisionalView
    reason: str = Field(default="", max_length=500)


class FeedbackBody(_In):
    run_id: str = Field(max_length=64)
    differs_because: (
        Literal["missing_data", "wrong_reasoning", "policy_difference", "other"] | None
    ) = None
    reviewed_evidence_ids: list[str] = Field(default_factory=list, max_length=50)
    independent_review: bool = False
    final_disposition: Disposition | None = None


class NoteBody(_In):
    text: str = Field(min_length=1, max_length=2000)


# ---- triage views, recommendation panel, challenge, rationale ---------------------------------
class TriageViewSlot(_Out):
    """One evidence tab. `spec` is a view spec that names handles; the rows come from the handles."""

    id: Literal["flows", "timeline", "network", "records"]
    label: str
    spec: dict[str, Any] | None
    empty_reason: str | None = None


class DocumentsTab(_Out):
    connected: Literal[False]
    note: str


class TriageViews(_Out):
    alert_id: str
    run_id: str
    views: list[TriageViewSlot]
    documents: DocumentsTab


class ConfidenceInfo(_Out):
    band: Literal["low", "moderate", "high"]
    reasons: list[str]
    would_be_higher_if: list[str]
    calibrated: Literal[False]
    basis: str


class IndicatorStatus(_Out):
    indicator_id: str
    title: str
    status: Literal["met", "not_met", "could_not_evaluate"]
    polarity: str | None = None
    strength: str | None = None
    detail: str
    evidence_ids: list[str]


class TraceStep(_Out):
    step: str
    label: str
    tools: list[str]
    evidence_ids: list[str]
    detail: str


class ClaimCheck(_Out):
    claim_id: str
    text: str
    polarity: str
    verification: str
    reason: str
    evidence_ids: list[str]
    struck: bool


class RunLine(_Out):
    version: int
    run_id: str
    created_at: str
    model_id: str
    model_tier: Literal["scripted", "hosted"]
    prompt_version: str
    rubric_version: str
    indicator_pack_version: str
    graph_version: str


class RecommendationPanel(_Out):
    alert_id: str
    run_id: str
    evidence_reviewed: int
    gaps: list[str]
    confidence: ConfidenceInfo
    indicators: list[IndicatorStatus]
    human_checks: list[str]
    disposition: Disposition
    proposed_disposition: Disposition
    floor_applied: list[str]
    needs_human: bool
    steps: list[TraceStep]
    claims: list[ClaimCheck]
    run: RunLine


class ChallengeBody(_In):
    run_id: str = Field(max_length=64)


class ChallengeSide(_Out):
    disposition: Disposition
    proposed_disposition: Disposition
    floor_applied: list[str]
    needs_human: bool
    gaps: list[str]
    claims: list[ClaimCheck]
    model_id: str
    prompt_version: str


class ChallengeResult(_Out):
    alert_id: str
    run_id: str
    argued_against: Disposition
    challenge: ChallengeSide
    note: str
    wrote_nothing: Literal[True]


class RationaleBody(_In):
    run_id: str | None = Field(default=None, max_length=64)


class RationaleText(_Out):
    alert_id: str
    text: str
    sha256: str
    evidence_ids: list[str]
    includes_recommendation: bool


# ---- investigations -----------------------------------------------------------------------------
class InvItem(_Out):
    item_id: int
    kind: Literal["evidence", "widget"]
    position: int
    title: str
    evidence_id: str | None = None
    spec: dict[str, Any] | None = None
    tool: str | None = None
    row_count: int | None = None
    content_hash: str | None = None
    source: str
    added_by: str
    added_at: str


class InvAnnotation(_Out):
    annotation_id: int
    item_id: int | None
    initials: str
    author: str
    text: str
    at: str


class InvSummary(_Out):
    investigation_id: str
    title: str
    alert_id: str | None
    created_at: str
    items: int
    annotations: int


class Investigation(InvSummary):
    owner: str
    item_list: list[InvItem]
    annotation_list: list[InvAnnotation]


class InvCreate(_In):
    title: str = Field(min_length=3, max_length=200)
    alert_id: str | None = Field(default=None, max_length=64)


class InvPin(_In):
    kind: Literal["evidence", "widget"]
    evidence_id: str | None = Field(default=None, max_length=64)
    spec: dict[str, Any] | None = None
    title: str | None = Field(default=None, max_length=200)


class InvMove(_In):
    direction: Literal["up", "down"]


class InvAnnotate(_In):
    text: str = Field(min_length=1, max_length=2000)
    item_id: int | None = None


class PromoteResult(_Out):
    created: bool
    investigation: Investigation


class LintCheck(_Out):
    id: str
    status: Literal["ok", "warn"]
    text: str


class NarrativeExport(_Out):
    investigation_id: str
    filename: str
    text: str
    sha256: str
    checks: list[LintCheck]
    linter_is_stub: Literal[True]


# ---- governance ---------------------------------------------------------------------------------
class GovModel(_Out):
    role: str
    model_id: str
    tier: Literal["scripted", "hosted"]
    admission: Literal["not_required", "not_connected"]
    note: str


class GovConnector(_Out):
    id: str
    state: str
    write_access: bool
    acknowledged_at: str | None = None
    expires_at: str | None = None
    days_left: int | None = None


class NotMeasured(_Out):
    measure: str
    why: str


class GovDataset(_Out):
    handle: str
    columns: list[HandleColumn]
    rows: list[dict[str, Any]]


class GovChart(_Out):
    spec: dict[str, Any]
    datasets: list[GovDataset]


class GovernanceSummary(_Out):
    generated_at: str
    freshness: str
    models: list[GovModel]
    connectors: list[GovConnector]
    triage_runs: int
    ask_runs: int
    replays: int
    assessed: int
    overrides: int
    override_rate: float | None
    abstentions: int
    abstention_rate: float | None
    leak_blocks: int
    divergence_note: str
    charts: list[GovChart]
    not_measured: list[NotMeasured]


# ---- ask ---------------------------------------------------------------------------------------
class AskResult(_Out):
    run_id: str
    status: Literal["done", "waiting", "refused"]
    kind: str | None = None
    answer: dict[str, Any] | None = None
    views: list[dict[str, Any]] = []
    handles: list[dict[str, Any]] = []
    assumption: bool = False
    notes: list[str] = []
    pins: dict[str, Any] = {}
    queries: list[dict[str, Any]] = []
    interrupt: dict[str, Any] | None = None
    events: list[dict[str, Any]] = []
    free_text_notice: FreeTextNotice | None = None


# ---- the stream: documented here so the client types are generated, not guessed ---------------
class _Ev(BaseModel):
    model_config = ConfigDict(extra="allow")
    run_id: str
    seq: int


class QuerySummary(BaseModel):
    handle: str | None = None
    label: str = ""
    language: Literal["sql"] = "sql"
    text: str


class EvRunStarted(_Ev):
    event: Literal["run_started"]
    kind: str
    question: str


class EvStepStarted(_Ev):
    event: Literal["step_started"]
    step: str


class EvStepFinished(_Ev):
    event: Literal["step_finished"]
    step: str
    ok: bool


class EvTextDelta(_Ev):
    event: Literal["text_delta"]
    text: str


class EvViewSpec(_Ev):
    event: Literal["view_spec"]
    spec: dict[str, Any]


class Candidate(BaseModel):
    """One meaning of an ambiguous term. `id` is what to send back as the choice."""

    id: str
    concept_id: str
    version: int
    scope: Literal["personal", "shared"]
    status: str
    label: str
    definition_text: str
    basis: str
    count: int | None = None


class EvAmbiguity(_Ev):
    event: Literal["ambiguity"]
    term: str
    candidates: list[Candidate]
    allow_assumption: bool


class EvInterrupt(_Ev):
    event: Literal["interrupt"]
    interrupt_id: str
    kind: Literal["choose_concept", "confirm_concept", "define_concept"]
    prompt: str
    term: str = ""
    reason: str = ""
    options: list[dict[str, Any]] = []
    allow_assumption: bool = False
    preview: dict[str, Any] | None = None


class HandleEvidence(BaseModel):
    """The evidence behind one result handle, so a `(h_...)` citation in the text can open it."""

    handle: str
    evidence_id: str
    row_count: int


class ConceptPin(BaseModel):
    """A defined term the answer relied on, at the version that was used."""

    concept_id: str
    scope: str
    version: int


class EvRunFinished(_Ev):
    event: Literal["run_finished"]
    status: Literal["done", "waiting", "refused"]
    answer: dict[str, Any] | None = None
    handles: list[str] = []
    assumptions: list[str] = []
    assumption: bool = False
    followups: list[str] = []
    queries: list[QuerySummary] = []
    evidence: list[HandleEvidence] = []
    concepts: list[ConceptPin] = []
    free_text_notice: FreeTextNotice | None = None


class EvError(_Ev):
    event: Literal["error"]
    message: str


StreamEvent = Annotated[
    EvRunStarted
    | EvStepStarted
    | EvStepFinished
    | EvTextDelta
    | EvViewSpec
    | EvAmbiguity
    | EvInterrupt
    | EvRunFinished
    | EvError,
    Field(discriminator="event"),
]
STREAM_EVENT_ADAPTER: TypeAdapter[Any] = TypeAdapter(StreamEvent)
