import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Notice } from '@ella/ui';
import { useApi } from '../../api';
import { errText } from '../../lib/errors';

export function ScopeStep({ connector, onRun, onBack }: { connector: string; onRun: (runId: string) => void; onBack: () => void }) {
  const api = useApi();
  const status = useQuery({ queryKey: ['status', api.mode], queryFn: () => api.status(), retry: false });
  const earlier = useQuery({ queryKey: ['disc-runs', api.mode, connector], queryFn: () => api.discoveryRuns(connector), retry: false });
  const all = status.data?.connectors.find((c) => c.id === connector)?.datasets ?? [];
  const [picked, setPicked] = useState<string[] | null>(null);
  const [terms, setTerms] = useState('');
  const chosen = picked ?? all;
  const start = useMutation({
    mutationFn: () =>
      api.discoveryStart({
        connector_id: connector,
        datasets: chosen,
        sensitive_terms: terms.split('\n').map((t) => t.trim()).filter(Boolean),
      }),
    onSuccess: (r) => onRun(r.run_id),
  });
  const toggle = (d: string) => setPicked(chosen.includes(d) ? chosen.filter((x) => x !== d) : [...chosen, d]);

  return (
    <section aria-labelledby="step-scope" className="panel">
      <div className="panel-h">
        <h2 id="step-scope">2 Scope</h2>
        <span className="small muted">Starting a run needs the administrator role. Reviewing a run does not.</span>
      </div>
      <div className="panel-b">
        <fieldset className="assess">
          <legend>Datasets to examine in {connector}</legend>
          {all.map((d) => (
            <label key={d} className="radio-row">
              <input type="checkbox" checked={chosen.includes(d)} onChange={() => toggle(d)} />
              <span className="mono">{d}</span>
            </label>
          ))}
        </fieldset>
        <p className="small">
          Discovery reads the schema and takes small bounded samples through the read-only connector. Samples are masked in the review. A model, if one is
          used, sees field names, statistics and masked shapes, never rows.
        </p>
        <label className="lbl" htmlFor="sens">Terms that must never reach a model, one per line (optional)</label>
        <textarea id="sens" className="field" rows={2} value={terms} onChange={(e) => setTerms(e.target.value)} />
        {start.isError ? <Notice role="alert">{errText(start.error)}</Notice> : null}
        <p style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
          <button type="button" className="btn" onClick={onBack}>Back</button>
          <button type="button" className="btn btn-primary" disabled={chosen.length === 0 || start.isPending} onClick={() => start.mutate()}>
            {start.isPending ? 'Starting…' : 'Start discovery'}
          </button>
        </p>

        <h3 className="small" style={{ margin: '12px 0 4px' }}>Or review an earlier run</h3>
        {earlier.data && earlier.data.length > 0 ? (
          <ul className="plain-list" aria-label="Earlier runs">
            {earlier.data.map((r) => (
              <li key={r.run_id}>
                <button type="button" className="btn btn-quiet" onClick={() => onRun(r.run_id)}>
                  {r.run_id}
                </button>{' '}
                <span className="small muted">{r.status}, started by {r.created_by}, {r.created_at.slice(0, 16).replace('T', ' ')}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="small muted">No earlier run of this source.</p>
        )}
      </div>
    </section>
  );
}
