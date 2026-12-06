import { readEvents, type StreamEvent } from '@ella/stream-client';
import type { HandleRows } from '@ella/view-registry';
import { parseRows } from './rows';
import {
  ApiError,
  type Alert,
  type ApiClient,
  type Connector,
  type DiscoveryProposal,
  type RespondBody,
  type RowsOptions,
  type TriageOutput,
} from './types';

export interface RealOptions {
  baseUrl: string;
  /** Called per request. The token comes from the sign-in field, never from source code. */
  getToken: () => string | null;
  fetchImpl?: typeof fetch;
}

const MESSAGES: Record<number, string> = {
  401: 'Not signed in. Enter an API token.',
  403: 'Your role does not allow this.',
  404: 'Not found.',
  409: 'The server refused this because of a conflict.',
  422: 'The server could not process this request.',
  503: 'A data source is blocked. An administrator has to review its access.',
};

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
    } catch {
      /* body was not JSON */
    }
    throw new ApiError(detail || MESSAGES[res.status] || `Request failed (${res.status}).`, res.status);
  }

  async function json<T>(path: string, init?: RequestInit): Promise<T> {
    const res = await check(await f(url(path), { ...init, headers: headers({ Accept: 'application/json', ...(init?.headers as Record<string, string>) }) }));
    return (await res.json()) as T;
  }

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

  return {
    mode: 'real',
    ask: (question, signal) => stream('/ask', { question }, signal),
    respond: (runId, body: RespondBody, signal) => stream(`/ask/${encodeURIComponent(runId)}/respond`, body, signal),
    async rows(handle: string, o?: RowsOptions): Promise<HandleRows> {
      const q = o?.limit ? `?limit=${o.limit}` : '';
      const raw = await json<unknown>(`/handles/${encodeURIComponent(handle)}/rows${q}`, { signal: o?.signal });
      return parseRows(handle, raw);
    },
    alerts: () => json<Alert[]>('/alerts'),
    async triage(alertId: string): Promise<TriageOutput> {
      return json<TriageOutput>(`/triage/${encodeURIComponent(alertId)}`, { method: 'POST' });
    },
    async triageViews() {
      return [];
    },
    connectors: () => json<Connector[]>('/connectors'),
    async discovery(): Promise<DiscoveryProposal> {
      throw new ApiError('Source discovery is not exposed by the API yet.', 501);
    },
  };
}
