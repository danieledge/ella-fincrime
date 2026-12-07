import { SseParser, readEvents, type StreamEvent } from '@ella/stream-client';
import type { HandleRows } from '@ella/view-registry';
import type { ExploreConcept, ExploreEvent, ExploreReplay, ExploreRun, ExploreSource, ExploreUseCase, HuntResult } from './explore';
import { parsePage, toHandleRows } from './rows';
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
  MappingDiff,
  MappingVersion,
  Proposal,
  QaRecord,
  ShadowComparison,
  ShadowPolicy,
  ShadowRelease,
  ShadowReport,
  ShadowStartInput,
} from './sources';
import {
  ApiError,
  type Alert,
  type ApiClient,
  type AskOptions,
  type AssessmentInput,
  type ChallengeResult,
  type ConceptDraft,
  type ConceptPreview,
  type ConceptRecord,
  type GovernanceSummary,
  type InvPin,
  type InvSummary,
  type Investigation,
  type NarrativeExport,
  type PromoteResult,
  type RationaleText,
  type RecommendationPanel,
  type ReplayResult,
  type TriageViews,
  type EvidenceSnapshot,
  type FeedbackInput,
  type MappingReview,
  type Neighbours,
  type RespondBody,
  type RowsOptions,
  type Connector,
  type Status,
  type WhoAmI,
  type Workspace,
} from './types';

export interface RealOptions {
  baseUrl: string;
  /** Called per request. The token comes from the sign-in field, never from source code. */
  getToken: () => string | null;
  fetchImpl?: typeof fetch;
}

const MESSAGES: Record<number, string> = {
  401: 'Not signed in, or the token was not accepted. Check the API token.',
  403: 'Your role does not allow this.',
  404: 'Not found.',
  409: 'The server refused this because of a conflict.',
  422: 'The server could not process this request.',
  503: 'A data source is blocked. An administrator has to review its access.',
};

/** The API's own page size limit for rows. */
const PAGE = 200;
/** The most rows one widget loads. A result with more is shown as truncated. */
const MAX_ROWS = 1000;

