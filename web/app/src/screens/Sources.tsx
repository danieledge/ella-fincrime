import { useQuery } from '@tanstack/react-query';
import { Notice } from '@ella/ui';
import { useApi } from '../api';

const STATUS_TEXT = {
  matched: 'Matched',
  missing_in_source: 'Declared, but missing in the source',
  unmapped_source_field: 'In the source, not declared',
} as const;

/**
 * Connected sources and how their fields line up with the declared model. Read only: the API
 * compares what is declared with what each source reports and does not propose or save mappings.
 */
export function Sources() {
  const api = useApi();
  const status = useQuery({ queryKey: ['status', api.mode], queryFn: () => api.status(), retry: false });
  const mapping = useQuery({ queryKey: ['mapping', api.mode], queryFn: () => api.mapping(), retry: false });
  const m = mapping.data;

  return (
    <div className="page">
      <div className="page-head">
        <h1>Sources and field mapping</h1>
        <span className="small muted">Read only. Nothing here changes a source.</span>
      </div>

      <section className="panel" aria-labelledby="src-h" style={{ marginBottom: 14 }}>
        <div className="panel-h">
          <h2 id="src-h">Connected sources</h2>
        </div>
        <div className="panel-b">
          {status.isError ? <Notice role="alert">{status.error instanceof Error ? status.error.message : 'Could not load'}</Notice> : null}
          {status.data ? (
            <table className="data" aria-label="Connected sources">
              <thead>
                <tr>
                  <th scope="col">Source</th>
                  <th scope="col">Kind</th>
                  <th scope="col">Datasets</th>
                  <th scope="col">State</th>
                  <th scope="col">Write access</th>
                </tr>
              </thead>
              <tbody>
                {status.data.connectors.map((c) => (
                  <tr key={c.id} data-tone={c.state === 'ok' ? undefined : c.state === 'blocked' ? 'warning' : 'notice'}>
                    <td className="mono">{c.id}</td>
                    <td>{c.connector_class}</td>
                    <td className="mono">{c.datasets.join(', ')}</td>
                    <td>{c.state === 'ok' ? 'Connected' : c.state === 'blocked' ? 'Blocked' : 'Connected, warning acknowledged'}</td>
                    <td>
                      {c.write_access ? (
                        <>
                          Detected. {c.banner ?? ''}
                          {c.acknowledged_by ? ` Acknowledged by ${c.acknowledged_by}.` : ''}
                        </>
                      ) : (
                        'None found'
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : null}
        </div>
      </section>

      <section className="panel" aria-labelledby="map-h">
        <div className="panel-h">
          <h2 id="map-h">Declared fields against the source</h2>
          {m ? <span className="small muted">Datasets: {m.scanned_datasets.join(', ')}</span> : null}
        </div>
        <div className="panel-b">
          {mapping.isError ? <Notice role="alert">{mapping.error instanceof Error ? mapping.error.message : 'Could not load'}</Notice> : null}
          {m ? (
            <>
              <p className="small muted">
                Basis: {m.basis}. {Object.entries(m.counts).map(([k, v]) => `${v} ${k.replace(/_/g, ' ')}`).join(', ')}.
              </p>
              {/* A scrolling region needs a tab stop so keyboard users can reach the rows. */}
              {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
              <div role="group" tabIndex={0} aria-label="Field mapping, scrollable" style={{ overflowX: 'auto' }}>
              <table className="data" aria-label="Field mapping">
                <thead>
                  <tr>
                    <th scope="col">Dataset</th>
                    <th scope="col">Source field</th>
                    <th scope="col">Source type</th>
                    <th scope="col">Declared as</th>
                    <th scope="col">Masked as</th>
                    <th scope="col">Result</th>
                  </tr>
                </thead>
                <tbody>
                  {m.rows.map((r) => (
                    <tr key={`${r.dataset}.${r.source_field || r.canonical_field}`} data-tone={r.status === 'matched' ? undefined : 'notice'}>
                      <td className="mono">{r.dataset}</td>
                      <td className="mono">{r.source_field || 'none'}</td>
                      <td>{r.source_type || 'none'}</td>
                      <td>{r.canonical_field ? `${r.canonical_field} (${r.role}, ${r.type})` : 'not declared'}</td>
                      <td className="mono">{r.token_family || 'not masked'}</td>
                      <td>{STATUS_TEXT[r.status]}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              </div>
            </>
          ) : null}
        </div>
      </section>
    </div>
  );
}
