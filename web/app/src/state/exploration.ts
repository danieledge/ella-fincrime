import { create } from 'zustand';
import type { ApiClient, ExploreEvent, ExploreFinding, ExploreStartInput, HuntResult } from '@ella/api-client';
import type { ViewSpec } from '@ella/view-registry';

export interface TableNode {
  name: string;
  rows: number | null;
  columns: { name: string; class: string }[] | null;
}

export type LogEntry =
  | { kind: 'query'; seq: number; id: string; handle: string; text: string; rows: number }
  | { kind: 'refusal'; seq: number; tool: string; code: string; reason: string };

export interface Seen {
  seq: number;
  tool: string;
  status: string;
  summary: string;
  handle: string;
  text: string;
}

export interface Digest {
  tables: TableNode[];
  plan: string;
  log: LogEntry[];
  views: ViewSpec[];
  findings: ExploreFinding[];
  seen: Seen[];
  budget: { used: Record<string, number>; limits: Record<string, number> } | null;
  answer: string;
  status: string;
  detail: string;
}

export const emptyDigest = (): Digest => ({
  tables: [], plan: '', log: [], views: [], findings: [], seen: [], budget: null, answer: '', status: 'running', detail: '',
});

/** What the screen draws, from the events in order. Pure, so a replay draws the same thing. */
export function applyEvent(d: Digest, e: ExploreEvent): Digest {
  switch (e.event) {
    case 'schema': {
      const known = new Map(d.tables.map((t) => [t.name, t]));
      for (const s of e.sources) for (const o of s.objects) known.set(o.name, { name: o.name, rows: o.rows, columns: known.get(o.name)?.columns ?? null });
      return { ...d, tables: [...known.values()] };
    }
    case 'schema_object': {
      const next = { name: e.object, rows: e.rows, columns: e.columns };
      return { ...d, tables: d.tables.some((t) => t.name === e.object) ? d.tables.map((t) => (t.name === e.object ? next : t)) : [...d.tables, next] };
    }
    case 'plan':
      return { ...d, plan: e.steps };
    case 'query':
      return { ...d, log: [...d.log, { kind: 'query', seq: e.seq, id: e.query_id, handle: e.handle, text: e.text, rows: e.row_count }] };
    case 'refusal':
      return { ...d, log: [...d.log, { kind: 'refusal', seq: e.seq, tool: e.tool, code: e.code, reason: e.reason }] };
    case 'view':
      return { ...d, views: [...d.views, e.spec] };
    case 'finding':
      return { ...d, findings: [...d.findings.filter((f) => f.id !== e.finding.id), e.finding] };
    case 'tool_result':
      return { ...d, seen: [...d.seen, { seq: e.seq, tool: e.tool, status: e.status, summary: e.summary, handle: e.handle, text: e.model_saw }] };
    case 'budget':
      return { ...d, budget: { used: e.used, limits: e.limits } };
    case 'run_finished':
      return { ...d, answer: e.answer, status: e.status, detail: e.detail };
    case 'run_failed':
      return { ...d, status: 'failed', detail: e.reason };
    default:
      return d;
  }
}

interface Store {
  runId: string | null;
  useCase: string;
  modelId: string;
  digest: Digest | null;
  streaming: boolean;
  error: string;
  hunt: HuntResult | null;
  setHunt(h: HuntResult | null): void;
  start(api: ApiClient, input: ExploreStartInput): Promise<void>;
  open(api: ApiClient, runId: string): Promise<void>;
  reset(): void;
}

let controller: AbortController | null = null;

export const useExploration = create<Store>((set, get) => {
  async function pump(stream: AsyncGenerator<ExploreEvent>, signal: AbortSignal, after = -1) {
    let last = after;
    try {
      for await (const e of stream) {
        if (signal.aborted) return;
        if (e.seq <= last) continue;
        last = e.seq;
        set((s) => ({ runId: e.run_id, digest: applyEvent(s.digest ?? emptyDigest(), e) }));
      }
    } catch (err) {
      if (!signal.aborted) set({ error: err instanceof Error ? err.message : 'the stream failed' });
    } finally {
      if (!signal.aborted) set({ streaming: false });
    }
  }

  const begin = () => {
    controller?.abort();
    controller = new AbortController();
    return controller.signal;
  };

  return {
    runId: null,
    useCase: 'explore',
    modelId: '',
    digest: null,
    streaming: false,
    error: '',
    hunt: null,
    setHunt: (hunt) => set({ hunt }),
    async start(api, input) {
      const signal = begin();
      set({ runId: null, useCase: input.use_case, modelId: '', digest: emptyDigest(), streaming: true, error: '' });
      const done = pump(api.exploreStart(input, signal), signal);
      // The model's name is on the run record, not on the events.
      const named = (async () => {
        for (let i = 0; i < 50 && !signal.aborted && !get().modelId; i++) {
          const id = get().runId;
          if (id) {
            const r = await api.exploreRun(id).catch(() => null);
            if (r && !signal.aborted) set({ modelId: r.run.model_id });
            return;
          }
          await new Promise((r) => setTimeout(r, 100));
        }
      })();
      await Promise.all([done, named]);
    },
    async open(api, runId) {
      const signal = begin();
      set({ runId, digest: emptyDigest(), streaming: false, error: '' });
      try {
        const r = await api.exploreRun(runId);
        if (signal.aborted) return;
        let d = emptyDigest();
        for (const e of r.events) d = applyEvent(d, e);
        set({ digest: r.run.status === 'running' ? d : { ...d, status: r.run.status }, useCase: r.run.use_case, modelId: r.run.model_id });
        if (r.run.status === 'running') {
          const after = r.events.at(-1)?.seq ?? -1;
          set({ streaming: true });
          await pump(api.exploreFollow(runId, after, signal), signal, after);
        }
      } catch (err) {
        if (!signal.aborted) set({ error: err instanceof Error ? err.message : 'the run could not be read' });
      }
    },
    reset() {
      controller?.abort();
      set({ runId: null, useCase: 'explore', modelId: '', digest: null, streaming: false, error: '', hunt: null });
    },
  };
});
