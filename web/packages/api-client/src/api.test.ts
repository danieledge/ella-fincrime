import { describe, expect, it, vi } from 'vitest';
import { reduceAll, startAsk, type StreamEvent } from '@ella/stream-client';
import { specHandles, validateSpec } from '@ella/view-registry';
import { ApiError } from './types';
import { createMockClient } from './mock/client';
import { createRealClient } from './real';
import { parsePage, toHandleRows } from './rows';

async function collect(g: AsyncGenerator<StreamEvent>): Promise<StreamEvent[]> {
  const out: StreamEvent[] = [];
  for await (const e of g) out.push(e);
  return out;
}

describe('rows parsing', () => {
  const page = {
    handle: 'h_aaaa',
    view: 'masked',
    offset: 0,
    limit: 200,
    row_count: 9,
    columns: [{ name: 'a', role: 'id', type: 'text', surrogate: 'ACCT' }],
    rows: [{ a: 'ACCT_1' }],
  };
  it('keeps the role and says when the result is longer than what was loaded', () => {
    const r = toHandleRows('h_aaaa', [parsePage(page)]);
    expect(r).toMatchObject({ rowCount: 9, truncated: true, columns: [{ field: 'a', role: 'id' }] });
  });
  it('joins pages in order', () => {
    const r = toHandleRows('h_aaaa', [parsePage({ ...page, row_count: 2 }), parsePage({ ...page, offset: 1, row_count: 2, rows: [{ a: 'ACCT_2' }] })]);
    expect(r.rows).toEqual([{ a: 'ACCT_1' }, { a: 'ACCT_2' }]);
    expect(r.truncated).toBe(false);
  });
  it('throws on a response that is not the documented shape', () => {
    expect(() => parsePage({ nope: 1 })).toThrow();
    expect(() => parsePage(5)).toThrow();
  });
});