/** Talks to services/api. GET and POST only; the product never writes to a source. */
export function createRealClient(opts: RealOptions): ApiClient {
  const f = opts.fetchImpl ?? ((...a: Parameters<typeof fetch>) => fetch(...a));
  const url = (p: string) => `${opts.baseUrl.replace(/\/$/, '')}${p}`;

  const headers = (extra?: Record<string, string>): Record<string, string> => {
    const h: Record<string, string> = { ...extra };
    const t = opts.getToken();
    if (t) h.Authorization = `Bearer ${t}`;
    return h;
  };

  async function check(res: Response): Promise<Response> {
    if (res.ok) return res;
    let detail = '';
    try {
      const j = (await res.json()) as { detail?: unknown };
      if (typeof j.detail === 'string') detail = j.detail;
      else if (j.detail && typeof j.detail === 'object' && 'detail' in j.detail) detail = String((j.detail as { detail: unknown }).detail);
    } catch {
      /* body was not JSON */
    }
    // A 401 always gets the same plain advice. The server's own wording for it is terse.
    const message = res.status === 401 ? MESSAGES[401] : detail || MESSAGES[res.status] || `Request failed (${res.status}).`;
    throw new ApiError(message ?? `Request failed (${res.status}).`, res.status);
  }

  async function json<T>(path: string, init?: RequestInit): Promise<T> {
    const res = await check(
      await f(url(path), {
        ...init,
        headers: headers({ Accept: 'application/json', ...(init?.headers as Record<string, string>) }),
      }),
    );
    return (await res.json()) as T;
  }

  async function text(path: string): Promise<string> {
    const res = await check(await f(url(path), { headers: headers({ Accept: 'text/csv' }) }));
    return res.text();
  }

  const post = <T>(path: string, body: unknown): Promise<T> =>
    json<T>(path, { method: 'POST', body: JSON.stringify(body), headers: { 'Content-Type': 'application/json' } });

  async function* stream(path: string, body: unknown, signal?: AbortSignal): AsyncGenerator<StreamEvent> {
    const res = await check(
      await f(url(path), {
        method: 'POST',
        headers: headers({ 'Content-Type': 'application/json', Accept: 'text/event-stream' }),
        body: JSON.stringify(body),
        signal,
      }),
    );
    if (!res.body) throw new ApiError('The server sent no stream.', res.status);
    yield* readEvents(res.body);
  }

  /** Exploration events have their own names, so they are read frame by frame here. */
  async function* explore(path: string, init: RequestInit): AsyncGenerator<ExploreEvent> {
    const res = await check(
      await f(url(path), { ...init, headers: headers({ ...(init.headers as Record<string, string>), Accept: 'text/event-stream' }) }),
    );
    if (!res.body) throw new ApiError('The server sent no stream.', res.status);
    const reader = res.body.getReader();
    const dec = new TextDecoder();
    const parser = new SseParser();
    try {
      for (;;) {
        const { done, value } = await reader.read();
        const frames = done ? parser.flush() : parser.push(dec.decode(value, { stream: true }));
        for (const frame of frames) yield JSON.parse(frame.data) as ExploreEvent;
        if (done) return;
      }
    } finally {
      reader.releaseLock();
    }
  }

  const enc = encodeURIComponent;
  const ws = (alertId: string) => `/triage/${enc(alertId)}`;

  return {
    mode: 'real',
    exploreSources: () => json<ExploreSource[]>('/explore/sources'),
    exploreUseCases: () => json<ExploreUseCase[]>('/explore/use-cases'),
    exploreStart: (input, signal) =>
      explore('/explore/runs', { method: 'POST', body: JSON.stringify(input), headers: { 'Content-Type': 'application/json' }, signal }),
    exploreRuns: () => json<ExploreRun[]>('/explore/runs'),
    exploreRun: (id) => json<ExploreReplay>(`/explore/runs/${enc(id)}`),
    exploreFollow: (id, after, signal) => explore(`/explore/runs/${enc(id)}/stream?after=${after}`, { signal }),
    explorePromote: (runId, findingId, scope) =>
      post<ExploreConcept>(`/explore/runs/${enc(runId)}/findings/${enc(findingId)}/promote`, { scope }),
    exploreConcepts: () => json<ExploreConcept[]>('/explore/concepts'),
    exploreDecide: (action, id, version) => post<ExploreConcept>(`/explore/concepts/${enc(id)}/versions/${version}/${action}`, undefined),
    exploreHunt: (input) => post<HuntResult>('/explore/hunts', input),
    ask: (question, o?: AskOptions) =>
      stream('/ask', { question, ...(o?.previousRunId ? { previous_run_id: o.previousRunId } : {}) }, o?.signal),
    respond: (runId, body: RespondBody, signal) => stream(`/ask/${enc(runId)}/respond`, body, signal),
    async rows(handle: string, o?: RowsOptions): Promise<HandleRows> {
      const want = Math.min(o?.limit ?? MAX_ROWS, MAX_ROWS);
      const pages = [] as ReturnType<typeof parsePage>[];
      let offset = 0;
      for (;;) {
        const limit = Math.min(PAGE, want - offset);
        const raw = await json<unknown>(`/handles/${enc(handle)}/rows?offset=${offset}&limit=${limit}`, { signal: o?.signal });
        const page = parsePage(raw);
        pages.push(page);
        offset += page.rows.length;
        if (page.rows.length === 0 || offset >= page.row_count || offset >= want) break;
      }
      return toHandleRows(handle, pages);
    },
    alerts: () => json<Alert[]>('/alerts'),
    workspace: (id) => json<Workspace>(`${ws(id)}/workspace`),
    runTriage: (id) => post<Workspace>(`${ws(id)}/run`, undefined),
    assess: (id, body: AssessmentInput) => post<Workspace>(`${ws(id)}/assessment`, body),
    feedback: (id, body: FeedbackInput) => post<Workspace>(`${ws(id)}/feedback`, body),
    note: (id, text) => post<Workspace>(`${ws(id)}/notes`, { text }),
    evidence: (id, o) =>
      json<EvidenceSnapshot>(`/evidence/${enc(id)}?offset=${o?.offset ?? 0}&limit=${o?.limit ?? 50}`),
    status: () => json<Status>('/status'),
    whoami: () => json<WhoAmI>('/whoami'),
    acknowledgePrivilege: (cid, input: AcknowledgeInput) => post<Connector>(`/connectors/${enc(cid)}/privilege-acknowledgement`, input),
    revokePrivilege: (cid, reason) => post<Connector>(`/connectors/${enc(cid)}/privilege-acknowledgement/revoke`, { reason }),
    mapping: () => json<MappingReview>('/mapping'),
    neighbours: (edges, node) => post<Neighbours>(`/handles/${enc(edges)}/neighbours`, { node }),
    views: (id) => json<TriageViews>(`${ws(id)}/views`),
    panel: (id) => json<RecommendationPanel>(`${ws(id)}/panel`),
    challenge: (id, runId) => post<ChallengeResult>(`${ws(id)}/challenge`, { run_id: runId }),
    async replay(runId): Promise<ReplayResult> {
      // A replay that does not match comes back as 409 with the comparison in the body. That is a
      // result, not a failure of the request, so it is read here instead of thrown.
      const res = await f(url(`/runs/${enc(runId)}/replay`), { headers: headers({ Accept: 'application/json' }) });
      if (res.status === 409) {
        const j = (await res.json().catch(() => ({}))) as { detail?: { match?: boolean; code?: string; why?: string } };
        if (j.detail && j.detail.match === false) {
          const changed = j.detail.code === 'free_text_policy_changed';
          return { run_id: runId, match: false, ...(changed ? { code: 'free_text_policy_changed' as const, why: j.detail.why } : {}) };
        }
      }
      return (await (await check(res)).json()) as ReplayResult;
    },
    rationale: (id) => post<RationaleText>(`${ws(id)}/rationale`, {}),
    promote: (id) => post<PromoteResult>(`${ws(id)}/promote`, undefined),
    investigations: () => json<InvSummary[]>('/investigations'),
    investigation: (id) => json<Investigation>(`/investigations/${enc(id)}`),
    createInvestigation: (title) => post<Investigation>('/investigations', { title }),
    pin: (id, body: InvPin) => post<Investigation>(`/investigations/${enc(id)}/items`, body),
    unpin: (id, itemId) => post<Investigation>(`/investigations/${enc(id)}/items/${itemId}/remove`, undefined),
    moveItem: (id, itemId, direction) => post<Investigation>(`/investigations/${enc(id)}/items/${itemId}/move`, { direction }),
    annotate: (id, text, itemId) => post<Investigation>(`/investigations/${enc(id)}/annotations`, { text, ...(itemId != null ? { item_id: itemId } : {}) }),
    exportNarrative: (id) => post<NarrativeExport>(`/investigations/${enc(id)}/export`, undefined),
    governance: () => json<GovernanceSummary>('/governance'),
    previewConcept: (d: ConceptDraft) => post<ConceptPreview>('/concepts/preview', { scope: 'personal', definition: d }),
    saveConceptDraft: (d: ConceptDraft) => post<ConceptRecord>('/concepts', { scope: 'personal', definition: d }),
    async submitForSharing(id, version, owner) {
      const shared = await json<ConceptRecord>(`/concepts/${enc(id)}/promote?version=${version}&owner=${enc(owner)}`, { method: 'POST' });
      return json<ConceptRecord>(`/concepts/${enc(id)}/versions/${shared.version}/submit`, { method: 'POST' });
    },
    async concept(id) {
      const c = await json<ConceptDraft & { version: number; status: string }>(`/concepts/${enc(id)}?scope=personal&view=raw`);
      return { id: c.id, entity: c.entity, label: c.label, synonyms: c.synonyms, description: c.description, expr: c.expr, version: c.version, status: c.status };
    },
    async fieldsByEntity() {
      const m = await json<{ rows: { dataset: string; canonical_field: string; status: string }[] }>('/mapping');
      const out: Record<string, string[]> = {};
      for (const r of m.rows) if (r.canonical_field && r.status === 'matched') (out[r.dataset] ??= []).push(r.canonical_field);
      return out;
    },

    discoveryRuns: (cid) => json<DiscoveryRun[]>(`/discovery/runs${cid ? `?connector_id=${enc(cid)}` : ''}`),
    discoveryStart: (input: DiscoveryStartInput) => post<DiscoveryRun>('/discovery/runs', input),
    discoveryRun: (id) => json<DiscoveryRun>(`/discovery/runs/${enc(id)}`),
    discoveryProposals: (id) => json<Proposal[]>(`/discovery/runs/${enc(id)}/proposals`),
    discoveryDecide: (id, input: DecisionInput) => post<Decision>(`/discovery/runs/${enc(id)}/decisions`, input),
    discoveryBulkAccept: (id, minConfidence, qaSize = 5) =>
      post<BulkAcceptResult>(`/discovery/runs/${enc(id)}/bulk-accept`, { min_confidence: minConfidence, qa_size: qaSize }),
    discoveryConfirmQa: (id) => post<QaRecord>(`/discovery/runs/${enc(id)}/qa/confirm`, undefined),
    discoveryDiff: (id) => json<MappingDiff>(`/discovery/runs/${enc(id)}/diff`),
    discoveryApprove: (id, note) => post<ApprovalResult>(`/discovery/runs/${enc(id)}/approve`, { note }),
    discoveryCoverage: (id) => json<CoverageReport>(`/discovery/runs/${enc(id)}/coverage`),
    discoveryReport: (id, kind) => text(`/discovery/runs/${enc(id)}/${kind}?format=csv`),
    discoveryVersions: (cid) => json<MappingVersion[]>(`/discovery/connectors/${enc(cid)}/versions`),
    discoveryActivate: (cid, version) => post<ActivationResult>(`/discovery/connectors/${enc(cid)}/versions/${enc(version)}/activate`, undefined),
    discoveryDeactivate: (cid) => post<{ connector_id: string; state: string }>(`/discovery/connectors/${enc(cid)}/deactivate`, undefined),

    shadowPolicy: () => json<ShadowPolicy>('/shadow/policy'),
    shadowReleases: (cid) => json<ShadowRelease[]>(`/shadow/releases${cid ? `?connector_id=${enc(cid)}` : ''}`),
    shadowRelease: (id) => json<ShadowRelease>(`/shadow/releases/${enc(id)}`),
    shadowCreate: (cid, version, note = '') => post<ShadowRelease>('/shadow/releases', { connector_id: cid, version, note }),
    shadowStart: (id, input: ShadowStartInput) => post<ShadowRelease>(`/shadow/releases/${enc(id)}/start`, input),
    shadowRate: (id, rate) => post<ShadowRelease>(`/shadow/releases/${enc(id)}/rate`, { sample_rate: rate }),
    shadowReport: (id) => json<ShadowReport>(`/shadow/releases/${enc(id)}/report`),
    shadowComparisons: (id, outcome) => json<ShadowComparison[]>(`/shadow/releases/${enc(id)}/comparisons${outcome ? `?outcome=${outcome}` : ''}`),
    shadowPromote: (id, note = '') => post<ShadowRelease>(`/shadow/releases/${enc(id)}/promote`, { note }),
    shadowRetire: (id, reason) => post<ShadowRelease>(`/shadow/releases/${enc(id)}/retire`, { reason }),

    knowledgeRuns: () => json<KnowledgeRunLine[]>('/knowledge/runs'),
    knowledgeStart: (input: KnowledgeStartInput) => post<KnowledgeRun>('/knowledge/runs', input),
    knowledgeRun: (id) => json<KnowledgeRun>(`/knowledge/runs/${enc(id)}`),
    knowledgeQueue(id, o) {
      const q = new URLSearchParams();
      if (o?.type) q.set('type', o.type);
      if (o?.tier) q.set('tier', o.tier);
      q.set('state', o?.state ?? 'all');
      if (o?.conflictsOnly) q.set('conflicts_only', 'true');
      return json<KnowledgeQueue>(`/knowledge/runs/${enc(id)}/queue?${q.toString()}`);
    },
    knowledgeItem: (id) => json<KnowledgeItem>(`/knowledge/items/${enc(id)}`),
    knowledgeAccept: (id, edits) => post<KnowledgeItem>(`/knowledge/items/${enc(id)}/accept`, edits ? { edits } : {}),
    knowledgeReject: (id, reason) => post<KnowledgeItem>(`/knowledge/items/${enc(id)}/reject`, { reason }),
    knowledgeBatches: (id) => json<KnowledgeBatch[]>(`/knowledge/runs/${enc(id)}/batches`),
    knowledgeSample: (id) => post<KnowledgeBatch>(`/knowledge/batches/${enc(id)}/sample`, undefined),
    knowledgeQa: (id, reviews) => post<KnowledgeBatch>(`/knowledge/batches/${enc(id)}/qa`, { reviews }),
    knowledgeAcceptBatch: (id) => post<KnowledgeBatch>(`/knowledge/batches/${enc(id)}/accept`, undefined),
    knowledgeConflicts: (id) => json<KnowledgeConflict[]>(`/knowledge/runs/${enc(id)}/conflicts`),
    knowledgeResolve: (id, decision, note) => post<KnowledgeConflict>(`/knowledge/conflicts/${enc(id)}/resolve`, { decision, note }),
    knowledgeCoverage: (id) => json<KnowledgeCoverage>(`/knowledge/runs/${enc(id)}/coverage`),
    knowledgeDiff: (id) => json<KnowledgeDiff>(`/knowledge/runs/${enc(id)}/diff`),
  };
}
