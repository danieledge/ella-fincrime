/** Types for validated view specs. Only the fields the renderers read; the JSON Schemas are the contract. */

export type Format = 'text' | 'integer' | 'number' | 'currency' | 'percent' | 'date' | 'datetime' | 'token';
export type Kind = 'table' | 'stat-tiles' | 'timeseries' | 'sankey' | 'graph' | 'distribution' | 'comparison';

export interface Column {
  field: string;
  label?: string;
  format?: Format;
}

export interface Envelope<K extends Kind, D, B> {
  specVersion: '1.0';
  id: string;
  kind: K;
  title: string;
  caption?: string;
  notice?: string;
  data: D;
  evidence?: string[];
  provenance?: { runId?: string; node?: string; engine?: string };
  a11y: { summary: string };
  body: B;
}

interface DataRef {
  handle: string;
  rowCount?: number;
  sampled?: boolean;
}

export type TableSpec = Envelope<
  'table',
  DataRef,
  {
    columns: Column[];
    sort?: { field: string; direction?: 'asc' | 'desc' };
    highlight?: { field: string; op: 'eq' | 'gt' | 'lt'; value: string | number | boolean; tone?: 'notice' | 'warning' }[];
    rowEvidenceField?: string;
    pageSize?: number;
  }
>;

export type StatTilesSpec = Envelope<
  'stat-tiles',
  { handles?: string[] } | undefined,
  {
    tiles: {
      label: string;
      handle: string;
      field: string;
      format?: Format;
      compareTo?: { handle: string; field: string; label?: string };
    }[];
  }
>;

export type TimeseriesSpec = Envelope<
  'timeseries',
  DataRef,
  {
    x: string;
    series: { field: string; label?: string; mark?: 'line' | 'bar'; format?: Format }[];
    groupBy?: string;
    annotations?: { at: string; label: string }[];
    band?: { low: string; high: string };
  }
>;

export type SankeySpec = Envelope<
  'sankey',
  DataRef,
  { source: string; target: string; value: string; stages?: string[]; minFlowShare?: number; valueFormat?: Format }
>;

export type GraphSpec = Envelope<
  'graph',
  { nodes: string; edges: string; nodeCount?: number; edgeCount?: number; sampled?: boolean },
  {
    focus?: string[];
    layout?: 'force' | 'hierarchy' | 'radial';
    highlightPaths?: { nodes: string[]; label?: string }[];
    clusterBy?: string;
    edgeWeight?: string;
  }
>;

export type DistributionSpec = Envelope<
  'distribution',
  DataRef,
  {
    field: string;
    chart?: 'histogram' | 'box';
    bins?: number;
    peerGroup?: { handle: string; field?: string };
    valueFormat?: Format;
  }
>;

export type ComparisonSpec = Envelope<
  'comparison',
  { left: string; right: string },
  { leftLabel?: string; rightLabel?: string; keyField?: string; attributes: Column[]; flagDifferences?: boolean }
>;

export type ViewSpec =
  | TableSpec
  | StatTilesSpec
  | TimeseriesSpec
  | SankeySpec
  | GraphSpec
  | DistributionSpec
  | ComparisonSpec;

export type Row = Record<string, unknown>;

export interface HandleRows {
  handle: string;
  columns: { field: string; type?: string; /** id, name, dimension, measure, time or text */ role?: string }[];
  rows: Row[];
  rowCount: number;
  truncated?: boolean;
}

/** Every handle a spec needs rows for. Used for fetching and for "rows scanned". */
export function specHandles(spec: ViewSpec): string[] {
  switch (spec.kind) {
    case 'table':
    case 'timeseries':
    case 'sankey':
      return [spec.data.handle];
    case 'distribution':
      return spec.body.peerGroup ? [spec.data.handle, spec.body.peerGroup.handle] : [spec.data.handle];
    case 'graph':
      return [spec.data.nodes, spec.data.edges];
    case 'comparison':
      return [spec.data.left, spec.data.right];
    case 'stat-tiles': {
      const hs = new Set<string>();
      for (const t of spec.body.tiles) {
        hs.add(t.handle);
        if (t.compareTo) hs.add(t.compareTo.handle);
      }
      return [...hs];
    }
  }
}
