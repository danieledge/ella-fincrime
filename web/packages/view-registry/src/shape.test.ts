import { describe, expect, it } from 'vitest';
import { formatValue } from './format';
import { shapeComparison } from './shape/comparison';
import { binValues, boxStats, shapeDistribution } from './shape/distribution';
import { VIEW_H, VIEW_W, shapeGraph } from './shape/graph';
import { shapeSankey } from './shape/sankey';
import { shapeStatTiles } from './shape/statTiles';
import { fallbackTableSpec, shapeTable } from './shape/table';
import { shapeTimeseries } from './shape/timeseries';
import type { ComparisonSpec, DistributionSpec, GraphSpec, SankeySpec, StatTilesSpec, TableSpec, TimeseriesSpec } from './types';

const env = { specVersion: '1.0', id: 'vs_test', title: 't', a11y: { summary: 's' } } as const;

describe('formatValue', () => {
  it('formats by type', () => {
    expect(formatValue('currency', 9800)).toBe('9,800.00');
    expect(formatValue('integer', '1234')).toBe('1,234');
    expect(formatValue('percent', 0.94)).toBe('94%');
    expect(formatValue('date', '2026-03-14T09:10:00Z')).toBe('2026-03-14');
    expect(formatValue('datetime', '2026-03-14T09:10:00Z')).toBe('2026-03-14 09:10');
  });
  it('shows missing values as empty and leaves non-numbers alone', () => {
    expect(formatValue('currency', null)).toBe('');
    expect(formatValue('currency', undefined)).toBe('');
    expect(formatValue('currency', 'n/a')).toBe('n/a');
  });
});

describe('shapeTable', () => {
  const spec: TableSpec = {
    ...env,
    kind: 'table',
    specVersion: '1.0',
    data: { handle: 'h_aaaa' },
    body: {
      columns: [
        { field: 'who', label: 'Who' },
        { field: 'amt', label: 'Amount', format: 'currency' },
      ],
      sort: { field: 'amt', direction: 'desc' },
      highlight: [
        { field: 'amt', op: 'gt', value: 9000, tone: 'notice' },
        { field: 'amt', op: 'gt', value: 9500, tone: 'warning' },
      ],
      rowEvidenceField: 'ev',
    },
  };
  const rows = [
    { who: 'A', amt: 100, ev: 'EV-aaaaaaaa' },
    { who: 'B', amt: 9800 },
    { who: 'C', amt: 9200 },
    { who: 'D', amt: null },
  ];
  it('sorts numerically with empty values last and formats cells', () => {
    const t = shapeTable(spec, rows);
    expect(t.rows.map((r) => r.cells[0])).toEqual(['B', 'C', 'A', 'D']);
    expect(t.rows[0]?.cells[1]).toBe('9,800.00');
    expect(t.columns[1]?.numeric).toBe(true);
  });
  it('applies highlight rules, with warning outranking notice', () => {
    const t = shapeTable(spec, rows);
    expect(t.rows.map((r) => r.tone)).toEqual(['warning', 'notice', undefined, undefined]);
  });
  it('maps the evidence column and respects the row limit', () => {
    const t = shapeTable(spec, rows, { limit: 2 });
    expect(t.shown).toBe(2);
    expect(t.total).toBe(4);
    expect(t.truncated).toBe(true);
    const all = shapeTable(spec, rows);
    expect(all.rows.find((r) => r.cells[0] === 'A')?.evidence).toEqual(['EV-aaaaaaaa']);
  });
  it('lets the reader override the sort', () => {
    const t = shapeTable(spec, rows, { sortField: 'who', direction: 'desc' });
    expect(t.rows.map((r) => r.cells[0])).toEqual(['D', 'C', 'B', 'A']);
    const byAmt = shapeTable(spec, rows, { sortField: 'amt', direction: 'asc' });
    expect(byAmt.rows.map((r) => r.cells[0])).toEqual(['A', 'C', 'B', 'D']); // empty last either way
  });
  it('builds a fallback spec for a handle', () => {
    const f = fallbackTableSpec('h_bbbb', 'x', ['a', 'b'], 'note');
    expect(f.notice).toBe('note');
    expect(f.body.columns.map((c) => c.field)).toEqual(['a', 'b']);
  });
});

describe('shapeStatTiles', () => {
  const spec: StatTilesSpec = {
    ...env,
    kind: 'stat-tiles',
    data: undefined,
    body: {
      tiles: [
        { label: 'Credits', handle: 'h_now', field: 'c', format: 'currency', compareTo: { handle: 'h_before', field: 'c', label: 'before' } },
        { label: 'Share', handle: 'h_now', field: 's', format: 'percent', compareTo: { handle: 'h_before', field: 's' } },
        { label: 'Missing', handle: 'h_now', field: 'zzz' },
      ],
    },
  };
  it('reads the first row and words the comparison', () => {
    const t = shapeStatTiles(spec, { h_now: [{ c: 48200, s: 0.94 }], h_before: [{ c: 6100, s: 0.31 }] });
    expect(t[0]?.display).toBe('48,200.00');
    expect(t[0]?.compare?.direction).toBe('up');
    expect(t[0]?.compare?.text).toBe('up 690% against before');
    expect(t[1]?.compare?.text).toBe('up 63 points against before');
  });
  it('says "not available" for a missing value and drops the comparison', () => {
    const t = shapeStatTiles(spec, { h_now: [{ c: 1 }] });
    expect(t[2]).toMatchObject({ display: 'not available', missing: true });
    expect(t[1]?.compare).toBeUndefined();
  });
  it('handles rows that are not loaded yet', () => {
    expect(shapeStatTiles(spec, {})[0]?.missing).toBe(true);
  });
});

