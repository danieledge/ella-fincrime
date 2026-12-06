import { describe, expect, it } from 'vitest';
import { validateSpec } from './validate';

const base = {
  specVersion: '1.0',
  id: 'vs_ab12cd34',
  kind: 'table',
  title: 'Five wholesale customers',
  data: { handle: 'h_7c2e91', rowCount: 5, sampled: false },
  evidence: ['EV-0123456789abcdef'],
  provenance: { runId: 'run_1', node: 'choose_views', engine: 'sql-warehouse' },
  a11y: { summary: 'Table of 5 customers.' },
  body: { columns: [{ field: 'name', label: 'Name' }] },
};

const clone = () => structuredClone(base) as Record<string, unknown>;

describe('validateSpec', () => {
  it('accepts the table example from the README', () => {
    expect(validateSpec(base).ok).toBe(true);
  });

  it('accepts each kind with a minimal body', () => {
    const mk = (kind: string, data: unknown, body: unknown) => ({ ...base, kind, data, body });
    expect(validateSpec(mk('timeseries', { handle: 'h_aaaa' }, { x: 'day', series: [{ field: 'v' }] })).ok).toBe(true);
    expect(validateSpec(mk('sankey', { handle: 'h_aaaa' }, { source: 'a', target: 'b', value: 'v' })).ok).toBe(true);
    expect(validateSpec(mk('graph', { nodes: 'h_aaaa', edges: 'h_bbbb' }, {})).ok).toBe(true);
    expect(validateSpec(mk('distribution', { handle: 'h_aaaa' }, { field: 'v' })).ok).toBe(true);
    expect(validateSpec(mk('comparison', { left: 'h_aaaa', right: 'h_bbbb' }, { attributes: [{ field: 'a' }] })).ok).toBe(true);
    expect(
      validateSpec({ ...base, kind: 'stat-tiles', data: undefined, body: { tiles: [{ label: 'L', handle: 'h_aaaa', field: 'f' }] } }).ok,
    ).toBe(true);
  });

  it('rejects an unknown kind and says so', () => {
    const r = validateSpec({ ...base, kind: 'pie' });
    expect(r.ok).toBe(false);
    if (!r.ok) expect(r.errors[0]).toMatch(/unknown kind "pie"/);
  });

  it.each([
    ['markup in the title', (s: Record<string, unknown>) => (s.title = '<b>x</b>')],
    ['a bad handle', (s: Record<string, unknown>) => (s.data = { handle: 'not-a-handle' })],
    ['a bad evidence id', (s: Record<string, unknown>) => (s.evidence = ['EV-1'])],
    ['a missing a11y summary', (s: Record<string, unknown>) => delete s.a11y],
    ['an extra field in the body', (s: Record<string, unknown>) => ((s.body as Record<string, unknown>).script = 'x')],
    ['an extra top-level field', (s: Record<string, unknown>) => (s.html = '<p>')],
    ['empty columns', (s: Record<string, unknown>) => (s.body = { columns: [] })],
    ['a wrong spec version', (s: Record<string, unknown>) => (s.specVersion = '2.0')],
  ])('rejects %s', (_n, mutate) => {
    const s = clone();
    mutate(s);
    expect(validateSpec(s).ok).toBe(false);
  });

  it('does not throw on junk', () => {
    for (const junk of [null, undefined, 3, 'x', [], {}]) expect(validateSpec(junk).ok).toBe(false);
  });

  it('checks the date format of timeseries annotations', () => {
    const s = {
      ...base,
      kind: 'timeseries',
      data: { handle: 'h_aaaa' },
      body: { x: 'd', series: [{ field: 'v' }], annotations: [{ at: 'yesterday', label: 'x' }] },
    };
    expect(validateSpec(s).ok).toBe(false);
  });
});
