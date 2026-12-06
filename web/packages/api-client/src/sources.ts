/**
 * Records of the discovery and knowledge routes. The API passes these through as free-form
 * objects (services/api/src/ella_api/discovery_routes.py and knowledge_routes.py), so the shapes
 * are written here from what the services return. The real-API end-to-end run is what keeps them
 * honest: it reads these fields from a live response.
 */

// ---- discovery -----------------------------------------------------------------------------------
export type DiscoveryRunStatus = 'queued' | 'running' | 'done' | 'failed' | 'cancelled';

export interface DiscoveryScope {
  datasets: string[];
  kinds: Record<string, string>;
  sensitive_terms: string[];
  as_of: string | null;
}

export interface DiscoveryPrivilege {
  state: string;
  write_access: boolean;
  privileges: string[];
  acknowledged_by: string | null;
  verified: boolean;
  banner: string;
}

export interface DiscoveryStats {
  queries: number;
  rows_read: number;
  elapsed_s: number;
  objects: number;
  objects_visible: number;
  fields: number;
  proposals: number;
  mapped: number;
  needs_you: number;
}

export interface QaRecord {
  keys: string[];
  confirmed: boolean;
  by?: string;
  at?: string;
  accepted: number;
  min_confidence: number;
  confirmed_by?: string;
  confirmed_at?: string;
  sample_changed: number;
}

export interface DiscoveryRun {
  run_id: string;
  connector_id: string;
  created_by: string;
  created_at: string;
  status: DiscoveryRunStatus;
  finished_at: string | null;
  progress?: { stage: string; done: string[]; queries: number; rows: number; elapsed_s: number; message: string };
  error?: string | null;
  base_version?: string | null;
  scope?: DiscoveryScope;
  stats?: DiscoveryStats;
  privilege?: DiscoveryPrivilege;
  qa?: QaRecord | null;
}

export interface DiscoveryStartInput {
  connector_id: string;
  datasets: string[];
  sensitive_terms?: string[];
  /** Run inside the request. Small sources and tests only. */
  wait?: boolean;
}

export interface Transform {
  kind: string;
  divisor: number | null;
  currency_field: string | null;
  mapping: Record<string, string>;
  separator: string | null;
  note: string;
}

export interface Evidence {
  id: string;
  kind: string;
  text: string;
  weight: number;
  polarity: 'for' | 'against';
}

export type ProposalStatus = 'pending' | 'accepted' | 'edited' | 'rejected';

export interface Proposal {
  key: string;
  object: string;
  source_field: string;
  entity: string | null;
  target: string | null;
  confidence: number;
  band: 'high' | 'medium' | 'low';
  needs_you: boolean;
  critical: boolean;
  pii_class: string;
  evidence: Evidence[];
  alternatives: { target: string; score: number }[];
  masked_samples: string[];
  flags: string[];
  validation: { ok: boolean; parse_rate: number; checks: string[]; problems: string[] } | null;
  explanation: string;
  llm: unknown;
  status: ProposalStatus;
  effective_target: string | null;
  effective_transform: Transform;
  decided_by: string | null;
  decided_at: string | null;
  note: string;
}

export interface DecisionInput {
  key: string;
  action: 'accept' | 'edit' | 'reject';
  target?: string | null;
  note?: string;
}

export interface Decision {
  key: string;
  action: string;
  status: ProposalStatus;
  target: string | null;
}

export interface BulkAcceptResult {
  accepted: number;
  skipped: Record<string, number>;
  /** The proposals to check by hand before approval. The server freezes them. */
  qa_sample: Proposal[];
  qa_confirmed: boolean;
}

export interface MappingChange {
  kind: 'added' | 'removed' | 'changed';
  where: string;
  detail: string;
  critical: boolean;
}

export interface MappingDiff {
  against: string | null;
  changes: MappingChange[];
  change_class: string;
  next_version: string;
}

export interface CoverageItem {
  id: string;
  label: string;
  kind: 'indicator' | 'typology' | 'question';
  status: 'supported' | 'degraded' | 'not_supported';
  reasons: string[];
  requires: string[];
  missing: string[];
  not_visible: string[];
}

export interface CoverageReport {
  basis: string;
  items: CoverageItem[];
  summary: Record<string, number>;
}

export interface MappingVersion {
  connector_id: string;
  version: string;
  state: 'approved' | 'active' | 'superseded' | string;
  content_hash: string;
  run_id: string;
  created_by: string;
  approved_by: string | null;
  approved_at: string | null;
  diff: MappingChange[];
}

export interface ApprovalResult {
  connector_id: string;
  version: string;
  state: string;
  content_hash: string;
  change_class: string;
  changes: number;
}

export interface ActivationResult {
  connector_id: string;
  version: string;
  state: string;
  previous: string | null;
  ask_bound: boolean;
  ask_reason?: string;
}

export type ReportKind = 'dictionary' | 'dq';

// ---- knowledge -----------------------------------------------------------------------------------
export type KnowledgeType = 'concept' | 'code_list' | 'field_def' | 'lineage' | 'term';
export type KnowledgeState = 'pending' | 'accepted' | 'rejected' | 'unchanged';

