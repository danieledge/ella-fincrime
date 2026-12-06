import type { StreamEvent } from '@ella/stream-client';
import type { HandleRows } from '@ella/view-registry';
import type { components } from './generated/schema';

/**
 * Types that come from the API are the generated ones (src/generated/schema.ts, built from the
 * FastAPI OpenAPI document by scripts/gen_api_client.sh). This file names them for the app and adds
 * the domain records the API passes through as free-form objects.
 */
type S = components['schemas'];

export type Alert = S['AlertRow'];
export type Connector = S['ConnectorView'];
export type SourceStatus = S['SourceStatus'];
export type Status = S['StatusView'];
export type MappingReview = S['MappingReview'];
export type MappingRow = S['MappingRow'];
export type EvidenceSnapshot = S['EvidenceSnapshot'];
export type Neighbours = S['NeighboursResult'];
export type TriageWorkspace = S['TriageWorkspace'];
export type Assessment = S['Assessment'];
export type OutcomeFeedback = S['OutcomeFeedback'];
export type AssessmentInput = S['AssessmentBody'];
export type FeedbackInput = S['FeedbackBody'];
export type ProvisionalView = S['AssessmentBody']['view'];
export type Disposition = NonNullable<S['FeedbackBody']['final_disposition']>;
export type StreamEventSchema = S['StreamEvent'];

export type Polarity = 'supports_suspicion' | 'mitigates' | 'neutral';

/** A claim, as the triage graph writes it. The API passes these through as records. */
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

/** The assistant's view. Present in a workspace only after the analyst has recorded their own. */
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
  /** The API does not report a confidence band yet. Shown when present. */
  confidence?: { band: 'low' | 'moderate' | 'high'; reasons: string[] };
}

/** The workspace with its free-form parts given the shapes the triage graph writes. */
type Known<T> = { [K in keyof T as string extends K ? never : K]: T[K] };

export type Workspace = Omit<Known<TriageWorkspace>, 'claims' | 'indicator_hits' | 'recommendation'> & {
  claims: Claim[];
  indicator_hits: IndicatorHit[];
  recommendation: Recommendation | null;
};

export interface RowsOptions {
  limit?: number;
  signal?: AbortSignal;
}

export interface AskOptions {
  /** The run this question follows on from, so "those" and "as a graph" have something to refer to. */
  previousRunId?: string | null;
  signal?: AbortSignal;
}

export type RespondBody = { interrupt_id?: string; choice: string; definition?: Record<string, unknown> };

export interface ApiClient {
  readonly mode: 'mock' | 'real';
  ask(question: string, opts?: AskOptions): AsyncGenerator<StreamEvent>;
  respond(runId: string, body: RespondBody, signal?: AbortSignal): AsyncGenerator<StreamEvent>;
  rows(handle: string, opts?: RowsOptions): Promise<HandleRows>;
  alerts(): Promise<Alert[]>;
  workspace(alertId: string): Promise<Workspace>;
  /** Runs the assistant. The reply holds no recommendation until a view has been recorded. */
  runTriage(alertId: string): Promise<Workspace>;
  assess(alertId: string, body: AssessmentInput): Promise<Workspace>;
  feedback(alertId: string, body: FeedbackInput): Promise<Workspace>;
  note(alertId: string, text: string): Promise<Workspace>;
  evidence(evidenceId: string, opts?: { offset?: number; limit?: number }): Promise<EvidenceSnapshot>;
  status(): Promise<Status>;
  mapping(): Promise<MappingReview>;
  /** Edges and nodes around one node of a graph, as two new handles. */
  neighbours(edgesHandle: string, node: string): Promise<Neighbours>;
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
