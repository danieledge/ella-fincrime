import { useMemo } from 'react';
import { sankeyOption } from '../charts';
import { formatValue } from '../format';
import { shapeSankey } from '../shape/sankey';
import type { Row, SankeySpec } from '../types';
import { Chart, Figure } from './Chart';

export function SankeyView({ spec, rows }: { spec: SankeySpec; rows: Row[] }) {
  const shaped = useMemo(() => shapeSankey(spec, rows), [spec, rows]);
  const option = useMemo(() => sankeyOption(shaped, spec.body.valueFormat), [shaped, spec.body.valueFormat]);
  return (
    <div>
      <Figure
        summary={spec.a11y.summary}
        caption={spec.caption}
        table={shaped.table}
        chart={<Chart option={option} label={`Flow chart: ${spec.title}. ${spec.a11y.summary}`} height={320} />}
      />
      {shaped.hidden.count > 0 ? (
        <p className="small muted">
          {shaped.hidden.count} small {shaped.hidden.count === 1 ? 'flow' : 'flows'} ({shaped.hidden.share < 0.005 ? 'under 1%' : formatValue('percent', shaped.hidden.share)} of the total) {shaped.hidden.count === 1 ? 'is' : 'are'} hidden. The
          table view lists only the flows shown.
        </p>
      ) : null}
      {shaped.droppedForCycles > 0 ? (
        <p className="small muted">{shaped.droppedForCycles} flows that loop back were left out of the diagram.</p>
      ) : null}
    </div>
  );
}
