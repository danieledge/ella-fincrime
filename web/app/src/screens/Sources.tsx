import { useQuery } from '@tanstack/react-query';
import { Link, useSearch } from '@tanstack/react-router';
import { Notice } from '@ella/ui';
import { useApi } from '../api';
import { SourcesNav } from '../components/SourcesNav';
import { WriteAccessPanel } from '../components/WriteAccessPanel';
import { errText } from '../lib/errors';

/**
 * Connected sources and their read-only state. The two review screens that change what ELLA knows
 * about a source, mapping review and knowledge review, are one click away. Nothing here changes a source.
 */
export function Sources() {
  const api = useApi();
  const status = useQuery({ queryKey: ['status', api.mode], queryFn: () => api.status(), retry: false });
  const picked = (useSearch({ strict: false }) as { connector?: string }).connector;
  // The one the status strip pointed at comes first.
  const writable = (status.data?.connectors ?? []).filter((c) => c.write_access).sort((a, b) => Number(b.id === picked) - Number(a.id === picked));

  return (
    <div className="page">
      <div className="page-head">
        <h1>Sources</h1>
        <span className="small muted">Read only. Nothing here changes a source.</span>
      </div>
      <SourcesNav />

      {writable.map((c) => (
        <div key={c.id} style={{ marginBottom: 14 }}>
          <WriteAccessPanel c={c} />
        </div>
      ))}

      <section className="panel" aria-labelledby="src-h" style={{ marginBottom: 14 }}>
        <div className="panel-h">
          <h2 id="src-h">Connected sources</h2>
        </div>
        <div className="panel-b">
          {status.isError ? <Notice role="alert">{errText(status.error)}</Notice> : null}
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

      <div className="gov-grid">
        <section className="panel" aria-labelledby="map-h">
          <div className="panel-h">
            <h2 id="map-h">Mapping review</h2>
          </div>
          <div className="panel-b">
            <p className="small">
              Read a source, see what ELLA proposes each field means in its own model, check the proposals, approve a version and activate it.
              Six steps: connect, scope, discover, review, coverage, activate.
            </p>
            <Link to="/sources/mapping" className="btn btn-primary">
              Open mapping review
            </Link>
          </div>
        </section>
        <section className="panel" aria-labelledby="kn-h">
          <div className="panel-h">
            <h2 id="kn-h">Knowledge review</h2>
          </div>
          <div className="panel-b">
            <p className="small">
              Upload SQL views, dbt files and policy documents. ELLA proposes the business concepts, code lists and field definitions they hold,
              and you check each against its source.
            </p>
            <Link to="/sources/knowledge" className="btn btn-primary">
              Open knowledge review
            </Link>
          </div>
        </section>
      </div>
    </div>
  );
}
