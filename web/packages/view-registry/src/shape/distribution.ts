import { formatValue, toNumber } from '../format';
import type { DistributionSpec, Row } from '../types';

export interface Bin {
  from: number;
  to: number;
  count: number;
  share: number;
}

export interface BoxStats {
  n: number;
  min: number;
  q1: number;
  median: number;
  q3: number;
  max: number;
}

export interface ShapedDistribution {
  chart: 'histogram' | 'box';
  bins: Bin[];
  peerBins: Bin[] | null;
  box: BoxStats | null;
  peerBox: BoxStats | null;
  n: number;
  peerN: number;
  table: { columns: string[]; rows: string[][] };
}

function values(rows: Row[], field: string): number[] {
  const out: number[] = [];
  for (const r of rows) {
    const n = toNumber(r[field]);
    if (n !== null) out.push(n);
  }
  return out.sort((a, b) => a - b);
}

function quantile(sorted: number[], q: number): number {
  if (sorted.length === 0) return NaN;
  const pos = (sorted.length - 1) * q;
  const lo = Math.floor(pos);
  const hi = Math.ceil(pos);
  const a = sorted[lo] as number;
  const b = sorted[hi] as number;
  return a + (b - a) * (pos - lo);
}

export function boxStats(sorted: number[]): BoxStats | null {
  if (sorted.length === 0) return null;
  return {
    n: sorted.length,
    min: sorted[0] as number,
    q1: quantile(sorted, 0.25),
    median: quantile(sorted, 0.5),
    q3: quantile(sorted, 0.75),
    max: sorted[sorted.length - 1] as number,
  };
}

export function binValues(sorted: number[], lo: number, hi: number, bins: number): Bin[] {
  const width = hi > lo ? (hi - lo) / bins : 1;
  const out: Bin[] = Array.from({ length: bins }, (_, i) => ({
    from: lo + i * width,
    to: lo + (i + 1) * width,
    count: 0,
    share: 0,
  }));
  for (const v of sorted) {
    const i = Math.min(bins - 1, Math.max(0, Math.floor((v - lo) / width)));
    (out[i] as Bin).count++;
  }
  for (const b of out) b.share = sorted.length ? b.count / sorted.length : 0;
  return out;
}

/** Histogram bins on a shared range so the peer group lines up, plus box statistics. Counts come from rows, not from the model. */
export function shapeDistribution(spec: DistributionSpec, rows: Row[], peerRows?: Row[]): ShapedDistribution {
  const field = spec.body.field;
  const own = values(rows, field);
  const peer = peerRows ? values(peerRows, spec.body.peerGroup?.field ?? field) : [];
  const nBins = spec.body.bins ?? 10;
  const all = [...own, ...peer];
  const lo = all.length ? Math.min(...all) : 0;
  const hi = all.length ? Math.max(...all) : 0;
  const bins = binValues(own, lo, hi, nBins);
  const peerBins = peerRows ? binValues(peer, lo, hi, nBins) : null;
  const fmt = spec.body.valueFormat ?? 'number';
  return {
    chart: spec.body.chart ?? 'histogram',
    bins,
    peerBins,
    box: boxStats(own),
    peerBox: peerRows ? boxStats(peer) : null,
    n: own.length,
    peerN: peer.length,
    table: {
      columns: peerBins
        ? ['From', 'To', 'Subjects', 'Share of subjects', 'Peers', 'Share of peers']
        : ['From', 'To', 'Subjects', 'Share of subjects'],
      rows: bins.map((b, i) => {
        const base = [
          formatValue(fmt, Math.round(b.from)),
          formatValue(fmt, Math.round(b.to)),
          String(b.count),
          formatValue('percent', b.share),
        ];
        const p = peerBins?.[i];
        return p ? [...base, String(p.count), formatValue('percent', p.share)] : base;
      }),
    },
  };
}
