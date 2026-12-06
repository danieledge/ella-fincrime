import { formatValue, humanise, toNumber } from '../format';
import type { Format, Row, TimeseriesSpec } from '../types';

export interface ShapedSeries {
  name: string;
  mark: 'line' | 'bar';
  format: Format | undefined;
  data: (number | null)[];
}

export interface ShapedTimeseries {
  x: string[];
  series: ShapedSeries[];
  band?: { low: (number | null)[]; high: (number | null)[] };
  annotations: { at: string; label: string; index: number }[];
  /** Plain rows for the table twin. */
  table: { columns: string[]; rows: string[][] };
}

const MAX_GROUPS = 7;

export function shapeTimeseries(spec: TimeseriesSpec, rows: Row[]): ShapedTimeseries {
  const xf = spec.body.x;
  const sorted = [...rows].sort((a, b) => String(a[xf]).localeCompare(String(b[xf])));
  const x = [...new Set(sorted.map((r) => String(r[xf])))];
  const index = new Map(x.map((v, i) => [v, i]));
  const series: ShapedSeries[] = [];

  if (spec.body.groupBy) {
    const gf = spec.body.groupBy;
    // The seven largest groups by total keep their name; the rest fold into "other".
    const totals = new Map<string, number>();
    for (const r of sorted) {
      const g = String(r[gf]);
      const t = spec.body.series.reduce((s, sf) => s + Math.abs(toNumber(r[sf.field]) ?? 0), 0);
      totals.set(g, (totals.get(g) ?? 0) + t);
    }
    const keep = [...totals.entries()].sort((a, b) => b[1] - a[1]).slice(0, MAX_GROUPS).map(([g]) => g);
    const names = totals.size > MAX_GROUPS ? [...keep, 'other'] : keep;
    for (const sf of spec.body.series) {
      for (const g of names) {
        const data: (number | null)[] = x.map(() => null);
        for (const r of sorted) {
          const rg = String(r[gf]);
          const target = keep.includes(rg) ? rg : 'other';
          if (target !== g) continue;
          const i = index.get(String(r[xf]));
          const v = toNumber(r[sf.field]);
          if (i === undefined || v === null) continue;
          data[i] = (data[i] ?? 0) + v;
        }
        const base = sf.label ?? humanise(sf.field);
        series.push({
          name: spec.body.series.length > 1 ? `${base}, ${g}` : g,
          mark: sf.mark ?? 'line',
          format: sf.format,
          data,
        });
      }
    }
  } else {
    for (const sf of spec.body.series) {
      const data: (number | null)[] = x.map(() => null);
      for (const r of sorted) {
        const i = index.get(String(r[xf]));
        if (i !== undefined) data[i] = toNumber(r[sf.field]);
      }
      series.push({ name: sf.label ?? humanise(sf.field), mark: sf.mark ?? 'line', format: sf.format, data });
    }
  }

  let band: ShapedTimeseries['band'];
  if (spec.body.band) {
    const low: (number | null)[] = x.map(() => null);
    const high: (number | null)[] = x.map(() => null);
    for (const r of sorted) {
      const i = index.get(String(r[xf]));
      if (i === undefined) continue;
      low[i] = toNumber(r[spec.body.band.low]);
      high[i] = toNumber(r[spec.body.band.high]);
    }
    band = { low, high };
  }

  const annotations = (spec.body.annotations ?? [])
    .map((a) => ({ ...a, index: x.findIndex((v) => v.slice(0, 10) >= a.at) }))
    .filter((a) => a.index >= 0);

  return {
    x,
    series,
    band,
    annotations,
    table: {
      columns: [humanise(xf), ...series.map((s) => s.name)],
      rows: x.map((xv, i) => [xv.slice(0, 10), ...series.map((s) => formatValue(s.format, s.data[i]))]),
    },
  };
}
