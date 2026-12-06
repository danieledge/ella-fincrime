import { useId, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useSearch } from '@tanstack/react-router';
import type { ShadowExample, ShadowRelease as Release } from '@ella/api-client';
import { Glyph, Notice } from '@ella/ui';
import { useApi } from '../api';
import { SourcesNav } from '../components/SourcesNav';
import { errText } from '../lib/errors';
import { useWho } from '../state/who';
import { ReleaseTag, day, pct, ratio } from './shadow/parts';

const cells = (c: Record<string, string> | null) => (c ? Object.entries(c).map(([k, v]) => `${k}=${v}`).join(', ') : 'none');
const short = (h?: string | null) => (h ? h.slice(0, 12) : 'none');

/** Releases of approved mappings, and the shadow report of one of them. */
export function ShadowRelease() {
  const release = (useSearch({ strict: false }) as { release?: string }).release;
  return (
    <div className="page">
      <div className="page-head">
        <h1>Releases and shadow</h1>
        <span className="small muted">A mapping is compared with the current path on real questions before it goes live. Shadow answers are never shown to anyone.</span>
      </div>
      <SourcesNav />
      {release ? <ReleaseView id={release} /> : <ReleaseList />}
    </div>
  );
}

function ReleaseList() {
  const api = useApi();
  const q = useQuery({ queryKey: ['shadow-releases', api.mode, 'all'], queryFn: () => api.shadowReleases(), retry: false });
  return (
    <section className="panel" aria-labelledby="rel-list">
      <div className="panel-h">
        <h2 id="rel-list">All releases</h2>
      </div>
      <div className="panel-b">
        {q.isError ? <Notice role="alert">{errText(q.error)}</Notice> : null}
        {q.data && q.data.length === 0 ? (
          <p className="muted">
            No release yet. Approve a mapping, then start shadow from the Activate step of <Link to="/sources/mapping">Mapping review</Link>.
          </p>
        ) : null}
        {q.data && q.data.length > 0 ? (
          <table className="data" aria-label="Releases">
            <thead>
              <tr>
                <th scope="col">Release</th>
                <th scope="col">Source</th>
                <th scope="col">Version</th>
                <th scope="col">State</th>
                <th scope="col">Activated by</th>
                <th scope="col">Promoted by</th>
              </tr>
            </thead>
            <tbody>
              {q.data.map((r) => (
                <tr key={r.release_id}>
                  <td>
                    <Link to="/sources/shadow" search={{ release: r.release_id }} className="mono">
                      {r.release_id}
                    </Link>
                  </td>
                  <td className="mono">{r.connector_id}</td>
                  <td className="mono">{r.version}</td>
                  <td>
                    <ReleaseTag state={r.state} skipped={r.shadow_skipped} />
                  </td>
                  <td>{r.activated_by ?? 'not yet'}</td>
                  <td>{r.promoted_by ?? 'not yet'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
      </div>
    </section>
  );
}

/** Why this person cannot promote this release, or null if nothing in the way is known. The server decides. */
export function promoteBlock(rel: Release, who: { subject: string | null; isApprover: boolean }, passing: boolean): string | null {
  if (!who.isApprover) return 'Only an approver can promote a release.';
  if (who.subject && who.subject === rel.author) return 'You wrote this mapping, so someone else has to promote it.';
  if (who.subject && rel.reviewers.includes(who.subject)) return 'You reviewed this mapping, so someone else has to promote it.';
  if (rel.state !== 'shadow') return `A release in ${rel.state} cannot be promoted.`;
  if (!passing) return 'The shadow report does not pass yet.';
  return null;
}

function ReleaseView({ id }: { id: string }) {
  const api = useApi();
  const qc = useQueryClient();
  const who = useWho();
  const uid = useId();
  const key = ['shadow-release', api.mode, id];
  const q = useQuery({
    queryKey: key,
    queryFn: () => api.shadowRelease(id),
    retry: false,
    refetchOnWindowFocus: false,
    // Real comparisons arrive while shadow runs. The offline mock adds a batch per read, so it is read on request only.
    refetchInterval: (query) => (api.mode === 'real' && query.state.data?.state === 'shadow' ? 5000 : false),
  });
  const [note, setNote] = useState('');
  const [reason, setReason] = useState('');
  const [rate, setRate] = useState('');
  const [said, setSaid] = useState('');
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['shadow-release'] });
    void qc.invalidateQueries({ queryKey: ['shadow-releases'] });
    void qc.invalidateQueries({ queryKey: ['disc-versions'] });
    void qc.invalidateQueries({ queryKey: ['status'] });
  };
  const promote = useMutation({
    mutationFn: () => api.shadowPromote(id, note.trim()),
    onSuccess: (r) => {
      setNote('');
      setSaid(`Release ${r.release_id} is live. ${r.ask_bound === false ? `Questions do not use it yet${r.ask_reason ? `: ${r.ask_reason}` : '.'}` : 'Questions now use this mapping.'}`);
      refresh();
    },
  });
  const retire = useMutation({
    mutationFn: () => api.shadowRetire(id, reason.trim()),
    onSuccess: (r) => {
      setReason('');
      setSaid(`Release ${r.release_id} is retired.`);
      refresh();
    },
  });
  const setRateM = useMutation({
    mutationFn: () => api.shadowRate(id, Number(rate) / 100),
    onSuccess: (r) => {
      setSaid(`Sample rate is now ${pct(r.settings?.sample_rate, 0)}.`);
      refresh();
    },
  });

  if (q.isError) return <Notice role="alert">{errText(q.error)}</Notice>;
  const rel = q.data;
  if (!rel) return <p className="muted" role="status">Loading the release.</p>;
  const rep = rel.report;
  const block = promoteBlock(rel, who, Boolean(rep?.passing));
  const snap = rel.privilege_snapshot;
  const rateNow = rate === '' ? Math.round((rel.settings?.sample_rate ?? 0) * 100) : Number(rate);

  return (
    <>
      <p style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
        <Link to="/sources/shadow">All releases</Link>
        <strong className="mono" data-testid="release-id">{rel.release_id}</strong>
        <ReleaseTag state={rel.state} skipped={rel.shadow_skipped} />
        <span className="small muted">
          {rel.connector_id}, mapping {rel.version}
        </span>
      </p>
      <p role="status" data-testid="release-said" className="small">{said}</p>
      {rel.shadow_skipped ? (
        <Notice>This version was activated directly. It was never compared with the path before it. Its record is kept here so the history is complete.</Notice>
      ) : null}

      <div className="gov-grid">
        <section className="panel" aria-labelledby={`${uid}-rec`}>
          <div className="panel-h">
            <h2 id={`${uid}-rec`}>Record</h2>
          </div>
          <div className="panel-b">
            <dl className="facts" data-testid="release-record">
              <dt>Mapping</dt>
              <dd>
                version <span className="mono">{rel.version}</span>, hash <span className="mono">{short(rel.content_hash)}</span>. It cannot be edited.
              </dd>
              <dt>Author</dt>
              <dd>{rel.author}</dd>
              <dt>Reviewers</dt>
              <dd>{rel.reviewers.length ? rel.reviewers.join(', ') : 'none recorded'}</dd>
              <dt>Approved by</dt>
              <dd>
                {rel.approved_by}, {day(rel.approved_at)}
              </dd>
              <dt>Activated by</dt>
              <dd>
                {rel.activated_by ?? 'not yet'}
                {rel.activated_at ? `, ${day(rel.activated_at)}` : ''}
              </dd>
              <dt>Promoted by</dt>
              <dd>
                {rel.promoted_by ?? 'not yet'}
                {rel.promoted_at ? `, ${day(rel.promoted_at)}` : ''}
              </dd>
              {rel.retired_by ? (
                <>
                  <dt>Retired by</dt>
                  <dd>
                    {rel.retired_by}, {day(rel.retired_at)}: {rel.retire_reason}
                  </dd>
                </>
              ) : null}
              <dt>Compared with</dt>
              <dd>{rel.reference_kind === 'live' ? 'the live mapping' : rel.reference_kind === 'oracle' ? 'the oracle (nothing was live)' : rel.reference_kind === 'none' ? 'nothing: no live mapping and no oracle' : 'not started'}</dd>
              <dt>Sample rate</dt>
              <dd>{rel.settings ? `${pct(rel.settings.sample_rate, 0)} of real questions` : 'not started'}</dd>
              <dt>Source account</dt>
              <dd data-testid="privilege-snapshot">
                {!snap
                  ? 'not recorded yet'
                  : snap.write_access
                    ? `could write when activated; acknowledged by ${snap.acknowledged_by ?? 'an administrator'} until ${day(snap.expires_at)} (fingerprint ${snap.fingerprint?.slice(0, 8) ?? 'n/a'}). Promotion needs this set unchanged.`
                    : 'no write privileges when activated'}
              </dd>
            </dl>
          </div>
        </section>

        <section className="panel" aria-labelledby={`${uid}-act`}>
          <div className="panel-h">
            <h2 id={`${uid}-act`}>Decide</h2>
          </div>
          <div className="panel-b">
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <button type="button" className="btn" onClick={() => void q.refetch()} disabled={q.isFetching}>
                Refresh report
              </button>
            </div>
            {rel.state === 'shadow' && who.isAdmin ? (
              <p>
                <label className="lbl" htmlFor={`${uid}-rate`} style={{ display: 'inline', marginRight: 6 }}>
                  Sample rate (percent)
                </label>
                <input id={`${uid}-rate`} className="field" type="number" min={0} max={100} value={rate === '' ? String(rateNow) : rate} onChange={(e) => setRate(e.target.value)} style={{ width: 70 }} />{' '}
                <button type="button" className="btn" disabled={setRateM.isPending || !Number.isFinite(Number(rate)) || rate === ''} onClick={() => setRateM.mutate()}>
                  Set rate
                </button>
                <span className="small muted"> 0 pauses the comparison.</span>
              </p>
            ) : null}
            {setRateM.isError ? <Notice role="alert">{errText(setRateM.error)}</Notice> : null}

            {rel.state === 'shadow' ? (
              <form
                aria-label="Promote to live"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (!block) promote.mutate();
                }}
              >
                <label className="lbl" htmlFor={`${uid}-note`}>
                  Note for the record
                </label>
                <input id={`${uid}-note`} className="field" value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} style={{ width: '100%' }} />
                <p style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
                  <button type="submit" className="btn btn-primary" disabled={Boolean(block) || promote.isPending} aria-describedby={block ? `${uid}-block` : undefined}>
                    Promote to live
                  </button>
                  {block ? (
                    <span id={`${uid}-block`} className="small" data-testid="promote-block">
                      {block}
                    </span>
                  ) : (
                    <span className="small muted">The server checks your role, the author rule and the report again.</span>
                  )}
                </p>
                {promote.isError ? <Notice role="alert">{errText(promote.error)}</Notice> : null}
              </form>
            ) : null}

            {rel.state !== 'retired' && who.isAdmin ? (
              <form
                aria-label="Retire this release"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (reason.trim().length >= 3) retire.mutate();
                }}
              >
                <label className="lbl" htmlFor={`${uid}-why`}>
                  Reason for retiring
                </label>
                <input id={`${uid}-why`} className="field" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} style={{ width: '100%' }} />
                <p>
                  <button type="submit" className="btn" disabled={reason.trim().length < 3 || retire.isPending}>
                    Retire {rel.state === 'live' ? 'and unbind' : 'this release'}
                  </button>
                </p>
                {retire.isError ? <Notice role="alert">{errText(retire.error)}</Notice> : null}
              </form>
            ) : null}
            {!who.isAdmin && who.known ? <p className="small muted">Starting, pausing and retiring are administrator actions.</p> : null}
          </div>
        </section>
      </div>

      {rep ? (
        <section className="panel" aria-labelledby={`${uid}-rep`} style={{ marginTop: 14 }} data-testid="shadow-report" data-passing={rep.passing}>
          <div className="panel-h">
            <h2 id={`${uid}-rep`}>Shadow report</h2>
            <span className="tag" data-testid="report-verdict">
              <Glyph name={rep.passing ? 'check' : 'cross'} />
              {rep.passing ? 'Passes' : 'Does not pass'}
            </span>
          </div>
          <div className="panel-b">
            <dl className="readiness" aria-label="Shadow report figures">
              <div>
                <dt>Agreement</dt>
                <dd data-testid="agreement">{pct(rep.agreement.rate)}</dd>
              </div>
              <div>
                <dt>Queries compared</dt>
                <dd data-testid="compared">{rep.queries.compared}</dd>
              </div>
              <div>
                <dt>Disagreements</dt>
                <dd>{rep.queries.disagreed}</dd>
              </div>
              <div>
                <dt>Source queries, mapping per reference</dt>
                <dd>{ratio(rep.cost.queries_ratio)}</dd>
              </div>
              <div>
                <dt>Latency p95, reference / mapping</dt>
                <dd>
                  {rep.latency_ms.reference.p95} / {rep.latency_ms.shadow.p95} ms
                </dd>
              </div>
            </dl>
            <p className="small muted">
              Agreement of {rep.queries.agreed} in {rep.queries.compared}, 95 percent interval {pct(rep.agreement.wilson_low, 1)} to {pct(rep.agreement.wilson_high, 1)}. Questions seen {rep.asks.seen}, sampled {rep.asks.sampled}
              {rep.asks.dropped_busy ? `, dropped when busy ${rep.asks.dropped_busy}` : ''}. Errors in the reference path: {rep.queries.reference_errors}; refused or failed by the mapping: {rep.queries.shadow_errors}.
            </p>
            <h3 className="small">Criteria</h3>
            <ul className="checklist" data-testid="checks">
              {rep.checks.map((c) => (
                <li key={c.name} data-ok={c.ok}>
                  <Glyph name={c.ok ? 'check' : 'cross'} /> <strong>{c.ok ? 'Met' : 'Not met'}.</strong> {c.detail}
                </li>
              ))}
            </ul>
            {Object.keys(rep.disagreement_kinds).length ? (
              <p className="small">
                Kinds of disagreement: {Object.entries(rep.disagreement_kinds).map(([k, n]) => `${k.replace(/_/g, ' ')} ${n}`).join(', ')}.
              </p>
            ) : null}
            {rep.fields_not_mapped.length ? (
              <p className="small muted">
                Compared on the fields both paths carry. The reviewed mapping leaves out: <span className="mono">{rep.fields_not_mapped.join(', ')}</span>.
              </p>
            ) : null}
          </div>
        </section>
      ) : null}

      {rep ? <Examples examples={rep.examples} /> : null}

      <section className="panel" aria-labelledby={`${uid}-hist`} style={{ marginTop: 14 }}>
        <div className="panel-h">
          <h2 id={`${uid}-hist`}>History</h2>
        </div>
        <div className="panel-b">
          <table className="data" aria-label="Release history">
            <thead>
              <tr>
                <th scope="col">When</th>
                <th scope="col">Change</th>
                <th scope="col">By</th>
                <th scope="col">Note</th>
              </tr>
            </thead>
            <tbody>
              {(rel.history ?? []).map((h, i) => (
                <tr key={i}>
                  <td>{day(h.at)}</td>
                  <td>
                    {h.from_state ?? 'new'} to {h.to_state}
                  </td>
                  <td>{h.by}</td>
                  <td>{h.note || (h.report_id ? `report ${h.report_id}` : '')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}

function Examples({ examples }: { examples: ShadowExample[] }) {
  const uid = useId();
  return (
    <section className="panel" aria-labelledby={`${uid}-ex`} style={{ marginTop: 14 }}>
      <div className="panel-h">
        <h2 id={`${uid}-ex`}>Disagreements</h2>
        <span className="small muted">Values are shapes: letters A or a, digits 9. Plain codes appear only for non-personal categories.</span>
      </div>
      <div className="panel-b">
        {examples.length === 0 ? (
          <p className="muted" data-testid="no-disagreements">
            No disagreements so far.
          </p>
        ) : (
          <table className="data" aria-label="Disagreement examples" data-testid="examples">
            <thead>
              <tr>
                <th scope="col">Kind</th>
                <th scope="col">Query</th>
                <th scope="col">Reference path</th>
                <th scope="col">Mapping</th>
                <th scope="col">Note</th>
              </tr>
            </thead>
            <tbody>
              {examples.map((e, i) => (
                <tr key={i} style={{ height: 'auto' }}>
                  <td>{e.kind.replace(/_/g, ' ')}</td>
                  <td>{e.label || e.entity}</td>
                  <td className="mono">{cells(e.reference)}</td>
                  <td className="mono">{cells(e.shadow)}</td>
                  <td>{e.note}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </section>
  );
}
