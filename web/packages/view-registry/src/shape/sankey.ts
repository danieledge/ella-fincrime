import { formatValue, toNumber } from '../format';
import type { Row, SankeySpec } from '../types';

export interface Link {
  source: string;
  target: string;
  value: number;
}

export interface ShapedSankey {
  nodes: string[];
  links: Link[];
  total: number;
  hidden: { count: number; share: number };
  droppedForCycles: number;
  table: { columns: string[]; rows: string[][] };
}

function reaches(adj: Map<string, string[]>, from: string, to: string): boolean {
  const seen = new Set<string>();
  const stack = [from];
  while (stack.length) {
    const n = stack.pop() as string;
    if (n === to) return true;
    if (seen.has(n)) continue;
    seen.add(n);
    for (const m of adj.get(n) ?? []) stack.push(m);
  }
  return false;
}

/**
 * Sum flows per (source, target), hide flows under `minFlowShare` of the total and say how many were hidden,
 * and drop any flow that would close a loop (a Sankey must be acyclic). Both losses are reported.
 */
export function shapeSankey(spec: SankeySpec, rows: Row[]): ShapedSankey {
  const { source, target, value, minFlowShare = 0, valueFormat } = spec.body;
  const sums = new Map<string, Link>();
  for (const r of rows) {
    const v = toNumber(r[value]);
    const s = r[source];
    const t = r[target];
    if (v === null || v <= 0 || s == null || t == null || s === '' || t === '') continue;
    const key = `${String(s)}\u0000${String(t)}`;
    const cur = sums.get(key);
    if (cur) cur.value += v;
    else sums.set(key, { source: String(s), target: String(t), value: v });
  }
  const all = [...sums.values()];
  const total = all.reduce((s, l) => s + l.value, 0);
  const kept = all.filter((l) => total > 0 && l.value / total >= minFlowShare);
  const hiddenLinks = all.length - kept.length;
  const hiddenValue = all.filter((l) => !kept.includes(l)).reduce((s, l) => s + l.value, 0);

  kept.sort((a, b) => b.value - a.value || a.source.localeCompare(b.source) || a.target.localeCompare(b.target));
  const adj = new Map<string, string[]>();
  const links: Link[] = [];
  let droppedForCycles = 0;
  for (const l of kept) {
    if (l.source === l.target || reaches(adj, l.target, l.source)) {
      droppedForCycles++;
      continue;
    }
    links.push(l);
    adj.set(l.source, [...(adj.get(l.source) ?? []), l.target]);
  }
  const nodes = [...new Set(links.flatMap((l) => [l.source, l.target]))];
  return {
    nodes,
    links,
    total,
    hidden: { count: hiddenLinks, share: total > 0 ? hiddenValue / total : 0 },
    droppedForCycles,
    table: {
      columns: ['From', 'To', 'Amount', 'Share of total'],
      rows: links.map((l) => [
        l.source,
        l.target,
        formatValue(valueFormat ?? 'currency', l.value),
        formatValue('percent', total > 0 ? l.value / total : 0),
      ]),
    },
  };
}
