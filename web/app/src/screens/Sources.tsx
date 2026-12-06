import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import type { MappingProposal } from '@ella/api-client';
import { ConfidenceBand, MachineInk, Notice } from '@ella/ui';
import { useApi } from '../api';

type Decision = 'approved' | 'rejected' | 'proposed';

export function Sources() {
  const api = useApi();
  const q = useQuery({ queryKey: ['discovery', api.mode], queryFn: () => api.discovery(), retry: false });
  const [sel, setSel] = useState<string>('m4');
  const [decided, setDecided] = useState<Record<string, Decision>>({});
  const d = q.data;
  const status = (m: MappingProposal): Decision => decided[m.id] ?? m.status;
  const cur = d?.mappings.find((m) => m.id === sel) ?? d?.mappings[0];

  return (
    <div className="page">
      <div className="page-head">
        <h1>Source discovery</h1>
        {d ? <span className="small muted">{d.source}. Scanned {d.scanned}.</span> : null}
      </div>
      {q.isError ? <Notice role="alert">{q.error instanceof Error ? q.error.message : 'Could not load'}</Notice> : null}
      {d ? (
        <>
          <ol className="steps" aria-label="Steps">
            {d.steps.map((s, i) => (
              <li key={s.id} aria-current={s.state === 'current' ? 'step' : undefined} data-state={s.state}>
                <span className="n">{i + 1}</span> {s.label}
                <span className="visually-hidden">, {s.state === 'done' ? 'done' : s.state === 'current' ? 'current step' : 'not started'}</span>
              </li>
            ))}
          </ol>
          <dl className="readiness">
            {d.readiness.map((r) => (
              <div key={r.label}>
                <dt className="small muted">{r.label}</dt>
                <dd>{r.value}</dd>
              </div>
            ))}
          </dl>
          <div className="mapping-body">
            <div style={{ minWidth: 0 }}>
              <table className="data" aria-label="Proposed field mappings">
                <thead>
                  <tr>
                    <th scope="col">Source field</th>
                    <th scope="col">Maps to</th>
                    <th scope="col">Confidence</th>
                    <th scope="col">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {d.mappings.map((m) => (
                    <tr key={m.id} data-active={m.id === cur?.id}>
                      <td>
                        <button type="button" className="rail-link mono" aria-pressed={m.id === cur?.id} onClick={() => setSel(m.id)}>
                          {m.source_field}
                        </button>
                      </td>
                      <td className="mono">{m.canonical_field}</td>
                      <td>{m.band}</td>
                      <td>{status(m) === 'proposed' ? 'Proposed by the assistant' : status(m) === 'approved' ? 'Approved' : 'Rejected'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {cur ? (
              <aside className="panel" aria-label="Mapping detail">
                <div className="panel-h"><h2>Mapping detail</h2></div>
                <div className="panel-b small">
                  {status(cur) === 'proposed' ? (
                    <MachineInk label="AI draft" as="section" aria-label="Proposed mapping">
                      <p style={{ margin: 0 }}><span className="mono">{cur.source_field}</span> to <span className="mono">{cur.canonical_field}</span></p>
                      <div style={{ margin: '6px 0' }}><ConfidenceBand band={cur.band} /></div>
                      <p style={{ margin: 0 }}>{cur.reason}</p>
                    </MachineInk>
                  ) : (
                    <p>
                      <span className="mono">{cur.source_field}</span> to <span className="mono">{cur.canonical_field}</span>. {status(cur) === 'approved' ? 'Approved' : 'Rejected'} by you in this session.
                    </p>
                  )}
                  <h3 style={{ marginTop: 10 }}>Sample values (tokens)</h3>
                  <ul className="mono" style={{ paddingLeft: 18, margin: 0 }}>
                    {cur.samples.map((s, i) => <li key={i}>{s}</li>)}
                  </ul>
                  <div style={{ display: 'flex', gap: 6, marginTop: 10 }}>
                    <button type="button" className="btn" onClick={() => setDecided((x) => ({ ...x, [cur.id]: 'approved' }))}>Approve</button>
                    <button type="button" className="btn" onClick={() => setDecided((x) => ({ ...x, [cur.id]: 'rejected' }))}>Reject</button>
                    <button type="button" className="btn btn-quiet" onClick={() => setDecided((x) => ({ ...x, [cur.id]: 'proposed' }))}>Undo</button>
                  </div>
                  <p className="muted" style={{ marginTop: 8 }}>
                    Decisions stay in this browser session. Saving a mapping and the second approver step need the
                    mapping endpoints, which the API does not have yet.
                  </p>
                </div>
              </aside>
            ) : null}
          </div>
        </>
      ) : null}
    </div>
  );
}