describe('mock client', () => {
  const api = createMockClient({ delayMs: 0 });

  it.each([
    ['Show the flows through ACCT_A', ['stat-tiles', 'sankey', 'timeseries', 'table']],
    ['Who shares an address with PERSON_001?', ['graph', 'table']],
    ['Compare ACCT_A with its peer group', ['distribution', 'comparison']],
  ])('answers "%s" with valid specs whose handles all resolve', async (q, kinds) => {
    const s = reduceAll(await collect(api.ask(q)), startAsk(q));
    expect(s.status).toBe('done');
    expect(s.text).toMatch(/\[EV-[0-9a-f]{16}\]/);
    const specs = s.specs.map((x) => validateSpec(x));
    expect(specs.every((x) => x.ok)).toBe(true);
    expect(specs.map((x) => (x.ok ? x.spec.kind : '?'))).toEqual(kinds);
    for (const sp of specs) {
      if (!sp.ok) continue;
      for (const h of specHandles(sp.spec)) {
        const r = await api.rows(h);
        expect(r.rows.length).toBeGreaterThan(0);
      }
    }
  });

  it('numbers events from zero with no gaps', async () => {
    const ev = await collect(api.ask('Show the flows'));
    expect(ev.map((e) => e.seq)).toEqual(ev.map((_, i) => i));
  });

  it('pauses on an ambiguity and carries on when answered, in the same run', async () => {
    const first = await collect(api.ask('Which customers are high-risk?'));
    let s = reduceAll(first, startAsk('Which customers are high-risk?'));
    expect(s.status).toBe('waiting');
    expect(s.ambiguity?.candidates).toHaveLength(2);
    const rest = await collect(api.respond(s.runId as string, { choice: 'shared:high_risk_customer@2' }));
    expect(rest[0]?.seq).toBe(first.length);
    s = reduceAll(rest, { ...s, status: 'running', ambiguity: null });
    expect(s.status).toBe('done');
    expect(s.duplicates).toBe(0);
    expect(s.gaps).toBe(0);
    expect(s.text).toContain('High-risk customer');
  });

  it('refuses to resume a run that is not waiting', async () => {
    const ev = await collect(api.respond('run_nope', { choice: 'x' }));
    expect(ev[0]?.event).toBe('error');
  });

  it('is deterministic', async () => {
    const a = await collect(createMockClient({ delayMs: 0 }).ask('Show the flows'));
    const b = await collect(createMockClient({ delayMs: 0 }).ask('Show the flows'));
    expect(a).toEqual(b);
  });

  it('rejects an unknown handle', async () => {
    await expect(api.rows('h_nope')).rejects.toBeInstanceOf(ApiError);
  });

  it('stops when aborted', async () => {
    const slow = createMockClient({ delayMs: 20 });
    const ctl = new AbortController();
    const g = slow.ask('Show the flows', { signal: ctl.signal });
    await g.next();
    ctl.abort();
    await expect(g.next()).rejects.toMatchObject({ name: 'AbortError' });
  });

  it('offers a triage run for every alert, with evidence on every claim', async () => {
    for (const a of await api.alerts()) {
      const w = await api.runTriage(a.alert_id);
      expect(w.claims.every((c) => c.evidence_ids.length > 0)).toBe(true);
      const ids = new Set(w.evidence.map((e) => e.evidence_id));
      expect(w.claims.flatMap((c) => c.evidence_ids).every((id) => ids.has(id))).toBe(true);
    }
  });

  it('withholds the recommendation until the analyst has recorded a view', async () => {
    const c = createMockClient({ delayMs: 0 });
    const id = (await c.alerts())[0]?.alert_id as string;
    const before = await c.runTriage(id);
    expect(before.revealed).toBe(false);
    expect(before.recommendation).toBeNull();
    await expect(c.feedback(id, { run_id: before.run?.run_id ?? '', independent_review: true })).rejects.toMatchObject({ status: 409 });
    const after = await c.assess(id, { run_id: before.run?.run_id ?? '', view: 'ESCALATE', reason: 'Matches the pattern.' });
    expect(after.revealed).toBe(true);
    expect(after.recommendation).not.toBeNull();
    await expect(c.assess(id, { run_id: before.run?.run_id ?? '', view: 'ESCALATE', reason: 'again' })).rejects.toMatchObject({ status: 409 });
  });

  it('adds new links when a graph node is expanded', async () => {
    const r = await api.neighbours('h_net1e', 'PERSON_001');
    expect((await api.rows(r.edges)).rows.length).toBe(r.edge_count);
  });

  it('reports a source with an acknowledged write-access warning', async () => {
    const st = await api.status();
    expect(st.connectors.some((c) => c.state === 'acknowledged' && c.write_access)).toBe(true);
  });
});

