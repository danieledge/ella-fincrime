import Graph from 'graphology';
import forceAtlas2 from 'graphology-layout-forceatlas2';
import { toNumber } from '../format';
import type { GraphSpec, HandleRows, Row } from '../types';

/** Shape per node type and dash pattern per edge type. Colour is a third cue, never the only one. */
export const NODE_STYLE: Record<string, { label: string; shape: 'circle' | 'diamond' | 'square' | 'triangle' | 'hexagon'; color: string }> = {
  person: { label: 'Person', shape: 'circle', color: 'var(--oi-blue)' },
  org: { label: 'Organisation', shape: 'diamond', color: 'var(--oi-vermillion)' },
  account: { label: 'Account', shape: 'square', color: 'var(--oi-green)' },
  address: { label: 'Address', shape: 'triangle', color: 'var(--oi-purple)' },
  device: { label: 'Device', shape: 'hexagon', color: 'var(--oi-orange)' },
};
export const OTHER_NODE = { label: 'Other', shape: 'circle' as const, color: 'var(--muted)' };

export const EDGE_STYLE: Record<string, { label: string; dash: string; note: string }> = {
  pays: { label: 'Payment', dash: '', note: 'solid, transactional' },
  shares_address: { label: 'Shared address', dash: '7 4', note: 'dashed, inferred' },
  shares_device: { label: 'Shared device', dash: '1.5 4', note: 'dotted, inferred' },
  owns: { label: 'Ownership', dash: '9 3 2 3', note: 'dash-dot, registry' },
};
export const OTHER_EDGE = { label: 'Other link', dash: '3 3', note: 'short dash' };

export const nodeStyle = (type: string) => NODE_STYLE[type] ?? OTHER_NODE;
export const edgeStyle = (type: string) => EDGE_STYLE[type] ?? OTHER_EDGE;

export interface GNode {
  id: string;
  label: string;
  type: string;
  cluster: string | null;
  degree: number;
  x: number;
  y: number;
  focus: boolean;
}
export interface GEdge {
  id: string;
  source: string;
  target: string;
  type: string;
  weight: number | null;
  evidence: string | null;
  onPath: boolean;
}
export interface ShapedGraph {
  nodes: GNode[];
  edges: GEdge[];
  paths: { label: string; nodes: string[] }[];
  /** Edges that named a node not in the node set. */
  droppedMissingNode: number;
  /** Edges left out because the edge rows carry an evidence column and this one was empty. */
  droppedNoEvidence: number;
}

export const VIEW_W = 1000;
export const VIEW_H = 620;

export type LayoutName = 'force' | 'hierarchy' | 'radial';

function str(v: unknown): string {
  return v === null || v === undefined ? '' : String(v);
}

/** Position nodes inside the 1000 x 620 view box. Deterministic: same input, same picture. */
function layout(g: Graph, name: LayoutName, focus: string[]): void {
  const ids = g.nodes().sort();
  const n = ids.length;
  if (n === 0) return;
  const roots = focus.filter((f) => g.hasNode(f));
  if (roots.length === 0) {
    const top = [...ids].sort((a, b) => g.degree(b) - g.degree(a) || a.localeCompare(b))[0];
    if (top !== undefined) roots.push(top);
  }
  if (name === 'radial' || name === 'hierarchy') {
    const depth = new Map<string, number>();
    const queue = [...roots];
    for (const r of roots) depth.set(r, 0);
    while (queue.length) {
      const cur = queue.shift() as string;
      for (const m of [...g.neighbors(cur)].sort()) {
        if (!depth.has(m)) {
          depth.set(m, (depth.get(cur) as number) + 1);
          queue.push(m);
        }
      }
    }
    const maxD = Math.max(0, ...depth.values());
    for (const id of ids) if (!depth.has(id)) depth.set(id, maxD + 1); // unreachable nodes in an outer ring
    const layers = new Map<number, string[]>();
    for (const id of ids) {
      const d = depth.get(id) as number;
      layers.set(d, [...(layers.get(d) ?? []), id]);
    }
    const nLayers = Math.max(...layers.keys()) + 1;
    for (const [d, members] of layers) {
      members.forEach((id, i) => {
        if (name === 'radial') {
          const r = d === 0 && members.length === 1 ? 0 : d * (260 / Math.max(1, nLayers - 1 || 1)) + (d === 0 ? 30 : 0);
          const a = (2 * Math.PI * i) / members.length - Math.PI / 2 + d * 0.4;
          g.mergeNodeAttributes(id, { x: r * Math.cos(a), y: r * Math.sin(a) });
        } else {
          const y = nLayers === 1 ? 0 : (d / (nLayers - 1)) * 500 - 250;
          const x = members.length === 1 ? 0 : (i / (members.length - 1)) * 800 - 400;
          g.mergeNodeAttributes(id, { x, y });
        }
      });
    }
    return;
  }
  // Force. Start on a circle in id order so the result does not depend on any random draw.
  ids.forEach((id, i) => {
    const a = (2 * Math.PI * i) / n;
    g.mergeNodeAttributes(id, { x: 100 * Math.cos(a), y: 100 * Math.sin(a) });
  });
  if (n > 1 && g.size > 0) {
    forceAtlas2.assign(g, {
      iterations: n > 300 ? 120 : 300,
      settings: { ...forceAtlas2.inferSettings(g), barnesHutOptimize: n > 200, gravity: 1.2, scalingRatio: 14 },
    });
  }
}