export interface KnowledgeCounts {
  items: number;
  by_type: Record<string, number>;
  by_tier: Record<string, number>;
  conflicts: number;
  batches: number;
  machine_drafted: number;
  validated: number;
  flagged: number;
  queries: number;
  statements: number;
}

export interface KnowledgeRunLine {
  id: string;
  source: string;
  status: string;
  created_at: string;
  created_by: string;
  counts: KnowledgeCounts;
}

export interface KnowledgeRun extends KnowledgeRunLine {
  error: string;
  inventory: { files: { path: string; kind: string; size: number }[]; skipped: { path: string; reason: string }[]; bytes_read: number };
  secret_findings: number;
  secret_findings_by_rule: Record<string, number>;
  baseline_run: string | null;
  gaps: string[];
  model_use: { policy: string };
  as_of: string;
}

export interface KnowledgeFile {
  path: string;
  /** Text of the file, or base64 of its bytes. */
  text?: string;
  base64?: string;
}

export interface KnowledgeStartInput {
  source: string;
  owner?: string;
  files: KnowledgeFile[];
  /** A zip or tar archive, base64 encoded. Read in memory on the server; nothing is run. */
  archive_base64?: string;
  confirm_secrets?: boolean;
}

export interface QueueItem {
  id: string;
  type: KnowledgeType;
  key: string;
  title: string;
  tier: 'A' | 'B' | 'C';
  band: 'high' | 'medium' | 'low';
  confidence: number;
  state: KnowledgeState;
  origin: string;
  flags: string[];
  impact: number;
  conflicts: number;
  machine_drafted: boolean;
  batch_id: string | null;
  needs_revalidation: boolean;
  validation: string | null;
}

export interface KnowledgeQueue {
  run_id: string;
  groups: Record<string, Record<string, number>>;
  items: QueueItem[];
}

export interface SourceExcerpt {
  path: string;
  start_line?: number;
  end_line?: number;
  page?: number | null;
  commit?: string | null;
  pointer?: string;
  quote?: string;
  lines: { n: number; text: string }[];
}

export interface KnowledgeConflict {
  id: string;
  run_id: string;
  kind: string;
  severity: string;
  item_ids: string[];
  summary: string;
  document: { term: string; definition: string; citation: { path: string; start_line?: number | null; quote: string } };
  code: { concept: string; predicate: string; citation: { path: string; start_line?: number | null; quote: string } };
  data: { comparable: boolean; both?: number; code_only?: number; document_only?: number; differences?: unknown[] };
  default_taken: string;
  rule: string;
  triage_blocked: boolean;
  status: 'open' | 'resolved';
  resolution: { decision: string; note: string; by: string } | null;
}

export interface KnowledgeItem extends Omit<QueueItem, 'conflicts' | 'validation'> {
  run_id: string;
  payload: Record<string, unknown> & { synonyms?: string[]; description?: string; how?: string; tests?: Record<string, unknown>[] };
  citations: { path: string; start_line?: number | null; quote?: string }[];
  validation: {
    status: string;
    flags: string[];
    compiled_text?: string;
    entity_rows?: number;
    selected?: number;
    share?: number;
    tests?: Record<string, unknown>[];
  } | null;
  signals: { name: string; effect: number; note: string }[];
  links: { with: string; relation: string; method: string; quote: string }[];
  sources: SourceExcerpt[];
  conflicts: KnowledgeConflict[];
  sample_rows: Record<string, unknown>[];
  review_actions: string[];
  reject_reason: string;
  changes: unknown;
}

export interface KnowledgeBatch {
  id: string;
  run_id: string;
  type: string;
  source: string;
  item_ids: string[];
  status: 'open' | 'sampled' | 'passed' | 'failed' | 'accepted';
  seed: number | null;
  sample_ids: string[];
  reviews: Record<string, { verdict: 'ok' | 'error'; note: string }>;
  allowed_errors: number;
  size: number;
  sample_size: number;
  sample?: QueueItem[];
}

export interface QaReviewInput {
  item_id: string;
  verdict: 'ok' | 'error';
  note?: string;
}

export interface KnowledgeCoverage {
  run_id: string;
  concepts: { found: number; by_state: Record<string, number>; by_tier: Record<string, number>; blocked_unmapped: string[]; check_flagged: string[] };
  terms_without_code: string[];
  tables_and_fields: {
    entities: Record<string, { fields: number; described: number; used_by_a_concept: string[]; undocumented: string[] }>;
    undocumented_fields: string[];
    code_values_without_meaning: { field: string; values: string[] }[];
  };
  code: { files_skipped: string[]; statements_not_analysed: string[]; unmapped_attributes: string[]; tables_read_not_supplied: string[]; all_gaps: number };
  conflicts: { open: number; items: { id: string; kind: string; summary: string; status: string }[] };
  ratios: Record<string, { have: number; of: number }>;
  supply_next: string[];
}

