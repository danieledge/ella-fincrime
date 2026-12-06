import type { EChartsCoreOption } from 'echarts/core';
import { CATEGORICAL, type ChartTheme } from './views/Chart';
import { formatValue } from './format';
import type { ShapedTimeseries } from './shape/timeseries';
import type { ShapedSankey } from './shape/sankey';
import type { ShapedDistribution } from './shape/distribution';
import type { Format } from './types';

const LINE_TYPES = ['solid', 'dashed', 'dotted'] as const;
const SYMBOLS = ['circle', 'rect', 'triangle', 'diamond', 'pin', 'arrow', 'roundRect'] as const;

function axisText(t: ChartTheme) {
  return { color: t.muted, fontFamily: 'Atkinson Hyperlegible Next, system-ui, sans-serif', fontSize: 12 };
}

export function timeseriesOption(s: ShapedTimeseries) {
  return (t: ChartTheme): EChartsCoreOption => {
    const hasBar = s.series.some((x) => x.mark === 'bar');
    const series: unknown[] = [];
    if (s.band) {
      series.push(
        { name: 'Peer band low', type: 'line', data: s.band.low, stack: 'band', symbol: 'none', lineStyle: { opacity: 0 }, silent: true, tooltip: { show: false } },
        {
          name: 'Peer band',
          type: 'line',
          data: s.band.high.map((h, i) => (h === null || s.band!.low[i] === null ? null : h - (s.band!.low[i] as number))),
          stack: 'band',
          symbol: 'none',
          lineStyle: { opacity: 0 },
          areaStyle: { color: t.hairline, opacity: 0.7 },
          silent: true,
        },
      );
    }
    s.series.forEach((x, i) => {
      series.push({
        name: x.name,
        type: x.mark,
        data: x.data,
        color: CATEGORICAL[i % CATEGORICAL.length],
        symbol: SYMBOLS[i % SYMBOLS.length],
        symbolSize: 6,
        showSymbol: s.x.length <= 40,
        lineStyle: { width: 2, type: LINE_TYPES[i % LINE_TYPES.length] },
        itemStyle: { borderColor: t.paper, borderWidth: 1 },
        endLabel: x.mark === 'line' ? { show: true, formatter: '{a}', color: t.ink, fontSize: 11 } : undefined,
        markLine:
          i === 0 && s.annotations.length
            ? {
                symbol: 'none',
                silent: true,
                lineStyle: { color: t.ink, type: 'dashed', width: 1 },
                label: { color: t.ink, fontSize: 11, formatter: '{b}' },
                data: s.annotations.map((a) => ({ name: a.label, xAxis: s.x[a.index] })),
              }
            : undefined,
      });
    });
    return {
      aria: { enabled: true, decal: { show: hasBar || s.series.length > 1 } },
      color: CATEGORICAL,
      grid: { left: 64, right: 90, top: 36, bottom: 30 },
      legend: { top: 0, textStyle: { color: t.ink, fontSize: 12 }, data: s.series.map((x) => x.name) },
      tooltip: { trigger: 'axis', confine: true },
      xAxis: { type: 'category', data: s.x.map((v) => v.slice(0, 10)), axisLabel: axisText(t), axisLine: { lineStyle: { color: t.muted } } },
      yAxis: {
        type: 'value',
        axisLabel: { ...axisText(t), formatter: (v: number) => formatValue(s.series[0]?.format, v) },
        splitLine: { lineStyle: { color: t.hairline } },
      },
      series,
    };
  };
}

export function sankeyOption(s: ShapedSankey, valueFormat: Format | undefined) {
  return (t: ChartTheme): EChartsCoreOption => ({
    aria: { enabled: true, decal: { show: true } },
    color: CATEGORICAL,
    tooltip: {
      trigger: 'item',
      confine: true,
      formatter: (p: { dataType?: string; data?: { source?: string; target?: string; value?: number; name?: string } }) =>
        p.dataType === 'edge'
          ? `${p.data?.source} to ${p.data?.target}: ${formatValue(valueFormat ?? 'currency', p.data?.value)}`
          : String(p.data?.name ?? ''),
    },
    series: [
      {
        type: 'sankey',
        left: 8,
        right: 150,
        top: 8,
        bottom: 8,
        nodeWidth: 14,
        nodeGap: 12,
        draggable: false,
        emphasis: { focus: 'adjacency' },
        data: s.nodes.map((name) => ({ name })),
        links: s.links,
        lineStyle: { color: 'source', opacity: 0.35, curveness: 0.5 },
        itemStyle: { borderColor: t.ink, borderWidth: 1 },
        label: { color: t.ink, fontSize: 12, fontFamily: 'Atkinson Hyperlegible Next, system-ui, sans-serif' },
      },
    ],
  });
}

export function distributionOption(d: ShapedDistribution, valueFormat: Format | undefined) {
  return (t: ChartTheme): EChartsCoreOption => {
    if (d.chart === 'box') {
      const rows = [d.box, d.peerBox].filter((b): b is NonNullable<typeof b> => b !== null);
      const names = d.peerBox ? ['Subjects', 'Peers'] : ['Subjects'];
      return {
        aria: { enabled: true, decal: { show: true } },
        grid: { left: 80, right: 24, top: 16, bottom: 30 },
        tooltip: { trigger: 'item', confine: true },
        xAxis: { type: 'category', data: names, axisLabel: axisText(t) },
        yAxis: { type: 'value', axisLabel: { ...axisText(t), formatter: (v: number) => formatValue(valueFormat, v) }, splitLine: { lineStyle: { color: t.hairline } } },
        series: [
          {
            type: 'boxplot',
            data: rows.map((b) => [b.min, b.q1, b.median, b.q3, b.max]),
            itemStyle: { color: t.paper, borderColor: CATEGORICAL[0], borderWidth: 2 },
          },
        ],
      };
    }
    const labels = d.bins.map((b) => `${formatValue(valueFormat ?? 'number', Math.round(b.from))}`);
    return {
      aria: { enabled: true, decal: { show: true } },
      color: [CATEGORICAL[0], CATEGORICAL[1]],
      grid: { left: 56, right: 24, top: 36, bottom: 48 },
      legend: { top: 0, textStyle: { color: t.ink, fontSize: 12 } },
      tooltip: { trigger: 'axis', confine: true },
      xAxis: { type: 'category', data: labels, axisLabel: { ...axisText(t), rotate: labels.length > 8 ? 30 : 0 }, name: 'Bin start', nameLocation: 'middle', nameGap: 34, nameTextStyle: axisText(t) },
      yAxis: { type: 'value', axisLabel: { ...axisText(t), formatter: (v: number) => `${Math.round(v * 100)}%` }, splitLine: { lineStyle: { color: t.hairline } } },
      series: [
        { name: 'Subjects', type: 'bar', data: d.bins.map((b) => b.share), itemStyle: { borderColor: t.ink, borderWidth: 1 } },
        ...(d.peerBins
          ? [{ name: 'Peers', type: 'bar', data: d.peerBins.map((b) => b.share), itemStyle: { borderColor: t.ink, borderWidth: 1 } }]
          : []),
      ],
    };
  };
}