export function shapeGraph(
  spec: GraphSpec,
  nodeRows: Row[],
  edgeRows: Row[],
  opts?: { layout?: LayoutName; hiddenEdgeTypes?: ReadonlySet<string> },
): ShapedGraph {
  const g = new Graph({ type: 'undirected', multi: true });
  const clusterField = spec.body.clusterBy;
  for (const r of nodeRows) {
    const id = str(r.id);
    if (!id || g.hasNode(id)) continue;
    g.addNode(id, {
      label: str(r.label) || id,
      type: str(r.type) || 'other',
      cluster: clusterField && r[clusterField] != null ? str(r[clusterField]) : null,
    });
  }
  const evidenceColumn = edgeRows.some((r) => 'evidence_id' in r);
  const weightField = spec.body.edgeWeight;
  let droppedMissingNode = 0;
  let droppedNoEvidence = 0;
  const kept: { key: string; s: string; t: string; type: string; weight: number | null; evidence: string | null }[] = [];
  edgeRows.forEach((r, i) => {
    const s = str(r.source);
    const t = str(r.target);
    const type = str(r.type) || 'other';
    if (!g.hasNode(s) || !g.hasNode(t)) {
      droppedMissingNode++;
      return;
    }
    const ev = r.evidence_id ? str(r.evidence_id) : null;
    // An edge with no evidence is not drawn. That rule applies once the data says which edges have evidence.
    if (evidenceColumn && !ev) {
      droppedNoEvidence++;
      return;
    }
    if (opts?.hiddenEdgeTypes?.has(type)) return;
    kept.push({ key: `e${i}`, s, t, type, weight: weightField ? toNumber(r[weightField]) : null, evidence: ev });
  });
  for (const e of kept) g.addEdgeWithKey(e.key, e.s, e.t, { type: e.type });

  const focus = spec.body.focus ?? [];
  layout(g, opts?.layout ?? spec.body.layout ?? 'force', focus);

  // Scale to the view box with a margin.
  const xs = g.mapNodes((_, a) => a.x as number);
  const ys = g.mapNodes((_, a) => a.y as number);
  const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
  const spanX = maxX - minX || 1;
  const spanY = maxY - minY || 1;
  const m = 60;
  const scale = Math.min((VIEW_W - 2 * m) / spanX, (VIEW_H - 2 * m) / spanY);
  const offX = (VIEW_W - spanX * scale) / 2 - minX * scale;
  const offY = (VIEW_H - spanY * scale) / 2 - minY * scale;

  const paths = (spec.body.highlightPaths ?? []).map((p) => ({ label: p.label ?? 'highlighted path', nodes: p.nodes }));
  const pathPairs = new Set<string>();
  for (const p of paths) {
    for (let i = 0; i + 1 < p.nodes.length; i++) {
      const a = p.nodes[i] as string;
      const b = p.nodes[i + 1] as string;
      pathPairs.add(a < b ? `${a}|${b}` : `${b}|${a}`);
    }
  }

  const nodes: GNode[] = g.mapNodes((id, a) => ({
    id,
    label: a.label as string,
    type: a.type as string,
    cluster: (a.cluster as string | null) ?? null,
    degree: g.degree(id),
    x: Math.round((a.x as number) * scale + offX),
    y: Math.round((a.y as number) * scale + offY),
    focus: focus.includes(id),
  }));
  const edges: GEdge[] = kept.map((e) => ({
    id: e.key,
    source: e.s,
    target: e.t,
    type: e.type,
    weight: e.weight,
    evidence: e.evidence,
    onPath: pathPairs.has(e.s < e.t ? `${e.s}|${e.t}` : `${e.t}|${e.s}`),
  }));
  return { nodes, edges, paths, droppedMissingNode, droppedNoEvidence };
}

/** Which kind of node a result handle's `node_kind` column means. The server names the token family. */
const KIND_TO_TYPE: Record<string, string> = { acct: 'account', merchant: 'org', name: 'org', person: 'person' };

/**
 * Rows of the node and edge handles, in the form `shapeGraph` reads.
 *
 * The server's graph handles are plain result sets: nodes are `node_id`, `node_kind`, `degree`; edges
 * have no fixed column names, only that the first two `id` columns are the two ends. Handles that are
 * already in the canonical form (`id`, `type`, `source`, `target`) are passed through unchanged.
 */
export function toGraphRows(nodes: HandleRows | undefined, edges: HandleRows | undefined): { nodeRows: Row[]; edgeRows: Row[] } {
  const nodeRows = (nodes?.rows ?? []).map((r) =>
    'node_id' in r
      ? { ...r, id: r.node_id, label: r.node_id, type: KIND_TO_TYPE[str(r.node_kind)] ?? 'other' }
      : r,
  );
  const ends = (edges?.columns ?? []).filter((c) => c.role === 'id').slice(0, 2);
  const [a, b] = ends;
  const edgeRows =
    a && b && !(edges?.rows[0] && 'source' in edges.rows[0])
      ? (edges?.rows ?? []).map((r) => ({ ...r, source: r[a.field], target: r[b.field], type: 'pays' }))
      : (edges?.rows ?? []);
  return { nodeRows, edgeRows };
}

/** Union of two row sets by a key, keeping the first seen. Used when a graph is expanded in place. */
export function mergeRows(base: Row[], more: Row[], key: (r: Row) => string): Row[] {
  const seen = new Set(base.map(key));
  return [...base, ...more.filter((r) => !seen.has(key(r)))];
}
