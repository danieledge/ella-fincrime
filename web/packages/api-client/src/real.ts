import { readEvents, type StreamEvent } from '@ella/stream-client';
import type { HandleRows } from '@ella/view-registry';
import { parsePage, toHandleRows } from './rows';
import {
  ApiError,
  type Alert,
  type ApiClient,
  type AskOptions,
  type AssessmentInput,
  type EvidenceSnapshot,
  type FeedbackInput,
  type MappingReview,
  type Neighbours,
  type RespondBody,
  type RowsOptions,
  type Status,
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

  const enc = encodeURIComponent;
  const ws = (alertId: string) => `/triage/${enc(alertId)}`;

  return {
    mode: 'real',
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
    mapping: () => json<MappingReview>('/mapping'),
    neighbours: (edges, node) => post<Neighbours>(`/handles/${enc(edges)}/neighbours`, { node }),
  };
}
