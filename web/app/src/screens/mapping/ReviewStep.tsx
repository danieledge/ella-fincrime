import { useMemo, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { Proposal } from '@ella/api-client';
import { Notice } from '@ella/ui';
import { useApi } from '../../api';
import { useKeys } from '../../lib/keys';
import { errText } from '../../lib/errors';
import { Conf, Flags, StatusTag } from './shared';

type Filter = 'all' | 'needs' | 'pending' | 'critical';

const FILTERS: { id: Filter; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'needs', label: 'Needs you' },
  { id: 'pending', label: 'Pending' },
  { id: 'critical', label: 'Critical' },
];

function Detail({ p, onAccept, onReject, onEdit, busy }: { p: Proposal; onAccept: () => void; onReject: () => void; onEdit: (t: string) => void; busy: boolean }) {
  const [editing, setEditing] = useState(false);
  const [target, setTarget] = useState('');
  const choices = useMemo(() => [...new Set([p.target, ...p.alternatives.map((a) => a.target)].filter((x): x is string => Boolean(x)))], [p]);
  return (
    <section className="panel" aria-label={`Proposal for ${p.object}.${p.source_field}`} data-testid="proposal-detail">
      <div className="panel-h">
        <h3>
          <span className="mono">{p.object}.{p.source_field}</span>
        </h3>
        <StatusTag status={p.status} />
      </div>
      <div className="panel-b">
        <dl className="facts">
          <dt>Proposed field</dt>
          <dd>
            {p.target ? <span className="mono machine">{p.target}</span> : <span>No field fits well enough</span>}
            {p.status === 'edited' || p.status === 'rejected' ? (
              <span> , now <span className="mono">{p.effective_target ?? 'unmapped'}</span></span>
            ) : null}
          </dd>
          <dt>Confidence</dt>
          <dd><Conf p={p} /> <Flags p={p} /></dd>
          <dt>Personal data class</dt>
          <dd>{p.pii_class}</dd>
          <dt>Masked samples</dt>
          <dd>{p.masked_samples.length ? <span className="mono">{p.masked_samples.join('   ')}</span> : 'none taken'}</dd>
        </dl>
        <h4 className="small">Evidence</h4>
        <ul className="plain-list" aria-label="Evidence">
          {p.evidence.map((e) => (
            <li key={e.id}>
              <span className="tag">{e.polarity === 'for' ? 'For' : 'Against'}</span> {e.text} <span className="small muted">({e.kind})</span>
            </li>
          ))}
        </ul>
        {p.flags.length > 0 ? (
          <Notice>
            {p.flags.map((f) => (
              <span key={f} style={{ display: 'block' }}>{f}</span>
            ))}
          </Notice>
        ) : null}
        {p.alternatives.length > 0 ? (
          <>
            <h4 className="small">Alternatives</h4>
            <ul className="plain-list" aria-label="Alternatives">
              {p.alternatives.map((a) => (
                <li key={a.target}>
                  <span className="mono">{a.target}</span> <span className="small muted">score {a.score.toFixed(2)}</span>{' '}
                  <button type="button" className="btn btn-quiet" disabled={busy} onClick={() => onEdit(a.target)}>
                    Use this
                  </button>
                </li>
              ))}
            </ul>
          </>
        ) : null}
        {editing ? (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (target.trim()) {
                onEdit(target.trim());
                setEditing(false);
              }
            }}
          >
            <label className="lbl" htmlFor="edit-target">Canonical field, as entity.field</label>
            <input id="edit-target" className="field mono" list="edit-choices" value={target} onChange={(e) => setTarget(e.target.value)} ref={(el) => el?.focus()} />
            <datalist id="edit-choices">
              {choices.map((c) => (
                <option key={c} value={c} />
              ))}
            </datalist>{' '}
            <button type="submit" className="btn btn-primary" disabled={busy || !target.trim()}>Save edit</button>{' '}
            <button type="button" className="btn" onClick={() => setEditing(false)}>Cancel</button>
          </form>
        ) : (
          <p style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button type="button" className="btn btn-primary" disabled={busy || !p.target} onClick={onAccept} aria-keyshortcuts="a">
              Accept <kbd>a</kbd>
            </button>
            <button
              type="button"
              id="edit-btn-focus"
              className="btn"
              disabled={busy}
              onClick={() => {
                setTarget(p.effective_target ?? p.target ?? '');
                setEditing(true);
              }}
              aria-keyshortcuts="e"
            >
              Edit <kbd>e</kbd>
            </button>
            <button type="button" className="btn" disabled={busy} onClick={onReject} aria-keyshortcuts="x">
              Reject <kbd>x</kbd>
            </button>
          </p>
        )}
        {!p.target && !editing ? <p className="small muted">There is nothing to accept. Edit to choose a field, or reject to leave it unmapped.</p> : null}
      </div>
    </section>
  );
}

