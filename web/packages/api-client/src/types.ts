import type { ExploreApi } from './explore';
import type { StreamEvent } from '@ella/stream-client';
import type { HandleRows } from '@ella/view-registry';
import type { components } from './generated/schema';
import type {
  AcknowledgeInput,
  ActivationResult,
  ApprovalResult,
  BulkAcceptResult,
  CoverageReport,
  Decision,
  DecisionInput,
  DiscoveryRun,
  DiscoveryStartInput,
  KnowledgeBatch,
  KnowledgeConflict,
  KnowledgeCoverage,
  KnowledgeDiff,
  KnowledgeItem,
  KnowledgeQueue,
  KnowledgeRun,
  KnowledgeRunLine,
  KnowledgeStartInput,
  KnowledgeState,
  KnowledgeType,
  MappingDiff,
  MappingVersion,
  Proposal,
  QaRecord,
  QaReviewInput,
  ReportKind,
  ShadowComparison,
  ShadowPolicy,
  ShadowRelease,
  ShadowReport,
  ShadowStartInput,
} from './sources';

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
export type WhoAmI = S['WhoAmI'];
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
export type TriageViews = S['TriageViews'];
export type TriageViewSlot = S['TriageViewSlot'];
export type RecommendationPanel = S['RecommendationPanel'];
export type ConfidenceInfo = S['ConfidenceInfo'];
export type IndicatorStatus = S['IndicatorStatus'];
export type TraceStep = S['TraceStep'];
export type ClaimCheck = S['ClaimCheck'];
export type ChallengeResult = S['ChallengeResult'];
export type RationaleText = S['RationaleText'];
export type PromoteResult = S['PromoteResult'];
export type Investigation = S['Investigation'];
export type InvSummary = S['InvSummary'];
export type InvItem = S['InvItem'];
export type InvAnnotation = S['InvAnnotation'];
export type InvPin = S['InvPin'];
export type NarrativeExport = S['NarrativeExport'];
export type GovernanceSummary = S['GovernanceSummary'];
export type GovChart = S['GovChart'];
/** Fields a person fills in to define a term. The server validates and compiles them. */
export interface ConceptDraft {
  id: string;
  entity: string;
  label: string;
  synonyms: string[];
  description: string;
  expr: Record<string, unknown>;
}
export interface ConceptPreview {
  count: number;
  text: string;
  params: Record<string, unknown>;
  tests: { ok: boolean }[];
}
export interface ConceptRecord {
  id: string;
  version: number;
  scope: 'personal' | 'shared';
  status: string;
  label: string;
  basis: string;
  author: string;
}
export interface ReplayResult {
  run_id: string;
  match: boolean;
  output_sha256?: string;
  /** Set when a mismatch is because the free-text pipeline or its qualification changed since the run. */
  code?: 'free_text_policy_changed';
  why?: string;
}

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

export interface ApiClient extends ExploreApi {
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
  /** Who the token belongs to and what that person may do. The screens use it to show an action as unavailable; the server still refuses it. */
  whoami(): Promise<WhoAmI>;
  /** Administrator. Acknowledges exactly the write privileges listed, with a reason and an expiry in days. */
  acknowledgePrivilege(connectorId: string, input: AcknowledgeInput): Promise<Connector>;
  /** Administrator. The source is blocked again at once. */
  revokePrivilege(connectorId: string, reason: string): Promise<Connector>;
  mapping(): Promise<MappingReview>;
  /** Edges and nodes around one node of a graph, as two new handles. */
  neighbours(edgesHandle: string, node: string): Promise<Neighbours>;
  /** Flows, timeline, network and records for an alert, as view specs over result handles. */
  views(alertId: string): Promise<TriageViews>;
  /** The full recommendation panel. The server refuses until the analyst has recorded a view. */
  panel(alertId: string): Promise<RecommendationPanel>;
  /** A devil's-advocate pass on the same evidence. Nothing is stored. */
  challenge(alertId: string, runId: string): Promise<ChallengeResult>;
  /** Runs the stored run again with the pinned model and compares the bytes. */
  replay(runId: string): Promise<ReplayResult>;
  /** Plain text for a case note. The call is audited; the caller puts it on the clipboard. */
  rationale(alertId: string): Promise<RationaleText>;
  /** Opens an investigation with the alert's evidence and views pinned. Asking again returns it. */
  promote(alertId: string): Promise<PromoteResult>;
  investigations(): Promise<InvSummary[]>;
  investigation(id: string): Promise<Investigation>;
  createInvestigation(title: string): Promise<Investigation>;
  pin(id: string, body: InvPin): Promise<Investigation>;
  unpin(id: string, itemId: number): Promise<Investigation>;
  moveItem(id: string, itemId: number, direction: 'up' | 'down'): Promise<Investigation>;
  annotate(id: string, text: string, itemId?: number | null): Promise<Investigation>;
  /** A draft narrative as plain text. The server audits each call; the browser downloads or copies it. */
  exportNarrative(id: string): Promise<NarrativeExport>;
  governance(): Promise<GovernanceSummary>;
  previewConcept(d: ConceptDraft): Promise<ConceptPreview>;
  /** A new personal draft version. Usable straight away and labelled as a draft. */
  saveConceptDraft(d: ConceptDraft): Promise<ConceptRecord>;
  /** Copies a personal draft to a shared draft and submits it. An approver other than the author has to approve it. */
  submitForSharing(id: string, version: number, owner: string): Promise<ConceptRecord>;
  /** A personal draft as written, for editing. This is the raw view, which the server audits. */
  concept(id: string): Promise<ConceptDraft & { version: number; status: string }>;
  /** Dataset field names, for the definition form. */
  fieldsByEntity(): Promise<Record<string, string[]>>;