export interface KnowledgeFactChange {
  key: string;
  type: string;
  title: string;
  before?: Record<string, unknown>;
  after?: Record<string, unknown>;
  accepted_before?: string | null;
}

/** Against the earlier run of the same source, by fact and not by text. `note` is set when there is no earlier run. */
export interface KnowledgeDiff {
  baseline_run: string | null;
  note?: string;
  artefacts?: { added: string[]; removed: string[]; changed: { path: string; effect: string }[] };
  items?: { added: KnowledgeFactChange[]; removed: KnowledgeFactChange[]; changed: KnowledgeFactChange[] };
  revalidate?: { key: string; reason: string; accepted_before: string | null }[];
}

// ---- releases and shadow mode (docs/adr/0130, 0131) --------------------------------------------------
export type ReleaseState = 'draft' | 'shadow' | 'live' | 'retired';

/** What was true of the source account when a release was activated or promoted. */
export interface PrivilegeSnapshot {
  state: string;
  write_access: boolean;
  privileges: string[];
  fingerprint: string | null;
  acknowledged_by: string | null;
  acknowledged_at: string | null;
  expires_at: string | null;
  reason: string | null;
  verified: boolean;
}

export interface ShadowGates {
  min_compared: number;
  min_agreement: number;
  max_shadow_error_rate: number;
  max_cost_ratio: number | null;
  max_latency_ratio: number | null;
}

export interface ShadowPolicy {
  default_sample_rate: number;
  floors: ShadowGates;
  /** True when the deployment refuses activation without a shadow period. */
  required: boolean;
}

export interface ReleaseStep {
  from_state: string | null;
  to_state: string;
  by: string;
  at: string;
  note: string;
  report_id: string | null;
}

export interface ShadowCheck {
  name: string;
  ok: boolean;
  detail: string;
}

export interface ShadowExample {
  kind: string;
  label: string;
  entity: string;
  /** Cells are shapes such as AAA-9{4}, or a plain code for a non-personal category. */
  reference: Record<string, string> | null;
  shadow: Record<string, string> | null;
  note: string;
  ask_run_id?: string;
  at?: string;
}

export interface PathLatency {
  mean: number;
  p50: number;
  p95: number;
}

export interface ShadowReport {
  release_id: string;
  connector_id: string;
  version: string;
  state: ReleaseState;
  generated_at: string;
  /** The path compared with: the live mapping, the oracle, or none. */
  reference: 'live' | 'oracle' | 'none';
  sample_rate: number | null;
  window: { first: string | null; last: string | null };
  gates: ShadowGates;
  asks: { seen: number; sampled: number; dropped_busy: number; without_reference: number };
  queries: { compared: number; agreed: number; disagreed: number; shadow_errors: number; reference_errors: number };
  agreement: { rate: number; wilson_low: number; wilson_high: number };
  disagreement_kinds: Record<string, number>;
  fields_not_mapped: string[];
  cost: { reference_queries: number; shadow_queries: number; reference_rows: number; shadow_rows: number; queries_ratio: number | null; rows_ratio: number | null };
  latency_ms: { reference: PathLatency; shadow: PathLatency; p95_ratio: number | null };
  examples: ShadowExample[];
  checks: ShadowCheck[];
  passing: boolean;
}

export interface ShadowRelease {
  release_id: string;
  connector_id: string;
  version: string;
  content_hash: string;
  run_id: string;
  author: string;
  reviewers: string[];
  approved_by: string;
  approved_at: string;
  created_by: string;
  created_at: string;
  /** True for a version activated directly, with no shadow period. */
  shadow_skipped: boolean;
  state: ReleaseState;
  activated_by: string | null;
  activated_at: string | null;
  promoted_by: string | null;
  promoted_at: string | null;
  retired_by: string | null;
  retired_at: string | null;
  retire_reason: string | null;
  privilege_snapshot: PrivilegeSnapshot | null;
  privilege_at_promotion?: PrivilegeSnapshot | null;
  settings: { sample_rate: number; max_queries_per_ask: number } | null;
  gates: ShadowGates | null;
  reference_kind: string | null;
  counters: Record<string, number>;
  /** Present on the single-release view only. */
  history?: ReleaseStep[];
  report?: ShadowReport;
  ask_bound?: boolean;
  ask_reason?: string | null;
}

export interface ShadowComparison {
  id: number;
  ask_run_id: string;
  ordinal: number;
  at: string;
  label: string;
  entity: string;
  tool: string;
  outcome: 'agree' | 'disagree' | 'reference_error';
  kind: string;
  reference_kind: string;
  ref_queries: number;
  ref_rows: number;
  ref_ms: number;
  shadow_queries: number;
  shadow_rows: number;
  shadow_ms: number;
  examples: ShadowExample[];
}

export interface ShadowStartInput {
  sample_rate?: number;
  min_compared?: number;
  min_agreement?: number;
}

export interface AcknowledgeInput {
  reason: string;
  /** Exactly the privileges the finding lists. The server refuses a list that differs. */
  privileges: string[];
  ttl_days?: number;
}
