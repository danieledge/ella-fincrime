import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import type { GovChart, GovernanceSummary } from '@ella/api-client';
import { Notice } from '@ella/ui';
import { RowSourceProvider, SpecView, type HandleRows, type RowSource } from '@ella/view-registry';
import { useApi } from '../api';

const errText = (e: unknown) => (e instanceof Error ? e.message : 'The request failed.');
const pct = (x: number | null) => (x === null ? null : `${(x * 100).toFixed(1)}%`);

/** Rows for the governance views come with the summary, so the registry reads them from here instead of from handles. */
function inlineSource(chart: GovChart): RowSource {
  const by: Record<string, HandleRows> = {};
  for (const d of chart.datasets) {
    by[d.handle] = { handle: d.handle, columns: d.columns.map((c) => ({ field: c.name, type: c.type, role: c.role })), rows: d.rows, rowCount: d.rows.length, truncated: false };
  }
  return {
    useRows(handles) {
      const rows: Record<string, HandleRows> = {};
      for (const h of handles) {
        const r = by[h];
        if (!r) return { status: 'error', message: `no data for ${h}` };
        rows[h] = r;
      }
      return { status: 'ok', rows };
    },
  };
}

function Chart({ chart }: { chart: GovChart }) {
  const src = useMemo(() => inlineSource(chart), [chart]);
  return (
    <RowSourceProvider source={src}>
      <section className="panel" style={{ minWidth: 0 }}>
        <div className="panel-b"><SpecView raw={chart.spec} /></div>
      </section>
    </RowSourceProvider>
  );
}

function Rate({ label, value, n, of }: { label: string; value: number | null; n: number; of: string }) {
  return (
    <div>
      <dt className="muted">{label}</dt>
      <dd className="mono" style={{ margin: 0 }}>
        {value === null ? <span className="gov-na">not measured yet</span> : pct(value)}
        <span className="small muted"> {value === null ? `(no ${of} yet)` : `(${n} of ${of})`}</span>
      </dd>
    </div>
  );
}

export function Governance() {
  const api = useApi();
  const q = useQuery({ queryKey: ['governance', api.mode], queryFn: () => api.governance(), retry: false });
  const g: GovernanceSummary | undefined = q.data;
  return (
    <div className="page">
      <div className="page-head">
        <h1>Governance</h1>
        <span className="small muted">Read-only. Counts and rates from ELLA's own stores; no customer records.</span>
      </div>
      {q.isPending ? <p role="status">Loading…</p> : null}
      {q.isError ? <Notice role="alert">The summary could not be loaded: {errText(q.error)}</Notice> : null}
      {g ? (
        <>
          <p className="small muted" data-testid="freshness">Generated {g.generated_at.slice(0, 16).replace('T', ' ')} UTC. {g.freshness}</p>

          <section className="gov-section" aria-labelledby="g-figs">
            <h2 id="g-figs">Figures</h2>
            <dl className="readiness" style={{ flexWrap: 'wrap', rowGap: 8 }}>
              <div><dt className="muted">Triage runs</dt><dd data-testid="g-runs">{g.triage_runs}</dd></div>
              <div><dt className="muted">Ask runs</dt><dd>{g.ask_runs}</dd></div>
              <div><dt className="muted">Replays</dt><dd>{g.replays}</dd></div>
              <div><dt className="muted">Leak blocks</dt><dd data-testid="g-leaks">{g.leak_blocks}</dd></div>
            </dl>
            <dl className="facts" style={{ gridTemplateColumns: 'auto 1fr', maxWidth: 560 }}>
              <Rate label="Analyst override rate" value={g.override_rate} n={g.overrides} of={`${g.assessed} analyst views`} />
              <Rate label="Abstention rate" value={g.abstention_rate} n={g.abstentions} of={`${g.triage_runs} runs`} />
            </dl>
            <p className="small muted" style={{ maxWidth: '70ch' }}>{g.divergence_note} Abstention counts runs that ended as "needs a human" or "insufficient evidence".</p>
          </section>

          <section className="gov-section" aria-labelledby="g-charts">
            <h2 id="g-charts">Charts and tables</h2>
            <div className="gov-grid">{g.charts.map((c) => <Chart key={String(c.spec.id)} chart={c} />)}</div>
          </section>

          <section className="gov-section" aria-labelledby="g-models">
            <h2 id="g-models">Models in use and admission</h2>
            <table className="data" aria-label="Models in use">
              <thead>
                <tr><th scope="col">Used for</th><th scope="col">Model</th><th scope="col">Tier</th><th scope="col">Admission</th><th scope="col">Note</th></tr>
              </thead>
              <tbody>
                {g.models.map((m) => (
                  <tr key={m.role}>
                    <td>{m.role}</td>
                    <td className="mono">{m.model_id}</td>
                    <td>{m.tier}</td>
                    <td>{m.admission === 'not_required' ? 'Not required for a scripted model' : 'Not connected: state not shown'}</td>
                    <td style={{ whiteSpace: 'normal', height: 'auto', padding: '4px 8px' }}>{m.note}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          <section className="gov-section" aria-labelledby="g-conn">
            <h2 id="g-conn">Connector acknowledgements</h2>
            <table className="data" aria-label="Connector acknowledgements">
              <thead>
                <tr><th scope="col">Connector</th><th scope="col">State</th><th scope="col">Write access</th><th scope="col">Acknowledged</th><th scope="col">Expires</th><th scope="col" className="num">Days left</th></tr>
              </thead>
              <tbody>
                {g.connectors.map((c) => (
                  <tr key={c.id}>
                    <td className="mono">{c.id}</td>
                    <td>{c.state}</td>
                    <td>{c.write_access ? 'detected' : 'none'}</td>
                    <td>{c.acknowledged_at ? c.acknowledged_at.slice(0, 10) : 'not needed'}</td>
                    <td>{c.expires_at ? c.expires_at.slice(0, 10) : 'not applicable'}</td>
                    <td className="num">{c.days_left ?? ''}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          <section className="gov-section" aria-labelledby="g-nm">
            <h2 id="g-nm">Not measured yet</h2>
            <p className="small muted" style={{ maxWidth: '70ch' }}>
              These are in the design but ELLA has no data for them. A blank here is not a good result.
            </p>
            <table className="data" aria-label="Not measured">
              <thead>
                <tr><th scope="col">Measure</th><th scope="col">Why it is not measured</th></tr>
              </thead>
              <tbody>
                {g.not_measured.map((n) => (
                  <tr key={n.measure}>
                    <td style={{ whiteSpace: 'normal', height: 'auto', padding: '4px 8px' }}>{n.measure}</td>
                    <td style={{ whiteSpace: 'normal', height: 'auto', padding: '4px 8px' }}>{n.why}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        </>
      ) : null}
    </div>
  );
}
