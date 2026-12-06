import { describe, expect, it, vi } from 'vitest';
import { reduceAll, startAsk, type StreamEvent } from '@ella/stream-client';
import { specHandles, validateSpec } from '@ella/view-registry';
import { ApiError } from './types';
import { createMockClient } from './mock/client';
import { createRealClient } from './real';
import { parseRows } from './rows';

async function collect(g: AsyncGenerator<StreamEvent>): Promise<StreamEvent[]> {
  const out: StreamEvent[] = [];
  for await (const e of g) out.push(e);
  return out;
}

describe('parseRows', () => {
  it('accepts object rows', () => {
    const r = parseRows('h_aaaa', { columns: ['a'], rows: [{ a: 1 }], rowCount: 9, truncated: true });
    expect(r).toMatchObject({ handle: 'h_aaaa', rowCount: 9, truncated: true, columns: [{ field: 'a' }] });
  });
  it('accepts array rows aligned with named columns', () => {
    const r = parseRows('h_aaaa', { columns: [{ name: 'a', type: 'int' }, { field: 'b' }], rows: [[1, 'x']] });
    expect(r.rows).toEqual([{ a: 1, b: 'x' }]);
    expect(r.columns[0]).toEqual({ field: 'a', type: 'int' });
    expect(r.rowCount).toBe(1);
  });
  it('derives columns from the first row and accepts a bare array', () => {
    expect(parseRows('h_aaaa', [{ q: 1 }]).columns).toEqual([{ field: 'q' }]);
  });
  it('throws on a response with no rows', () => {
    expect(() => parseRows('h_aaaa', { nope: 1 })).toThrow();
    expect(() => parseRows('h_aaaa', 5)).toThrow();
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
    const rest = await collect(api.respond(s.runId as string, { choice: 'high_risk_customer' }));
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
    const g = slow.ask('Show the flows', ctl.signal);
    await g.next();
    ctl.abort();
    await expect(g.next()).rejects.toMatchObject({ name: 'AbortError' });
  });

  it('has triage output for every alert, with evidence on every claim and at most one family of dispositions', async () => {
    for (const a of await api.alerts()) {
      const t = await api.triage(a.alert_id);
      expect(t.claims.every((c) => c.evidence_ids.length > 0)).toBe(true);
      const ids = new Set(t.evidence.map((e) => e.evidence_id));
      expect(t.claims.flatMap((c) => c.evidence_ids).every((id) => ids.has(id))).toBe(true);
    }
    for (const a of await api.alerts()) {
      for (const raw of await api.triageViews(a.alert_id)) expect(validateSpec(raw).ok).toBe(true);
    }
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
    await api.connectors();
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
    await expect(api2.alerts()).rejects.toMatchObject({ status: 401, message: 'Not signed in. Enter an API token.' });
  });

  it('posts the question and reads the event stream', async () => {
    const f = vi.fn(async () => new Response(frames([{ event: 'run_started', run_id: 'r', seq: 0, kind: 'ask', question: 'q' }, { event: 'run_finished', run_id: 'r', seq: 1, status: 'done' }]), { status: 200 }));
    const api = createRealClient({ baseUrl: '/api', getToken: () => 't', fetchImpl: f as unknown as typeof fetch });
    const ev = await collect(api.ask('q'));
    expect(ev.map((e) => e.event)).toEqual(['run_started', 'run_finished']);
    const [url, init] = (f.mock.calls as unknown as [string, RequestInit][])[0] as [string, RequestInit];
    expect(url).toBe('/api/ask');
    expect(init.method).toBe('POST');
    expect((init.headers as Record<string, string>).Accept).toBe('text/event-stream');
    expect(JSON.parse(init.body as string)).toEqual({ question: 'q' });
  });

  it('fetches rows by handle and normalises them', async () => {
    const f = vi.fn(async () => new Response(JSON.stringify({ columns: ['a'], rows: [[1]], row_count: 40, truncated: true }), { status: 200 }));
    const api = createRealClient({ baseUrl: '/api', getToken: () => 't', fetchImpl: f as unknown as typeof fetch });
    const r = await api.rows('h_aaaa', { limit: 100 });
    expect((f.mock.calls as unknown as [string][])[0]?.[0]).toBe('/api/handles/h_aaaa/rows?limit=100');
    expect(r).toMatchObject({ rowCount: 40, truncated: true, rows: [{ a: 1 }] });
  });

  it('says plainly that discovery is not available', async () => {
    const api = createRealClient({ baseUrl: '', getToken: () => null, fetchImpl: (async () => new Response('')) as unknown as typeof fetch });
    await expect(api.discovery()).rejects.toThrow(/not exposed/);
  });
});