  // ---- source discovery (docs/adr/0060 to 0064) -------------------------------------------------
  discoveryRuns(connectorId?: string): Promise<DiscoveryRun[]>;
  /** Administrator. Reads the source through its read-only connector. */
  discoveryStart(input: DiscoveryStartInput): Promise<DiscoveryRun>;
  discoveryRun(runId: string): Promise<DiscoveryRun>;
  discoveryProposals(runId: string): Promise<Proposal[]>;
  discoveryDecide(runId: string, input: DecisionInput): Promise<Decision>;
  discoveryBulkAccept(runId: string, minConfidence: number, qaSize?: number): Promise<BulkAcceptResult>;
  discoveryConfirmQa(runId: string): Promise<QaRecord>;
  discoveryDiff(runId: string): Promise<MappingDiff>;
  /** Approver role, and not the person who started the run or decided on it. */
  discoveryApprove(runId: string, note: string): Promise<ApprovalResult>;
  discoveryCoverage(runId: string): Promise<CoverageReport>;
  /** The CSV text of a report. The caller turns it into a download. */
  discoveryReport(runId: string, kind: ReportKind): Promise<string>;
  discoveryVersions(connectorId: string): Promise<MappingVersion[]>;
  /** Administrator. */
  discoveryActivate(connectorId: string, version: string): Promise<ActivationResult>;
  discoveryDeactivate(connectorId: string): Promise<{ connector_id: string; state: string }>;

  // ---- releases and shadow mode (docs/adr/0130, 0131) -------------------------------------------
  shadowPolicy(): Promise<ShadowPolicy>;
  shadowReleases(connectorId?: string): Promise<ShadowRelease[]>;
  shadowRelease(releaseId: string): Promise<ShadowRelease>;
  /** Administrator. A draft release of an approved version. */
  shadowCreate(connectorId: string, version: string, note?: string): Promise<ShadowRelease>;
  /** Administrator. Starts answering a sample of real asks with the mapping, next to the current path. */
  shadowStart(releaseId: string, input: ShadowStartInput): Promise<ShadowRelease>;
  shadowRate(releaseId: string, sampleRate: number): Promise<ShadowRelease>;
  shadowReport(releaseId: string): Promise<ShadowReport>;
  shadowComparisons(releaseId: string, outcome?: 'agree' | 'disagree' | 'reference_error'): Promise<ShadowComparison[]>;
  /** Approver, and not the author of the mapping or anyone who reviewed it. */
  shadowPromote(releaseId: string, note?: string): Promise<ShadowRelease>;
  /** Administrator. A live release is unbound. */
  shadowRetire(releaseId: string, reason: string): Promise<ShadowRelease>;

  // ---- knowledge bootstrap (docs/adr/0050 to 0053) ----------------------------------------------
  knowledgeRuns(): Promise<KnowledgeRunLine[]>;
  knowledgeStart(input: KnowledgeStartInput): Promise<KnowledgeRun>;
  knowledgeRun(runId: string): Promise<KnowledgeRun>;
  knowledgeQueue(
    runId: string,
    filter?: { type?: KnowledgeType; tier?: 'A' | 'B' | 'C'; state?: KnowledgeState | 'all'; conflictsOnly?: boolean },
  ): Promise<KnowledgeQueue>;
  knowledgeItem(itemId: string): Promise<KnowledgeItem>;
  knowledgeAccept(itemId: string, edits?: Record<string, unknown>): Promise<KnowledgeItem>;
  knowledgeReject(itemId: string, reason: string): Promise<KnowledgeItem>;
  knowledgeBatches(runId: string): Promise<KnowledgeBatch[]>;
  /** Freezes the batch and draws the QA sample. Asking again returns the same sample. */
  knowledgeSample(batchId: string): Promise<KnowledgeBatch>;
  knowledgeQa(batchId: string, reviews: QaReviewInput[]): Promise<KnowledgeBatch>;
  knowledgeAcceptBatch(batchId: string): Promise<KnowledgeBatch>;
  knowledgeConflicts(runId: string): Promise<KnowledgeConflict[]>;
  /** Approver or administrator. */
  knowledgeResolve(conflictId: string, decision: 'code' | 'document' | 'other', note: string): Promise<KnowledgeConflict>;
  knowledgeCoverage(runId: string): Promise<KnowledgeCoverage>;
  knowledgeDiff(runId: string): Promise<KnowledgeDiff>;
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