export function ReviewStep({ runId, onNext, onBack }: { runId: string; onNext: () => void; onBack: () => void }) {
  const api = useApi();
  const qc = useQueryClient();
  const [filter, setFilter] = useState<Filter>('all');
  const [sel, setSel] = useState(0);
  const [floor, setFloor] = useState('0.90');
  const [note, setNote] = useState('');
  const [msg, setMsg] = useState<string | null>(null);
  const rowRefs = useRef<(HTMLTableRowElement | null)[]>([]);

  const props = useQuery({ queryKey: ['disc-props', api.mode, runId], queryFn: () => api.discoveryProposals(runId), retry: false });
  const run = useQuery({ queryKey: ['disc-run', api.mode, runId], queryFn: () => api.discoveryRun(runId), retry: false });
  const diff = useQuery({ queryKey: ['disc-diff', api.mode, runId, props.dataUpdatedAt], queryFn: () => api.discoveryDiff(runId), retry: false });
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['disc-props', api.mode, runId] });
    void qc.invalidateQueries({ queryKey: ['disc-run', api.mode, runId] });
  };

  const all = props.data ?? [];
  const rows = all.filter((p) => (filter === 'needs' ? p.needs_you : filter === 'pending' ? p.status === 'pending' : filter === 'critical' ? p.critical : true));
  const cur = rows[Math.min(sel, rows.length - 1)];

  const decide = useMutation({
    mutationFn: (v: { p: Proposal; action: 'accept' | 'edit' | 'reject'; target?: string }) =>
      api.discoveryDecide(runId, { key: v.p.key, action: v.action, target: v.target }),
    onSuccess: () => {
      setMsg(null);
      refresh();
    },
    onError: (e) => setMsg(errText(e)),
  });
  const bulk = useMutation({
    mutationFn: () => api.discoveryBulkAccept(runId, Number(floor)),
    onSuccess: (r) => {
      setMsg(`Accepted ${r.accepted}. ${Object.entries(r.skipped).map(([k, v]) => `${v} skipped: ${k}`).join('; ')}`.trim());
      refresh();
    },
    onError: (e) => setMsg(errText(e)),
  });
  const confirm = useMutation({
    mutationFn: () => api.discoveryConfirmQa(runId),
    onSuccess: refresh,
    onError: (e) => setMsg(errText(e)),
  });
  const approve = useMutation({
    mutationFn: () => api.discoveryApprove(runId, note),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['disc-versions'] });
      setMsg(null);
    },
    onError: (e) => setMsg(errText(e)),
  });

  const move = (d: number) => {
    const n = Math.max(0, Math.min(rows.length - 1, sel + d));
    setSel(n);
    rowRefs.current[n]?.focus();
  };
  useKeys({
    j: () => move(1),
    k: () => move(-1),
    a: () => cur && cur.target && cur.status === 'pending' && decide.mutate({ p: cur, action: 'accept' }),
    x: () => cur && decide.mutate({ p: cur, action: 'reject' }),
    e: () => document.getElementById('edit-btn-focus')?.click(),
  });

  const qa = run.data?.qa ?? null;
  const counts = {
    pending: all.filter((p) => p.status === 'pending').length,
    needs: all.filter((p) => p.needs_you && p.status === 'pending').length,
    critical: all.filter((p) => p.critical && p.status === 'pending').length,
  };
  const approved = approve.data;

  return (
    <section aria-labelledby="step-review" className="panel">
      <div className="panel-h">
        <h2 id="step-review">4 Review mapping</h2>
        <span className="small muted" role="status" data-testid="review-counts">
          {all.length} proposals, {counts.pending} pending, {counts.needs} need you, {counts.critical} critical without a decision
        </span>
      </div>
      <div className="panel-b">
        {props.isError ? <Notice role="alert">{errText(props.error)}</Notice> : null}
        {msg ? <Notice role="alert">{msg}</Notice> : null}

        <div className="mapping-tools" role="group" aria-label="Filter proposals">
          {FILTERS.map((f) => (
            <button key={f.id} type="button" className="btn" aria-pressed={filter === f.id} onClick={() => { setFilter(f.id); setSel(0); }}>
              {f.label}
            </button>
          ))}
          <span className="small muted">j and k move, a accepts, e edits, x rejects.</span>
        </div>

        <div className="mapping-body">
          <table className="data" aria-label="Proposed mappings">
            <thead>
              <tr>
                <th scope="col">Source field</th>
                <th scope="col">Proposed field</th>
                <th scope="col">Confidence</th>
                <th scope="col">Masked sample</th>
                <th scope="col">Status</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((p, i) => (
                <tr
                  key={p.key}
                  ref={(el) => {
                    rowRefs.current[i] = el;
                  }}
                  tabIndex={0}
                  aria-selected={cur?.key === p.key}
                  data-selected={cur?.key === p.key ? 'true' : undefined}
                  data-needs-you={p.needs_you ? 'true' : undefined}
                  onClick={() => setSel(i)}
                  onFocus={() => setSel(i)}
                >
                  <td className="mono">{p.object}.{p.source_field} <Flags p={p} /></td>
                  <td className="mono">{p.effective_target ?? <span className="muted">none</span>}</td>
                  <td><Conf p={p} /></td>
                  <td className="mono small">{p.masked_samples[0] ?? ''}</td>
                  <td><StatusTag status={p.status} /></td>
                </tr>
              ))}
              {props.data && rows.length === 0 ? (
                <tr><td colSpan={5} className="muted">Nothing matches this filter.</td></tr>
              ) : null}
            </tbody>
          </table>
          {cur ? (
            <Detail
              key={cur.key}
              p={cur}
              busy={decide.isPending}
              onAccept={() => decide.mutate({ p: cur, action: 'accept' })}
              onReject={() => decide.mutate({ p: cur, action: 'reject' })}
              onEdit={(t) => decide.mutate({ p: cur, action: 'edit', target: t })}
            />
          ) : null}
        </div>

        <section className="panel" aria-labelledby="bulk-h" style={{ marginTop: 12 }}>
          <div className="panel-h"><h3 id="bulk-h">Bulk accept high confidence</h3></div>
          <div className="panel-b">
            <p className="small">
              Accepts pending mappings at or above the floor. Rows that need you and every critical mapping are skipped. A small QA sample is held back for you to check
              before approval.
            </p>
            <label className="lbl" htmlFor="floor">Confidence floor</label>
            <input id="floor" className="field" type="number" min="0.5" max="1" step="0.01" value={floor} onChange={(e) => setFloor(e.target.value)} style={{ width: 90 }} />{' '}
            <button type="button" className="btn" disabled={bulk.isPending} onClick={() => bulk.mutate()}>Bulk accept</button>
            {qa ? (
              <div role="group" aria-label="QA sample" data-testid="qa-sample" style={{ marginTop: 8 }}>
                <p>
                  QA sample of {qa.keys.length} from {qa.accepted} accepted. {qa.confirmed ? 'Confirmed.' : 'Check each, then confirm. Approval stays closed until you do.'}
                </p>
                <ul className="plain-list">
                  {qa.keys.map((k) => {
                    const p = all.find((x) => x.key === k);
                    return (
                      <li key={k}>
                        <span className="mono">{p ? `${p.object}.${p.source_field}` : k}</span> to <span className="mono">{p?.effective_target ?? '?'}</span>{' '}
                        <span className="small muted mono">{p?.masked_samples[0] ?? ''}</span>
                      </li>
                    );
                  })}
                </ul>
                {!qa.confirmed ? (
                  <button type="button" className="btn btn-primary" disabled={confirm.isPending} onClick={() => confirm.mutate()}>
                    I checked the sample
                  </button>
                ) : null}
              </div>
            ) : null}
          </div>
        </section>

        <section className="panel" aria-labelledby="diff-h" style={{ marginTop: 12 }}>
          <div className="panel-h">
            <h3 id="diff-h">Changes against {diff.data?.against ? `version ${diff.data.against}` : 'nothing yet (first version)'}</h3>
            {diff.data ? <span className="small muted">{diff.data.change_class}, would be version {diff.data.next_version}</span> : null}
          </div>
          <div className="panel-b">
            {diff.data && diff.data.changes.length > 0 ? (
              <table className="data" aria-label="Mapping changes">
                <thead><tr><th scope="col">Change</th><th scope="col">Field</th><th scope="col">Detail</th></tr></thead>
                <tbody>
                  {diff.data.changes.map((c) => (
                    <tr key={`${c.kind}${c.where}`}>
                      <td>{c.kind}{c.critical ? ', critical' : ''}</td>
                      <td className="mono">{c.where}</td>
                      <td>{c.detail}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="small muted">No accepted mappings yet, so there is nothing to compare.</p>
            )}
          </div>
        </section>

        <section className="panel" aria-labelledby="approve-h" style={{ marginTop: 12 }}>
          <div className="panel-h"><h3 id="approve-h">Approve</h3></div>
          <div className="panel-b">
            <p className="small">
              Needs the approver role. The approver must be a different person from whoever started the run and from anyone who decided on a mapping.
              Every critical mapping needs its own decision, and a bulk accept needs its QA sample confirmed.
            </p>
            <label className="lbl" htmlFor="approve-note">Note for the record</label>
            <input id="approve-note" className="field" value={note} onChange={(e) => setNote(e.target.value)} style={{ width: '100%', maxWidth: 480 }} />{' '}
            <button type="button" className="btn btn-primary" disabled={approve.isPending} onClick={() => approve.mutate()}>Approve this mapping</button>
            {approved ? (
              <p role="status" data-testid="approved">
                Approved as version <span className="mono">{approved.version}</span> ({approved.change_class}, {approved.changes} changes). Content hash{' '}
                <span className="mono">{approved.content_hash.slice(0, 12)}</span>.
              </p>
            ) : null}
          </div>
        </section>

        <p style={{ display: 'flex', gap: 8 }}>
          <button type="button" className="btn" onClick={onBack}>Back</button>
          <button type="button" className="btn btn-primary" onClick={onNext}>Next: coverage</button>
        </p>
      </div>
    </section>
  );
}