describe('shapeTimeseries', () => {
  const spec: TimeseriesSpec = {
    ...env,
    kind: 'timeseries',
    data: { handle: 'h_aaaa' },
    body: {
      x: 'day',
      series: [{ field: 'v', label: 'Value', mark: 'bar' }],
      band: { low: 'lo', high: 'hi' },
      annotations: [{ at: '2026-03-02', label: 'Alert' }],
    },
  };
  const rows = [
    { day: '2026-03-03', v: 3, lo: 0, hi: 5 },
    { day: '2026-03-01', v: 1, lo: 0, hi: 5 },
    { day: '2026-03-02', v: 2, lo: 0, hi: 5 },
  ];
  it('orders by x and carries band and annotation index', () => {
    const t = shapeTimeseries(spec, rows);
    expect(t.x).toEqual(['2026-03-01', '2026-03-02', '2026-03-03']);
    expect(t.series[0]?.data).toEqual([1, 2, 3]);
    expect(t.series[0]?.mark).toBe('bar');
    expect(t.band?.high).toEqual([5, 5, 5]);
    expect(t.annotations[0]?.index).toBe(1);
    expect(t.table.rows[1]).toEqual(['2026-03-02', '2']);
  });
  it('groups, and folds all but the seven largest groups into other', () => {
    const grouped = { ...spec, body: { ...spec.body, groupBy: 'g', band: undefined, annotations: undefined } } as TimeseriesSpec;
    const many = Array.from({ length: 9 }, (_, i) => ({ day: '2026-03-01', g: `G${i}`, v: i + 1 }));
    const t = shapeTimeseries(grouped, many);
    expect(t.series).toHaveLength(8);
    expect(t.series.at(-1)?.name).toBe('other');
    expect(t.series.at(-1)?.data[0]).toBe(1 + 2); // the two smallest, G0 and G1
  });
});

describe('shapeSankey', () => {
  const spec = (min: number): SankeySpec => ({
    ...env,
    kind: 'sankey',
    data: { handle: 'h_aaaa' },
    body: { source: 's', target: 't', value: 'v', minFlowShare: min },
  });
  const rows = [
    { s: 'A', t: 'B', v: 50 },
    { s: 'A', t: 'B', v: 50 },
    { s: 'B', t: 'C', v: 90 },
    { s: 'B', t: 'D', v: 1 },
  ];
  it('sums flows per pair', () => {
    const r = shapeSankey(spec(0), rows);
    expect(r.links.find((l) => l.source === 'A')?.value).toBe(100);
    expect(r.total).toBe(191);
  });
  it('hides small flows and reports how many and how much', () => {
    const r = shapeSankey(spec(0.05), rows);
    expect(r.links.map((l) => l.target)).not.toContain('D');
    expect(r.hidden.count).toBe(1);
    expect(r.hidden.share).toBeCloseTo(1 / 191);
  });
  it('drops a flow that would close a loop and says so', () => {
    const r = shapeSankey(spec(0), [...rows, { s: 'C', t: 'A', v: 5 }]);
    expect(r.droppedForCycles).toBe(1);
    expect(r.links.some((l) => l.source === 'C')).toBe(false);
  });
  it('ignores rows with no usable amount or name', () => {
    const r = shapeSankey(spec(0), [{ s: 'A', t: 'B', v: 'x' }, { s: '', t: 'B', v: 4 }, { s: 'A', t: 'B', v: -3 }]);
    expect(r.links).toHaveLength(0);
  });
  it('gives the table twin the same flows', () => {
    const r = shapeSankey(spec(0), rows);
    expect(r.table.rows).toHaveLength(r.links.length);
    expect(r.table.rows[0]?.[3]).toMatch(/%$/);
  });
});

