import { Link } from '@tanstack/react-router';
import { useQuery } from '@tanstack/react-query';
import { useApi } from '../api';
import { useAsk } from '../state/ask';

const SAVED = ['Rapid movement, last 14 days', 'Cash just under the threshold', 'Payments to high-risk countries'];

export function Rail() {
  const api = useApi();
  const { turns, ask, select } = useAsk();
  const conns = useQuery({ queryKey: ['status', api.mode], queryFn: () => api.status(), retry: false, staleTime: 30_000 });
  const alerts = useQuery({ queryKey: ['alerts', api.mode], queryFn: () => api.alerts(), retry: false, staleTime: 30_000 });
  return (
    <nav className="rail" aria-label="Workspace">
      <section>
        <h2>Recent</h2>
        {turns.length === 0 ? (
          <p className="small muted">Nothing yet.</p>
        ) : (
          <ul>
            {[...turns].reverse().map((t) => (
              <li key={t.id}>
                <button type="button" className="rail-link" onClick={() => select(t.id)}>
                  {t.question}
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>
      <section>
        <h2>Saved searches</h2>
        <ul>
          {SAVED.map((s) => (
            <li key={s}>
              <button type="button" className="rail-link" onClick={() => void ask(api, s)}>
                {s}
              </button>
            </li>
          ))}
        </ul>
      </section>
      <section>
        <h2>Work queues</h2>
        <ul>
          <li>
            <Link to="/alerts" className="rail-link">
              Open alerts{alerts.data ? ` (${alerts.data.length})` : ''}
            </Link>
          </li>
        </ul>
      </section>
      <section>
        <h2>Sources in scope</h2>
        {conns.data ? (
          <ul>
            {conns.data.connectors.map((c) => (
              <li key={c.id} className="small">
                <span className="mono">{c.id}</span>{' '}
                <span className="tag">{c.state === 'ok' ? 'connected' : c.state}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="small muted">Not reported.</p>
        )}
      </section>
    </nav>
  );
}
