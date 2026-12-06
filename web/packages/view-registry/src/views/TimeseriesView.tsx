import { useMemo } from 'react';
import { timeseriesOption } from '../charts';
import { shapeTimeseries } from '../shape/timeseries';
import type { Row, TimeseriesSpec } from '../types';
import { Chart, Figure } from './Chart';

export function TimeseriesView({ spec, rows }: { spec: TimeseriesSpec; rows: Row[] }) {
  const shaped = useMemo(() => shapeTimeseries(spec, rows), [spec, rows]);
  const option = useMemo(() => timeseriesOption(shaped), [shaped]);
  return (
    <Figure
      summary={spec.a11y.summary}
      caption={spec.caption}
      table={shaped.table}
      chart={<Chart option={option} label={`Chart: ${spec.title}. ${spec.a11y.summary}`} />}
    />
  );
}
