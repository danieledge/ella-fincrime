import { useMemo } from 'react';
import { distributionOption } from '../charts';
import { shapeDistribution } from '../shape/distribution';
import type { DistributionSpec, Row } from '../types';
import { Chart, Figure } from './Chart';

export function DistributionView({ spec, rows, peerRows }: { spec: DistributionSpec; rows: Row[]; peerRows?: Row[] }) {
  const shaped = useMemo(() => shapeDistribution(spec, rows, peerRows), [spec, rows, peerRows]);
  const option = useMemo(() => distributionOption(shaped, spec.body.valueFormat), [shaped, spec.body.valueFormat]);
  return (
    <Figure
      summary={spec.a11y.summary}
      caption={spec.caption}
      table={shaped.table}
      chart={<Chart option={option} label={`Distribution: ${spec.title}. ${spec.a11y.summary}`} />}
    />
  );
}
