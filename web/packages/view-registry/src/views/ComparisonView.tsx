import { useMemo } from 'react';
import { Glyph } from '@ella/ui';
import { shapeComparison } from '../shape/comparison';
import type { ComparisonSpec, Row } from '../types';

export function ComparisonView({ spec, left, right }: { spec: ComparisonSpec; left: Row[]; right: Row[] }) {
  const groups = useMemo(() => shapeComparison(spec, left, right), [spec, left, right]);
  const ll = spec.body.leftLabel ?? 'Left';
  const rl = spec.body.rightLabel ?? 'Right';
  return (
    <div>
      {groups.map((g) => (
        <table key={g.key ?? 'all'} className="data" aria-label={g.key ? `${spec.a11y.summary} ${g.key}` : spec.a11y.summary} style={{ marginBottom: 8 }}>
          {g.key ? <caption>{g.key}</caption> : null}
          <thead>
            <tr>
              <th scope="col">Attribute</th>
              <th scope="col">{ll}</th>
              <th scope="col">{rl}</th>
              {spec.body.flagDifferences !== false ? <th scope="col">Difference</th> : null}
            </tr>
          </thead>
          <tbody>
            {g.rows.map((r) => (
              <tr key={r.label} data-tone={r.differs ? 'notice' : undefined}>
                <th scope="row" style={{ background: 'transparent', fontWeight: 400 }}>{r.label}</th>
                <td>{r.left}</td>
                <td>{r.right}</td>
                {spec.body.flagDifferences !== false ? (
                  <td>
                    {r.differs ? (
                      <span className="tag">
                        <Glyph name="diamond" /> differs
                      </span>
                    ) : (
                      <span className="muted">same</span>
                    )}
                  </td>
                ) : null}
              </tr>
            ))}
          </tbody>
        </table>
      ))}
    </div>
  );
}
