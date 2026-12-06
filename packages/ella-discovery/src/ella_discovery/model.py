"""Data shapes of a discovery run. Everything here is plain data and carries no raw values.

A run holds statistics, format masks and hashed value sketches. The sampled rows live in
memory while a run executes and are never written to the store.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---- scope, limits, schema -----------------------------------------------------------------
class SamplingLimits(_M):
    """Per-run limits. Defaults are the ones in docs/self-discovery.md section 5.5, scaled to
    what the connectors allow (a connector caps a single query at its own max_rows)."""

    rows_per_object: int = Field(default=500, ge=10, le=10_000)
    strata: int = Field(default=2, ge=1, le=3)  # recent, then oldest by key, then middle
    max_queries: int = Field(default=500, ge=1)
    max_rows_total: int = Field(default=250_000, ge=100)
    timeout_s: float = Field(default=3600.0, gt=0)  # whole run
    throttle_s: float = Field(default=0.0, ge=0)  # pause between source queries
    key_probe_values: int = Field(default=200, ge=1, le=500)  # bounded IN list for join checks
    wide_columns: int = Field(default=60, ge=5)  # above this, the model gets batches
    top_k_min_freq: int = Field(default=5, ge=1)  # a value is shown only if it occurs this often
    code_list_max_distinct: int = Field(default=200, ge=2)
    # On a table at least this big, a "newest first" read on a column with no index would scan the
    # whole table. Sampling then orders by the key instead, and says so.
    scan_guard_rows: int = Field(default=100_000, ge=1)


class ScopeSpec(_M):
    datasets: list[str] = Field(min_length=1, max_length=200)
    # A name from the person who set the scope that says what it is, where the source cannot
    # (a view, a synonym). Used only to flag cost and behaviour.
    kinds: dict[str, str] = {}
    sensitive_terms: list[str] = []  # names in schemas the firm does not want sent to a model
    as_of: str | None = None  # reference date for freshness; default: today


class FieldSchema(_M):
    path: str
    type: str
    nullable: bool | None = None
    nested: bool = False
    array: bool = False
    caps_types: list[str] = []  # more than one: conflicting types across an index pattern
    notes: list[str] = []


class ObjectSchema(_M):
    name: str
    kind: str = "table"  # table | view | synonym | index | alias | data_stream | unknown
    fields: list[FieldSchema] = []
    key: str | None = None
    primary_key: list[str] = []
    foreign_keys: list[dict[str, Any]] = []
    row_estimate: int | None = None
    row_estimate_basis: str = ""
    backing: list[str] = []  # concrete indices behind an alias or pattern
    flags: list[str] = []
    visible: bool = True
    missing_reason: str | None = None  # why the object could not be read
    indexed: list[str] | None = None  # columns that lead an index; None when the source cannot say


class SchemaSnapshot(_M):
    connector_id: str
    source_class: str = ""
    objects: list[ObjectSchema] = []
    gaps: list[str] = []  # what this credential could not see, so nothing is silently missing

    def get(self, name: str) -> ObjectSchema | None:
        return next((o for o in self.objects if o.name == name), None)


# ---- profiles ------------------------------------------------------------------------------
class ColumnProfile(_M):
    path: str
    declared_type: str
    inferred: (
        str  # int | float | string | bool | date | datetime | epoch_s | epoch_ms | json | empty
    )
    n: int  # sampled rows
    null_rate: float = 0.0
    empty_rate: float = 0.0
    sentinel_rate: float = 0.0
    distinct: int = 0
    uniqueness: float = 0.0
    constant: bool = False
    min: float | str | None = None  # bucketed for personal fields
    max: float | str | None = None
    quantiles: dict[str, float] = {}  # rounded
    integer_only: bool | None = None
    decimals: int | None = None
    negative_rate: float | None = None
    round_rate: float | None = None
    length_min: int | None = None
    length_max: int | None = None
    masks: list[tuple[str, int]] = []  # (shape, count), most common first
    top_values: list[tuple[str, int]] = []  # only for fields cleared to show values
    top_values_withheld: str = ""  # why values are not listed
    iso_country_rate: float | None = None
    iso_currency_rate: float | None = None
    alpha2_rate: float | None = None
    alpha3_rate: float | None = None
    iban_valid_rate: float | None = None
    luhn_valid_rate: float | None = None
    date_parse_rate: float | None = None
    has_offset_rate: float | None = None
    midnight_rate: float | None = None
    future_rate: float | None = None
    datetime_separator: str | None = None
    array_len_max: int | None = None
    sketch: list[int] = []  # bottom-k hashes of the values, salted; no raw value can be read back
    possibly_masked: bool = False
    flags: list[str] = []


class PiiFinding(_M):
    path: str
    data_class: str  # an ella_vault DataClass value
    source: str  # name_hint | detector | value_shape | default
    detector_rate: float = 0.0
    detector_kinds: dict[str, float] = {}
    confirmed: bool = False  # a person has not confirmed it yet: unknown is treated as sensitive


class KeyCandidate(_M):
    object: str
    field: str
    uniqueness: float
    declared: bool = False
    population_caveat: str = "uniqueness is measured on a sample and may not hold for every row"


class JoinCandidate(_M):
    child_object: str
    child_field: str
    parent_object: str
    parent_field: str
    name_score: float
    containment: float  # share of probed child values found in the parent, from a bounded IN query
    probed: int = 0
    cardinality: str = "n:1"
    method: str = "bounded in-list"
    declared: bool = False
    canonical: str = ""  # "accounts.customer_id -> customers.customer_id" when it matches the model


class CodeValue(_M):
    value: str
    count: int
    share: float
    canonical: str | None = None  # the canonical value it was matched to
    basis: str = ""  # enum | iso | none


class CodeList(_M):
    object: str
    field: str
    distinct: int
    values: list[CodeValue] = []  # empty when values may not be shown
    standard: str = ""  # iso_country | iso_currency | enum | ""
    unmapped: list[str] = []
    unmapped_share: float = 0.0
    shown: bool = True
    note: str = ""


class ObjectProfile(_M):
    object: str
    sampled_rows: int
    strata: list[dict[str, Any]] = []  # which slices were read and why
    columns: dict[str, ColumnProfile] = {}
    time_field: str | None = None
    time_min: str | None = None
    time_max: str | None = None
    freshness_days: float | None = None
    row_estimate: int | None = None
    flags: list[str] = []


# ---- entity inference ----------------------------------------------------------------------
class EntityScore(_M):
    entity: str
    score: float
    evidence: list[str] = []


class ObjectEntity(_M):
    object: str
    entity: str | None  # None: reference data or unknown
    confidence: float
    scores: list[EntityScore] = []
    secondary: list[str] = []  # embedded entities in a denormalised object
    denormalised: bool = False
    needs_you: bool = False
    llm_note: str = ""


# ---- mapping proposals ---------------------------------------------------------------------
class Evidence(_M):
    id: str
    kind: str  # name | type | value | structure | sibling | code_list | llm | validation
    text: str
    weight: float = 0.0
    polarity: Literal["for", "against"] = "for"


class Transform(_M):
    kind: Literal[
        "identity", "scale", "scale_by_currency", "code_map", "date_prefix", "epoch_s", "epoch_ms"
    ] = "identity"
    divisor: int | None = None  # scale: canonical = source / divisor
    currency_field: str | None = None  # scale_by_currency: source field holding the ISO code
    mapping: dict[str, str] = {}  # code_map: source value -> canonical value
    separator: str | None = None  # date_prefix: " " or "T"
    note: str = ""


class Alternative(_M):
    target: str | None  # "customers.country"; None means "leave unmapped"
    score: float


class Validation(_M):
    ok: bool
    parse_rate: float | None = None
    checks: list[str] = []
    problems: list[str] = []


class FieldProposal(_M):
    key: str  # "object::field"
    object: str
    source_field: str
    entity: str | None
    target: str | None  # "customers.country" or None for unmapped
    confidence: float
    raw_score: float
    band: Literal["high", "medium", "low"]
    needs_you: bool
    critical: bool
    pii_class: str
    transform: Transform = Transform()
    evidence: list[Evidence] = []
    alternatives: list[Alternative] = []
    masked_samples: list[str] = []
    flags: list[str] = []
    validation: Validation | None = None
    explanation: str = ""
    llm: dict[str, Any] | None = None
    unmapped_share: float = 0.0  # share of sampled rows whose code has no canonical meaning yet


class ObjectProposal(_M):
    object: str
    entity: str | None
    kind: str
    key_field: str | None = None
    time_field: str | None = None
    needs_you: bool = False
    flags: list[str] = []
    executable: bool = True  # False when no query path can read it yet (for example denormalised)
    reason: str = ""


class LinkProposal(_M):
    child: str  # "transactions.account_id"
    parent: str  # "accounts.account_id"
    containment: float
    cardinality: str
    evidence: str
    status: Literal["proposed", "accepted", "rejected"] = "proposed"


# ---- quality, coverage, volume -------------------------------------------------------------
class DqFinding(_M):
    object: str
    dimension: str
    severity: Literal["info", "warn", "fail"]
    text: str
    field: str | None = None
    impact: list[str] = []  # indicator ids and question types


class DqObject(_M):
    object: str
    entity: str | None
    scores: dict[
        str, float
    ]  # completeness, validity, uniqueness, consistency, timeliness, plausibility
    overall: float
    findings: list[DqFinding] = []


class DqReport(_M):
    objects: list[DqObject] = []
    as_of: str = ""
    note: str = "Scores aid a conversation with the data owner; the firm sets thresholds."


class CoverageItem(_M):
    id: str
    label: str
    kind: Literal["indicator", "typology", "question"]
    status: Literal["supported", "degraded", "not_supported"]
    reasons: list[str] = []
    requires: list[str] = []
    missing: list[str] = []
    not_visible: list[str] = []


class CoverageReport(_M):
    items: list[CoverageItem] = []
    basis: str = ""
    summary: dict[str, int] = {}


class VolumeEstimate(_M):
    objects: dict[str, dict[str, Any]] = {}
    queries_planned: int = 0
    rows_planned: int = 0
    note: str = ""


class QueryLogEntry(_M):
    n: int
    stage: str
    verb: str
    dataset: str
    detail: str
    duration_ms: int
    rows: int
    truncated: bool = False
    fingerprint: str = ""
    error: str = ""


class Progress(_M):
    stage: str = "queued"
    done: list[str] = []
    queries: int = 0
    rows: int = 0
    elapsed_s: float = 0.0
    message: str = ""


# ---- run result, decisions, drift ------------------------------------------------------------
class RunResult(_M):
    """Everything a run produced. Statistics and masks only: no sampled row is in here."""

    schema_snapshot: SchemaSnapshot
    privilege: dict[str, Any] = {}
    volume: VolumeEstimate = VolumeEstimate()
    profiles: dict[str, ObjectProfile] = {}
    pii: dict[str, dict[str, PiiFinding]] = {}
    entities: list[ObjectEntity] = []
    objects: list[ObjectProposal] = []
    proposals: list[FieldProposal] = []
    links: list[LinkProposal] = []
    keys: list[KeyCandidate] = []
    joins: list[JoinCandidate] = []
    codes: list[CodeList] = []
    dq: DqReport = DqReport()
    coverage: CoverageReport = CoverageReport()
    query_log: list[QueryLogEntry] = []
    assumptions: list[str] = []
    open_items: list[str] = []
    gaps: list[str] = []
    llm: dict[str, Any] = {}
    stats: dict[str, Any] = {}
    needs_you_below: float = 0.8


class Decision(_M):
    key: str
    action: Literal["accept", "edit", "reject"]
    target: str | None = None  # for edit: the canonical attribute id, or None for "no target"
    transform: Transform | None = None  # for edit: an explicit transform, otherwise derived
    by: str
    at: str
    note: str = ""
    bulk: bool = False


class DriftChange(_M):
    object: str
    kind: Literal[
        "field_added",
        "field_removed",
        "type_changed",
        "object_missing",
        "object_new",
        "new_codes",
        "unreadable",
    ]
    field: str | None = None
    detail: str = ""
    severity: Literal["info", "warn", "break"] = "info"
    mapped: bool = False


class DriftReport(_M):
    connector_id: str
    base_version: str
    checked_at: str
    changes: list[DriftChange] = []
    severity: Literal["none", "info", "warn", "break"] = "none"
    suggests_rediscovery: bool = False
    note: str = "The active mapping was not changed. Re-run discovery to propose an update."
