import { lazy, Suspense, type ReactNode } from 'react';
import { Notice } from '@ella/ui';
import { useRowSource, type RowSource } from './context';
import { fallbackTableSpec } from './shape/table';
import { toGraphRows } from './shape/graph';
import { specHandles, type HandleRows, type Row, type ViewSpec } from './types';
import { validateSpec } from './validate';
import { ComparisonView } from './views/ComparisonView';
const DistributionView = lazy(() => import('./views/DistributionView').then((m) => ({ default: m.DistributionView })));
import { GraphView } from './views/GraphView';
const SankeyView = lazy(() => import('./views/SankeyView').then((m) => ({ default: m.SankeyView })));
import { StatTilesView } from './views/StatTilesView';
import { TableView } from './views/TableView';
const TimeseriesView = lazy(() => import('./views/TimeseriesView').then((m) => ({ default: m.TimeseriesView })));

export interface Resolved {
  spec: ViewSpec;
  /** Set when the spec was replaced by a plain table. Shown above the view. */
  degraded: string | null;
}

/** Find a handle in a spec that failed validation so we can still show its rows. */
function looseHandle(raw: unknown): string | null {
  if (typeof raw !== 'object' || raw === null) return null;
  const d = (raw as { data?: Record<string, unknown> }).data;
  if (!d) return null;
  for (const k of ['handle', 'nodes', 'left']) {
    const v = d[k];
    if (typeof v === 'string' && /^h_[0-9a-z]{4,32}$/.test(v)) return v;
  }
  return null;
}

/** Validate, and fall back to a plain table with a notice when the spec is invalid or its kind is unknown. */
export function resolveSpec(raw: unknown): Resolved | { spec: null; degraded: string } {
  const v = validateSpec(raw);
  if (v.ok) return { spec: v.spec, degraded: v.spec.notice ?? null };
  const h = looseHandle(raw);
  const title = typeof (raw as { title?: unknown })?.title === 'string' ? String((raw as { title: string }).title).replace(/[<>]/g, '') : 'Result';
  const why = v.kind && !v.errors[0]?.startsWith('unknown kind') ? `The ${v.kind} view is not valid` : 'This kind of view is not available in this version';
  if (!h) return { spec: null, degraded: `${why}, and it names no data to show as a table.` };
  return {
    spec: fallbackTableSpec(h, title, [], `${why}. Showing the data as a plain table.`),
    degraded: `${why}. Showing the data as a plain table.`,
  };
}

/** The chart library is large, so the chart views load when the first chart is drawn. */
function Charts({ children }: { children: ReactNode }) {
  return <Suspense fallback={<p className="muted small" role="status">Loading the chart…</p>}>{children}</Suspense>;
}

function Body({ spec, rows, expand }: { spec: ViewSpec; rows: Record<string, HandleRows>; expand?: RowSource['expand'] }): ReactNode {
  const R = (h: string): Row[] => rows[h]?.rows ?? [];
  switch (spec.kind) {
    case 'table': {
      let t = spec;
      if (t.body.columns.length === 0) {
        // Fallback spec: columns come from the first row.
        const fields = Object.keys(R(t.data.handle)[0] ?? {});
        t = { ...t, body: { ...t.body, columns: fields.map((f) => ({ field: f })) } };
      }
      return <TableView spec={t} rows={R(t.data.handle)} truncatedByServer={rows[t.data.handle]?.truncated} />;
    }
    case 'stat-tiles':
      return <StatTilesView spec={spec} rows={rows as never} />;
    case 'timeseries':
      return <Charts><TimeseriesView spec={spec} rows={R(spec.data.handle)} /></Charts>;
    case 'sankey':
      return <Charts><SankeyView spec={spec} rows={R(spec.data.handle)} /></Charts>;
    case 'graph': {
      const g = toGraphRows(rows[spec.data.nodes], rows[spec.data.edges]);
      const edges = spec.data.edges;
      return (
        <GraphView
          spec={spec}
          nodeRows={g.nodeRows}
          edgeRows={g.edgeRows}
          full={false}
          onExpand={expand ? (node) => expand(edges, node).then((r) => toGraphRows(r.nodes, r.edges)) : undefined}
        />
      );
    }
    case 'distribution':
      return (
        <Charts>
          <DistributionView
            spec={spec}
            rows={R(spec.data.handle)}
            peerRows={spec.body.peerGroup ? R(spec.body.peerGroup.handle) : undefined}
          />
        </Charts>
      );
    case 'comparison':
      return <ComparisonView spec={spec} left={R(spec.data.left)} right={R(spec.data.right)} />;
  }
}

function Loaded({ spec }: { spec: ViewSpec }) {
  const src = useRowSource();
  const r = src.useRows(specHandles(spec));
  if (r.status === 'loading') return <p className="muted small" role="status">Loading rows…</p>;
  if (r.status === 'error') return <Notice role="alert">Rows could not be loaded: {r.message}</Notice>;
  return <Body spec={spec} rows={r.rows} expand={src.expand} />;
}

/** Render one spec. Invalid or unknown specs become a plain table with a visible notice. */
export function SpecView({ raw }: { raw: unknown }) {
  const res = resolveSpec(raw);
  return (
    <div data-spec-kind={res.spec?.kind ?? 'unusable'}>
      {res.degraded ? <Notice>{res.degraded}</Notice> : null}
      {res.spec ? <Loaded spec={res.spec} /> : null}
    </div>
  );
}

export { GraphView };
