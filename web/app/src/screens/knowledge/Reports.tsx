import { useQuery } from '@tanstack/react-query';
import { Notice } from '@ella/ui';
import { useApi } from '../../api';
import { errText } from '../../lib/errors';

export function CoveragePanel({ runId }: { runId: string }) {
  const api = useApi();
  const q = useQuery({ queryKey: ['kn-cov', api.mode, runId], queryFn: () => api.knowledgeCoverage(runId), retry: false });
  if (q.isError) return <Notice role="alert">{errText(q.error)}</Notice>;
  const c = q.data;
  if (!c) return <p role="status">Loading…</p>;
  return (
    <div>
      <section className="panel" aria-labelledby="supply-h" style={{ marginBottom: 12 }}>
        <div className="panel-h"><h3 id="supply-h">What to supply next</h3></div>
        <div className="panel-b">
          {c.supply_next.length === 0 ? (
            <p>Nothing is missing that ELLA can tell.</p>
          ) : (
            <ol data-testid="supply-next">
              {c.supply_next.map((s) => <li key={s}>{s}</li>)}
            </ol>
          )}
        </div>
      </section>
      <section className="panel" aria-labelledby="ratio-h" style={{ marginBottom: 12 }}>
        <div className="panel-h"><h3 id="ratio-h">Coverage</h3></div>
        <div className="panel-b">
          <dl className="facts">
            {Object.entries(c.ratios).map(([k, v]) => (
              <div key={k} style={{ display: 'contents' }}>
                <dt>{k.replace(/_/g, ' ')}</dt>
                <dd>{v.have} of {v.of}</dd>
              </div>
            ))}
            <dt>Open conflicts</dt>
            <dd>{c.conflicts.open}</dd>
          </dl>
        </div>
      </section>
      <section className="panel" aria-labelledby="gaps-h">
        <div className="panel-h"><h3 id="gaps-h">Gaps</h3></div>
        <div className="panel-b">
          {c.tables_and_fields.undocumented_fields.length > 0 ? (
            <p>Fields with no description: <span className="mono">{c.tables_and_fields.undocumented_fields.join(', ')}</span></p>
          ) : null}
          {c.tables_and_fields.code_values_without_meaning.map((v) => (
            <p key={v.field}>Values of <span className="mono">{v.field}</span> with no meaning in the files read: <span className="mono">{v.values.join(', ')}</span></p>
          ))}
          {c.code.tables_read_not_supplied.length > 0 ? (
            <p>Tables the code reads that were not supplied: <span className="mono">{c.code.tables_read_not_supplied.join(', ')}</span></p>
          ) : null}
          {c.terms_without_code.length > 0 ? <p>Policy terms with no code behind them: {c.terms_without_code.join(', ')}</p> : null}
          {c.concepts.blocked_unmapped.length > 0 ? <p>Concepts blocked because a field is unmapped: {c.concepts.blocked_unmapped.join(', ')}</p> : null}
        </div>
      </section>
    </div>
  );
}

export function DiffPanel({ runId }: { runId: string }) {
  const api = useApi();
  const q = useQuery({ queryKey: ['kn-diff', api.mode, runId], queryFn: () => api.knowledgeDiff(runId), retry: false });
  if (q.isError) return <Notice role="alert">{errText(q.error)}</Notice>;
  const d = q.data;
  if (!d) return <p role="status">Loading…</p>;
  if (!d.items) return <p data-testid="diff-none">{d.note ?? 'There is no earlier run of this source to compare with.'}</p>;
  const { added, removed, changed } = d.items;
  return (
    <div data-testid="diff">
      <p>Compared with run <span className="mono">{d.baseline_run}</span>, by fact and not by text. Re-uploading the same files changes nothing here.</p>
      {d.artefacts ? (
        <ul className="plain-list" aria-label="Files">
          {d.artefacts.added.map((p) => <li key={p}>New file <span className="mono">{p}</span></li>)}
          {d.artefacts.removed.map((p) => <li key={p}>Missing file <span className="mono">{p}</span></li>)}
          {d.artefacts.changed.map((c) => <li key={c.path}>Changed file <span className="mono">{c.path}</span>: {c.effect}</li>)}
        </ul>
      ) : null}
      <table className="data" aria-label="Fact changes">
        <thead><tr><th scope="col">Change</th><th scope="col">Fact</th><th scope="col">Before</th><th scope="col">After</th></tr></thead>
        <tbody>
          {added.map((x) => <tr key={`a${x.key}`}><td>Added</td><td>{x.title}</td><td></td><td></td></tr>)}
          {removed.map((x) => <tr key={`r${x.key}`}><td>Removed</td><td>{x.title}</td><td></td><td></td></tr>)}
          {changed.map((x) => (
            <tr key={`c${x.key}`}>
              <td>Changed</td>
              <td>{x.title}</td>
              <td className="mono">{JSON.stringify(x.before ?? {})}</td>
              <td className="mono">{JSON.stringify(x.after ?? {})}</td>
            </tr>
          ))}
          {added.length + removed.length + changed.length === 0 ? <tr><td colSpan={4} className="muted">No fact changed.</td></tr> : null}
        </tbody>
      </table>
      {d.revalidate && d.revalidate.length > 0 ? (
        <>
          <h4 className="small">To check again</h4>
          <ul className="plain-list">
            {d.revalidate.map((r) => <li key={r.key}><span className="mono">{r.key.split('|').pop()}</span>: {r.reason}{r.accepted_before ? `. Accepted before as ${r.accepted_before}.` : ''}</li>)}
          </ul>
        </>
      ) : null}
    </div>
  );
}
