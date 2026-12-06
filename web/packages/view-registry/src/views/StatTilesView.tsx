import { useMemo } from 'react';
import { Glyph } from '@ella/ui';
import { shapeStatTiles } from '../shape/statTiles';
import type { HandleRows, StatTilesSpec } from '../types';

export function StatTilesView({ spec, rows }: { spec: StatTilesSpec; rows: Record<string, HandleRows> }) {
  const byHandle = useMemo(() => Object.fromEntries(Object.entries(rows).map(([h, r]) => [h, r.rows])), [rows]);
  const tiles = useMemo(() => shapeStatTiles(spec, byHandle), [spec, byHandle]);
  return (
    <dl
      aria-label={spec.a11y.summary}
      style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: 0, margin: 0 }}
    >
      {tiles.map((t) => (
        <div key={t.label} style={{ borderLeft: '1px solid var(--hairline)', padding: '2px 14px' }}>
          <dt className="small muted">{t.label}</dt>
          <dd style={{ margin: 0 }}>
            <span style={{ fontFamily: 'var(--font-mono)', fontSize: '1.45rem', fontWeight: 600 }}>{t.display}</span>
            {t.compare ? (
              <div className="small muted">
                <Glyph name={t.compare.direction === 'up' ? 'up' : t.compare.direction === 'down' ? 'down' : 'dash'} />{' '}
                {t.compare.text}
              </div>
            ) : null}
          </dd>
        </div>
      ))}
    </dl>
  );
}