describe('real client', () => {
  const frames = (events: object[]) =>
    new ReadableStream<Uint8Array>({
      start(c) {
        const enc = new TextEncoder();
        for (const e of events as { event: string }[]) c.enqueue(enc.encode(`event: ${e.event}\ndata: ${JSON.stringify(e)}\n\n`));
        c.close();
      },
    });

  it('sends the bearer token and never a write verb', async () => {
    const f = vi.fn(async () => new Response(JSON.stringify([]), { status: 200 }));
    const api = createRealClient({ baseUrl: '/api/', getToken: () => 'tok-123', fetchImpl: f as unknown as typeof fetch });
    await api.alerts();
    await api.status();
    const calls = f.mock.calls as unknown as [string, RequestInit][];
    expect(calls[0]?.[0]).toBe('/api/alerts');
    expect((calls[0]?.[1].headers as Record<string, string>).Authorization).toBe('Bearer tok-123');
    expect(calls.every(([, i]) => !/^(PUT|PATCH|DELETE)$/.test(i.method ?? 'GET'))).toBe(true);
  });

  it('sends no Authorization header without a token', async () => {
    const f = vi.fn(async () => new Response('[]', { status: 200 }));
    const api = createRealClient({ baseUrl: '/api', getToken: () => null, fetchImpl: f as unknown as typeof fetch });
    await api.alerts();
    const calls = f.mock.calls as unknown as [string, RequestInit][];
    expect((calls[0]?.[1].headers as Record<string, string>).Authorization).toBeUndefined();
  });

  it('turns HTTP errors into messages a person can read', async () => {
    const f = async () => new Response(JSON.stringify({ detail: 'raw alert fields need the investigator role' }), { status: 403 });
    const api = createRealClient({ baseUrl: '', getToken: () => 't', fetchImpl: f as unknown as typeof fetch });
    await expect(api.alerts()).rejects.toMatchObject({ status: 403, message: 'raw alert fields need the investigator role' });
    const g = async () => new Response('nope', { status: 401 });
    const api2 = createRealClient({ baseUrl: '', getToken: () => null, fetchImpl: g as unknown as typeof fetch });
    await expect(api2.alerts()).rejects.toMatchObject({ status: 401, message: 'Not signed in, or the token was not accepted. Check the API token.' });
  });

  it('posts the question and reads the event stream', async () => {
    const f = vi.fn(async () => new Response(frames([{ event: 'run_started', run_id: 'r', seq: 0, kind: 'ask', question: 'q' }, { event: 'run_finished', run_id: 'r', seq: 1, status: 'done', answer: null, handles: [], assumptions: [], assumption: false, followups: [], queries: [], evidence: [] }]), { status: 200 }));
    const api = createRealClient({ baseUrl: '/api', getToken: () => 't', fetchImpl: f as unknown as typeof fetch });
    const ev = await collect(api.ask('q'));
    expect(ev.map((e) => e.event)).toEqual(['run_started', 'run_finished']);
    const [url, init] = (f.mock.calls as unknown as [string, RequestInit][])[0] as [string, RequestInit];
    expect(url).toBe('/api/ask');
    expect(init.method).toBe('POST');
    expect((init.headers as Record<string, string>).Accept).toBe('text/event-stream');
    expect(JSON.parse(init.body as string)).toEqual({ question: 'q' });
  });

  it('fetches rows by handle and pages through the result', async () => {
    const col = [{ name: 'a', role: 'id', type: 'text', surrogate: '' }];
    const f = vi.fn(async (u: string) => {
      const off = Number(new URL(u, 'http://x').searchParams.get('offset'));
      const rows = off === 0 ? Array.from({ length: 200 }, (_, i) => ({ a: `r${i}` })) : [{ a: 'last' }];
      return new Response(JSON.stringify({ handle: 'h_aaaa', view: 'masked', offset: off, limit: 200, row_count: 201, columns: col, rows }), { status: 200 });
    });
    const api = createRealClient({ baseUrl: '/api', getToken: () => 't', fetchImpl: f as unknown as typeof fetch });
    const r = await api.rows('h_aaaa');
    expect(f).toHaveBeenCalledTimes(2);
    expect(r).toMatchObject({ rowCount: 201, truncated: false });
    expect(r.rows).toHaveLength(201);
  });

  it('sends the previous run id with a follow-up', async () => {
    const f = vi.fn(async () => new Response(frames([]), { status: 200 }));
    const api = createRealClient({ baseUrl: '/api', getToken: () => 't', fetchImpl: f as unknown as typeof fetch });
    await collect(api.ask('Show those as a graph', { previousRunId: 'run_1' }));
    const init = (f.mock.calls as unknown as [string, RequestInit][])[0]?.[1] as RequestInit;
    expect(JSON.parse(init.body as string)).toEqual({ question: 'Show those as a graph', previous_run_id: 'run_1' });
  });

  it('posts to the neighbours endpoint and nothing else writes', async () => {
    const f = vi.fn(async () => new Response(JSON.stringify({ nodes: 'h_n', edges: 'h_e', node_count: 1, edge_count: 1, evidence_id: 'EV-1' }), { status: 200 }));
    const api = createRealClient({ baseUrl: '/api', getToken: () => 't', fetchImpl: f as unknown as typeof fetch });
    await api.neighbours('h_abcd', 'ACCT_1');
    const [url, init] = (f.mock.calls as unknown as [string, RequestInit][])[0] as [string, RequestInit];
    expect(url).toBe('/api/handles/h_abcd/neighbours');
    expect(JSON.parse(init.body as string)).toEqual({ node: 'ACCT_1' });
  });
});
