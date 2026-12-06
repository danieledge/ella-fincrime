import { useQuery } from '@tanstack/react-query';
import { Notice, Overlay } from '@ella/ui';
import { useApi } from '../api';
import { PinToInvestigation } from './PinToInvestigation';
import { useEvidenceStore } from '../state/evidence';

/** The record behind one evidence id, as the API returns it: masked, with a check that it is unchanged. */
export function EvidenceDrawer() {
  const api = useApi();
  const { openId, items, open } = useEvidenceStore();
  const snap = useQuery({
    queryKey: ['evidence', api.mode, openId],
    enabled: openId !== null,
    retry: false,
    staleTime: Infinity,
    queryFn: () => api.evidence(openId as string, { limit: 50 }),
  });
  const known = openId ? items[openId] : undefined;
  const d = snap.data;
  return (
    <Overlay title={openId ? `Evidence ${openId}` : 'Evidence'} isOpen={openId !== null} onClose={() => open(null)} side="right">
      {openId ? (
        <div data-testid="evidence-drawer">
          {snap.isPending ? <p role="status">Loading the record…</p> : null}
          {snap.isError ? (
            <Notice role="alert">
              The record could not be loaded: {snap.error instanceof Error ? snap.error.message : 'unknown error'}
              {known?.tool ? ` It was retrieved with ${known.tool}.` : ''}
            </Notice>
          ) : null}
          {d ? (
            <>
              <dl style={{ display: 'grid', gridTemplateColumns: 'auto 1fr', gap: '4px 14px' }}>
                <dt className="muted">Source system</dt>
                <dd style={{ margin: 0 }}>{d.connector}</dd>
                <dt className="muted">Query</dt>
                <dd style={{ margin: 0 }} className="mono">{d.tool}</dd>
                <dt className="muted">Rows</dt>
                <dd style={{ margin: 0 }}>
                  {d.row_count}
                  {d.truncated ? `, showing ${d.rows.length}` : ''}
                </dd>
                <dt className="muted">Content hash</dt>
                <dd style={{ margin: 0, wordBreak: 'break-all' }} className="mono">{d.content_hash}</dd>
                <dt className="muted">Unchanged since capture</dt>
                <dd style={{ margin: 0 }} data-testid="evidence-intact">{d.intact ? 'Yes, the hash matches.' : 'No. The stored record no longer matches its hash.'}</dd>
              </dl>
              {!d.intact ? <Notice role="alert">Do not rely on this record until someone has looked at why the hash differs.</Notice> : null}
              {d.rows.length === 0 ? (
                <p className="muted">This retrieval returned no rows.</p>
              ) : (
                // A scrolling region needs a tab stop so keyboard users can reach the rows.
                // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
                <div role="group" tabIndex={0} aria-label="Evidence rows, scrollable" style={{ overflow: 'auto', maxHeight: '55vh' }}>
                  <table className="data" aria-label="Evidence rows, masked">
                    <thead>
                      <tr>
                        {d.columns.map((c) => (
                          <th key={c} scope="col">{c}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {d.rows.map((r, i) => (
                        <tr key={i}>
                          {d.columns.map((c) => (
                            <td key={c} className="mono">{r[c] === null || r[c] === undefined ? '' : String(r[c])}</td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              <p className="small muted">Values are shown masked, as tokens.</p>
              <PinToInvestigation pin={{ kind: 'evidence', evidence_id: d.evidence_id }} />
            </>
          ) : null}
        </div>
      ) : null}
    </Overlay>
  );
}
