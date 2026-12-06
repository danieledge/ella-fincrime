import { useEffect, useRef, useState, type ReactNode } from 'react';
import * as echarts from 'echarts/core';
import { BarChart, BoxplotChart, LineChart, SankeyChart } from 'echarts/charts';
import {
  AriaComponent,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  TooltipComponent,
} from 'echarts/components';
import { SVGRenderer } from 'echarts/renderers';
import type { EChartsCoreOption } from 'echarts/core';

echarts.use([
  BarChart,
  BoxplotChart,
  LineChart,
  SankeyChart,
  AriaComponent,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  TooltipComponent,
  SVGRenderer,
]);

export interface ChartTheme {
  ink: string;
  muted: string;
  hairline: string;
  paper: string;
  reducedMotion: boolean;
}

export function readTheme(): ChartTheme {
  const cs = getComputedStyle(document.documentElement);
  const v = (n: string, d: string) => cs.getPropertyValue(n).trim() || d;
  return {
    ink: v('--ink', '#1c1b19'),
    muted: v('--muted', '#5e5a50'),
    hairline: v('--hairline', '#d9d4c7'),
    paper: v('--paper', '#faf8f4'),
    reducedMotion: window.matchMedia('(prefers-reduced-motion: reduce)').matches,
  };
}

/** Okabe-Ito without black and yellow-on-paper problems: yellow goes last. */
export const CATEGORICAL = ['#0072b2', '#e69f00', '#009e73', '#cc79a7', '#d55e00', '#56b4e9', '#f0e442'];

export function Chart({
  option,
  label,
  height = 300,
}: {
  option: (t: ChartTheme) => EChartsCoreOption;
  label: string;
  height?: number;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [laidOut, setLaidOut] = useState(true);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    // No layout (a test DOM, or a hidden tab) means no chart; the table twin still works.
    if (el.getBoundingClientRect().width === 0 && el.clientWidth === 0) {
      setLaidOut(false);
      return;
    }
    setLaidOut(true);
    const chart = echarts.init(el, undefined, { renderer: 'svg' });
    const theme = readTheme();
    chart.setOption({ animation: !theme.reducedMotion, ...option(theme) });
    const ro = new ResizeObserver(() => chart.resize());
    ro.observe(el);
    return () => {
      ro.disconnect();
      chart.dispose();
    };
  }, [option]);

  return (
    <div
      ref={ref}
      role="img"
      aria-label={label}
      style={{ width: '100%', height }}
      data-chart-ready={laidOut ? 'true' : 'false'}
    />
  );
}

export function Figure({
  summary,
  caption,
  chart,
  table,
}: {
  summary: string;
  caption?: string;
  chart: ReactNode;
  table: { columns: string[]; rows: string[][] };
}) {
  const [asTable, setAsTable] = useState(false);
  return (
    <figure style={{ margin: 0 }}>
      <div style={{ display: 'flex', justifyContent: 'flex-end', marginBottom: 4 }}>
        <button type="button" className="btn btn-quiet" aria-pressed={asTable} onClick={() => setAsTable((v) => !v)}>
          {asTable ? 'Show chart' : 'Show as table'}
        </button>
      </div>
      {asTable ? <PlainTable label={summary} {...table} /> : chart}
      <figcaption className="small muted" style={{ marginTop: 4 }}>
        <span className="visually-hidden">Summary: </span>
        {summary}
        {caption ? <> {caption}</> : null}
      </figcaption>
    </figure>
  );
}

export function PlainTable({ columns, rows, label }: { columns: string[]; rows: string[][]; label?: string }) {
  return (
    // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- a scrolling region must be keyboard reachable (axe scrollable-region-focusable)
    <div role="group" tabIndex={0} aria-label={label ? `${label}, scrollable` : 'Table, scrollable'} style={{ overflowX: 'auto', maxHeight: 360, overflowY: 'auto' }}>
      <table className="data" aria-label={label}>
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c} scope="col">
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {r.map((cell, j) => (
                <td key={j} className={/^[\d£,.%\- ]+$/.test(cell) && cell !== '' ? 'num' : undefined}>
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
