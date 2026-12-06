import type { StreamEvent } from '@ella/stream-client';
import type { HandleRows } from '@ella/view-registry';

/** Row of GET /alerts (minimised view). Identifiers are tokens. */
export interface Alert {
  alert_id: string;
  scenario: string;
  customer_id: string;
  account_id: string;
  created_date: string;
  window_start: string;
  window_end: string;
  score: number;
  status: string;
}

export interface EvidenceRef {
  evidence_id: string;
  tool: string;
  content_hash: string;
  row_count: number;
}

export type Polarity = 'supports_suspicion' | 'mitigates' | 'neutral';

export interface Claim {
  id: string;
  text: string;
  kind: string;
  evidence_ids: string[];
  polarity: Polarity;
  material: boolean;
  verification: 'pending' | 'verified' | 'unsupported' | 'removed';
  reason: string;
}

export interface IndicatorHit {
  indicator_id: string;
  pack_version: string;
  strength: 'low' | 'medium' | 'high';
  hard: boolean;
  polarity: Polarity;
  evidence_ids: string[];
  metrics: Record<string, unknown>;
}

export interface Recommendation {
  disposition: string;
  proposed_disposition: string;
  floor_applied: string[];
  rationale_claim_ids: string[];
  mitigating_claim_ids: string[];
  indicator_hit_ids: string[];
  gaps: string[];
  limitations: string[];
  pins: Record<string, string>;
  evidence_manifest_hash: string;
  needs_human: boolean;
  /** Not in the API yet. Shown when present. */
  confidence?: { band: 'low' | 'moderate' | 'high'; reasons: string[] };
}

/** Output of POST /triage/{alert_id}, the same record GET /runs/{id} returns under `output`. */
export interface TriageOutput {
  run_id: string;
  alert_id: string;
  status: 'completed' | 'needs_human' | string;
  recommendation: Recommendation;
  claims: Claim[];
  indicator_hits: IndicatorHit[];
  not_evaluated: string[];
  evidence: EvidenceRef[];
  coverage: Record<string, string>;
  guard_events: unknown[];
  pins: Record<string, string>;
}

export interface Connector {
  id: string;
  state: string;
  write_access: boolean;
  verified: boolean;
  banner: string | null;
  acknowledged_by: string | null;
}

export interface MappingProposal {
  id: string;
  source_field: string;
  canonical_field: string;
  band: 'low' | 'moderate' | 'high';
  reason: string;
  samples: string[];
  status: 'proposed' | 'approved' | 'rejected';
}

export interface DiscoveryProposal {
  source: string;
  scanned: string;
  steps: { id: string; label: string; state: 'done' | 'current' | 'todo' }[];
  mappings: MappingProposal[];
  readiness: { label: string; value: string }[];
}

export interface RowsOptions {
  limit?: number;
  signal?: AbortSignal;
}

export type RespondBody = { interrupt_id?: string; choice: string };

export interface ApiClient {
  readonly mode: 'mock' | 'real';
  ask(question: string, signal?: AbortSignal): AsyncGenerator<StreamEvent>;
  respond(runId: string, body: RespondBody, signal?: AbortSignal): AsyncGenerator<StreamEvent>;
  rows(handle: string, opts?: RowsOptions): Promise<HandleRows>;
  alerts(): Promise<Alert[]>;
  triage(alertId: string): Promise<TriageOutput>;
  /** View specs for the triage tabs. Empty in real mode until the API provides them. */
  triageViews(alertId: string): Promise<unknown[]>;
  connectors(): Promise<Connector[]>;
  discovery(): Promise<DiscoveryProposal>;
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number | null,
  ) {
    super(message);
    this.name = 'ApiError';
  }
}
