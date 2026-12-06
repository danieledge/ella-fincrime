import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate } from '@tanstack/react-router';
import { useQuery } from '@tanstack/react-query';
import type { Alert } from '@ella/api-client';
import { Notice } from '@ella/ui';
import { useApi } from '../api';
import { config } from '../config';
import { useKeys } from '../lib/keys';
import { useTriage } from '../state/triage';

export function Alerts() {
  const api = useApi();
  const navigate = useNavigate();
  const q = useQuery({ queryKey: ['alerts', api.mode], queryFn: () => api.alerts(), retry: false });
  const opened = useTriage((s) => s.opened);
  const [filter, setFilter] = useState('');
  const [scenarios, setScenarios] = useState<Set<string>>(new Set());
  const [active, setActive] = useState(0);
  const [peek, setPeek] = useState(false);
  const filterBox = useRef<HTMLInputElement>(null);

  const all = useMemo(() => q.data ?? [], [q.data]);
  const names = useMemo(() => [...new Set(all.map((a) => a.scenario))].sort(), [all]);
  const rows = useMemo(
    () =>
      all.filter(
        (a) =>
          (scenarios.size === 0 || scenarios.has(a.scenario)) &&
          (filter === '' || `${a.alert_id} ${a.customer_id} ${a.account_id} ${a.scenario}`.toLowerCase().includes(filter.toLowerCase())),
      ),
    [all, filter, scenarios],
  );
  const cur: Alert | undefined = rows[Math.min(active, Math.max(rows.length - 1, 0))];

  useKeys({
    j: () => setActive((i) => Math.min(i + 1, rows.length - 1)),
    k: () => setActive((i) => Math.max(i - 1, 0)),
    ArrowDown: () => setActive((i) => Math.min(i + 1, rows.length - 1)),
    ArrowUp: () => setActive((i) => Math.max(i - 1, 0)),
    Enter: () => cur && void navigate({ to: '/alerts/$alertId', params: { alertId: cur.alert_id } }),
    ' ': () => setPeek((p) => !p),
    '/': () => filterBox.current?.focus(),
  });

  useEffect(() => {
    document.querySelector('tr[data-active="true"]')?.scrollIntoView?.({ block: 'nearest' });
  }, [active]);

  return (
    <div className="page alerts">
      <div className="page-head">
        <h1>Alerts</h1>
        <label className="small">
          <span className="visually-hidden">Filter alerts. </span>
          <input
            ref={filterBox}
            className="field"
            type="search"
            placeholder="Filter (press /)"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            style={{ width: 220 }}
          />
        </label>
        <span className="small muted">
          as of {config.mode === 'mock' ? config.mockAsOf : 'now'} from the TM platform
        </span>
      </div>
      <Notice>
        Read-only mirror. Statuses are the ones the TM platform reports. There is nothing to assign or close here; act in
        the source system.
      </Notice>
      {q.isError ? <Notice role="alert">Alerts could not be loaded: {q.error instanceof Error ? q.error.message : 'unknown error'}</Notice> : null}
      <div className="alerts-body">
        <fieldset className="facets">
          <legend>Scenario</legend>
          {names.map((n) => (
            <label key={n} className="small" style={{ display: 'flex', gap: 6, alignItems: 'center', minHeight: 24 }}>
              <input
                type="checkbox"
                checked={scenarios.has(n)}
                onChange={() =>
                  setScenarios((s) => {
                    const x = new Set(s);
                    if (x.has(n)) x.delete(n);
                    else x.add(n);
                    return x;
                  })
                }
              />
              {n}
            </label>
          ))}
        </fieldset>
        <div style={{ minWidth: 0 }}>
          <table className="data" aria-label="Alerts">
            <thead>
              <tr>
                <th scope="col">Alert</th>
                <th scope="col">Subject</th>
                <th scope="col">Account</th>
                <th scope="col">Scenario</th>
                <th scope="col">Raised</th>
                <th scope="col">Source status</th>
                <th scope="col">Assistant</th>
                <th scope="col" className="num">Score</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((a) => (
                <tr key={a.alert_id} data-active={a.alert_id === cur?.alert_id} aria-current={a.alert_id === cur?.alert_id ? 'true' : undefined}>
                  <td>
                    <Link to="/alerts/$alertId" params={{ alertId: a.alert_id }} className="mono">
                      {a.alert_id}
                    </Link>
                  </td>
                  <td className="mono">{a.customer_id}</td>
                  <td className="mono">{a.account_id}</td>
                  <td>{a.scenario}</td>
                  <td>{a.created_date}</td>
                  <td>{a.status === 'open' ? 'Open' : a.status}</td>
                  <td>{opened.includes(a.alert_id) ? 'Ready' : 'Not started'}</td>
                  <td className="num">{a.score.toFixed(2)}</td>
                </tr>
              ))}
              {rows.length === 0 && !q.isPending ? (
                <tr>
                  <td colSpan={8} className="muted">
                    No alerts match.
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
          {q.isPending ? <p className="muted small" role="status">Loading alerts…</p> : null}
          <p className="small muted" style={{ marginTop: 6 }}>
            <kbd>j</kbd> <kbd>k</kbd> move, <kbd>Enter</kbd> opens, <kbd>Space</kbd> previews, <kbd>/</kbd> filters.
          </p>
          {peek && cur ? (
            <section className="panel" aria-label={`Preview of ${cur.alert_id}`} style={{ marginTop: 8 }}>
              <div className="panel-h">
                <h2>Preview {cur.alert_id}</h2>
              </div>
              <div className="panel-b small">
                Rule {cur.scenario} on {cur.account_id}, window {cur.window_start} to {cur.window_end}, score{' '}
                {cur.score.toFixed(2)}. The recommendation stays hidden until you open the alert.
              </div>
            </section>
          ) : null}
        </div>
      </div>
    </div>
  );
}
