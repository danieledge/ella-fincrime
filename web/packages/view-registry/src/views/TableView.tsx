import { useMemo, useState } from 'react';
import { EvidenceChip } from '@ella/ui';
import { useEvidence } from '../context';
import { shapeTable } from '../shape/table';
import type { Row, TableSpec } from '../types';

export function TableView({ spec, rows, truncatedByServer }: { spec: TableSpec; rows: Row[]; truncatedByServer?: boolean }) {
  const ev = useEvidence();
  const [sort, setSort] = useState<{ field: string; direction: 'asc' | 'desc' } | null>(null);
  const [limit, setLimit] = useState(spec.body.pageSize ?? 50);
  const shaped = useMemo(
    () => shapeTable(spec, rows, { sortField: sort?.field, direction: sort?.direction, limit }),
    [spec, rows, sort, limit],
  );
  const activeSort = sort?.field ?? spec.body.sort?.field;
  const activeDir = sort?.direction ?? spec.body.sort?.direction ?? 'asc';
  return (
    <div>
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- a scrolling region must be keyboard reachable (axe scrollable-region-focusable) */}
      <div role="group" tabIndex={0} aria-label={`${spec.title}, scrollable`} style={{ overflow: 'auto', maxHeight: 420 }}>
        <table className="data" aria-label={spec.a11y.summary}>
          <thead>
            <tr>
              {shaped.columns.map((c) => (
                <th
                  key={c.field}
                  scope="col"
                  className={c.numeric ? 'num' : undefined}
                  aria-sort={activeSort === c.field ? (activeDir === 'asc' ? 'ascending' : 'descending') : 'none'}
                >
                  <button
                    type="button"
                    onClick={() =>
                      setSort({ field: c.field, direction: activeSort === c.field && activeDir === 'asc' ? 'desc' : 'asc' })
                    }
                  >
                    {c.label}
                    <span aria-hidden="true">{activeSort === c.field ? (activeDir === 'asc' ? ' ▲' : ' ▼') : ''}</span>
                  </button>
                </th>
              ))}
              {spec.body.rowEvidenceField ? <th scope="col">Evidence</th> : null}
            </tr>
          </thead>
          <tbody>
            {shaped.rows.map((r) => (
              <tr key={r.key} data-tone={r.tone}>
                {r.cells.map((cell, j) => {
                  const col = shaped.columns[j];
                  return (
                    <td key={j} className={col?.numeric ? 'num' : col?.format === 'token' ? 'mono' : undefined}>
                      {cell}
                      {j === 0 && r.tone ? (
                        <span className="visually-hidden">{r.tone === 'warning' ? ' (flagged: warning)' : ' (flagged: notice)'}</span>
                      ) : null}
                    </td>
                  );
                })}
                {spec.body.rowEvidenceField ? (
                  <td>
                    {r.evidence.map((id) => (
                      <EvidenceChip key={id} meta={ev.meta(id)} onOpen={ev.open} />
                    ))}
                  </td>
                ) : null}
              </tr>
            ))}
            {shaped.rows.length === 0 ? (
              <tr>
                <td colSpan={shaped.columns.length + 1} className="muted">
                  No rows.
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>
      <div className="small muted" style={{ display: 'flex', gap: 10, alignItems: 'center', marginTop: 4 }}>
        <span>
          Showing {shaped.shown} of {shaped.total} rows
          {truncatedByServer || spec.data.sampled ? ' (the source returned a sample)' : ''}
        </span>
        {shaped.truncated ? (
          <button type="button" className="btn btn-quiet" onClick={() => setLimit((l) => l + 50)}>
            Show 50 more
          </button>
        ) : null}
      </div>
    </div>
  );
}