describe('shapeDistribution', () => {
  const spec: DistributionSpec = { ...env, kind: 'distribution', data: { handle: 'h_aaaa' }, body: { field: 'v', bins: 4, peerGroup: { handle: 'h_bbbb' } } };
  it('puts every value in exactly one bin, on a range shared with the peers', () => {
    const own = [1, 2, 3, 10].map((v) => ({ v }));
    const peer = [2, 4, 6, 8, 20].map((v) => ({ v }));
    const d = shapeDistribution(spec, own, peer);
    expect(d.bins.reduce((n, b) => n + b.count, 0)).toBe(4);
    expect(d.peerBins?.reduce((n, b) => n + b.count, 0)).toBe(5);
    expect(d.bins[0]?.from).toBe(1);
    expect(d.bins.at(-1)?.to).toBe(20);
    expect(d.peerBins?.[0]?.from).toBe(d.bins[0]?.from);
    expect(d.bins.reduce((n, b) => n + b.share, 0)).toBeCloseTo(1);
  });
  it('copes with no data and a single value', () => {
    expect(shapeDistribution(spec, [], undefined).bins.every((b) => b.count === 0)).toBe(true);
    expect(binValues([5], 5, 5, 3).reduce((n, b) => n + b.count, 0)).toBe(1);
  });
  it('computes box statistics', () => {
    expect(boxStats([1, 2, 3, 4, 5])).toEqual({ n: 5, min: 1, q1: 2, median: 3, q3: 4, max: 5 });
    expect(boxStats([])).toBeNull();
  });
});

describe('shapeComparison', () => {
  const spec: ComparisonSpec = {
    ...env,
    kind: 'comparison',
    data: { left: 'h_aaaa', right: 'h_bbbb' },
    body: { attributes: [{ field: 'a', label: 'A' }, { field: 'n', format: 'integer' }], flagDifferences: true },
  };
  it('compares first rows and flags differences', () => {
    const g = shapeComparison(spec, [{ a: 'x', n: 1000 }], [{ a: 'x', n: 2000 }]);
    expect(g).toHaveLength(1);
    expect(g[0]?.rows.map((r) => r.differs)).toEqual([false, true]);
    expect(g[0]?.rows[1]?.left).toBe('1,000');
  });
  it('aligns by key and shows a missing side as empty', () => {
    const g = shapeComparison({ ...spec, body: { ...spec.body, keyField: 'k' } }, [{ k: '1', a: 'x' }, { k: '2', a: 'y' }], [{ k: '2', a: 'z' }]);
    expect(g.map((x) => x.key)).toEqual(['1', '2']);
    expect(g[0]?.rows[0]).toMatchObject({ left: 'x', right: '', differs: true });
    expect(g[1]?.rows[0]).toMatchObject({ left: 'y', right: 'z' });
  });
});

describe('shapeGraph', () => {
  const spec: GraphSpec = {
    ...env,
    kind: 'graph',
    data: { nodes: 'h_aaaa', edges: 'h_bbbb' },
    body: { focus: ['A'], edgeWeight: 'w', highlightPaths: [{ nodes: ['A', 'B', 'C'], label: 'p' }] },
  };
  const nodes = ['A', 'B', 'C', 'D'].map((id, i) => ({ id, label: id, type: i % 2 ? 'org' : 'person' }));
  const edges = [
    { source: 'A', target: 'B', type: 'pays', w: 10, evidence_id: 'EV-aaaaaaaa' },
    { source: 'B', target: 'C', type: 'shares_address', w: null, evidence_id: 'EV-bbbbbbbb' },
    { source: 'C', target: 'D', type: 'pays', w: 5, evidence_id: '' }, // no evidence
    { source: 'C', target: 'Z', type: 'pays', w: 1, evidence_id: 'EV-cccccccc' }, // unknown node
  ];
  it('leaves out edges without evidence and edges to unknown nodes, and counts both', () => {
    const g = shapeGraph(spec, nodes, edges);
    expect(g.edges).toHaveLength(2);
    expect(g.droppedNoEvidence).toBe(1);
    expect(g.droppedMissingNode).toBe(1);
  });
  it('marks the highlighted path and the focus node', () => {
    const g = shapeGraph(spec, nodes, edges);
    expect(g.edges.every((e) => e.onPath)).toBe(true);
    expect(g.nodes.find((n) => n.id === 'A')?.focus).toBe(true);
  });
  it('is deterministic and keeps nodes inside the view box', () => {
    const a = shapeGraph(spec, nodes, edges);
    const b = shapeGraph(spec, nodes, edges);
    expect(a.nodes).toEqual(b.nodes);
    for (const n of a.nodes) {
      expect(n.x).toBeGreaterThanOrEqual(0);
      expect(n.x).toBeLessThanOrEqual(VIEW_W);
      expect(n.y).toBeGreaterThanOrEqual(0);
      expect(n.y).toBeLessThanOrEqual(VIEW_H);
    }
  });
  it.each(['force', 'radial', 'hierarchy'] as const)('lays out with %s and gives every node a position', (layout) => {
    const g = shapeGraph(spec, nodes, edges, { layout });
    expect(g.nodes.every((n) => Number.isFinite(n.x) && Number.isFinite(n.y))).toBe(true);
  });
  it('hides edge types on request', () => {
    const g = shapeGraph(spec, nodes, edges, { hiddenEdgeTypes: new Set(['pays']) });
    expect(g.edges.map((e) => e.type)).toEqual(['shares_address']);
  });
  it('keeps all edges when the data has no evidence column', () => {
    const plain = edges.map(({ source, target, type, w }) => ({ source, target, type, w }));
    expect(shapeGraph(spec, nodes, plain).edges).toHaveLength(3);
  });
  it('handles an empty graph', () => {
    expect(shapeGraph(spec, [], []).nodes).toEqual([]);
  });
});
