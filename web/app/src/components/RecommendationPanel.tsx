import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import type { ChallengeResult, ClaimCheck, RecommendationPanel as Panel } from '@ella/api-client';
import { ConfidenceBand, DispositionTag, EvidenceChip, MachineInk, Notice, Overlay } from '@ella/ui';
import { useEvidence } from '@ella/view-registry';
import { useApi } from '../api';

const errText = (e: unknown) => (e instanceof Error ? e.message : 'The request failed.');
const STATUS_WORD: Record<string, string> = { met: 'Met', not_met: 'Not met', could_not_evaluate: 'Could not evaluate' };

function Claims({ claims, empty }: { claims: ClaimCheck[]; empty: string }) {
  const ev = useEvidence();
  if (claims.length === 0) return <p className="small muted">{empty}</p>;
  return (
    <ul style={{ paddingLeft: 18, margin: 0 }}>
      {claims.map((c) => (
        <li key={c.claim_id} style={{ marginBottom: 4 }}>
          {c.struck ? <s data-struck="true">{c.text}</s> : c.text}{' '}
          {c.struck ? <span className="small">({c.verification}{c.reason ? `: ${c.reason}` : ''})</span> : null}{' '}
          {c.evidence_ids.map((e) => <EvidenceChip key={e} meta={ev.meta(e)} onOpen={ev.open} />)}
        </li>
      ))}
    </ul>
  );
}

function Trace({ p }: { p: Panel }) {
  const ev = useEvidence();
  return (
    <div>
      <p className="small muted">
        The steps the assistant took, in order, with the tools it used, the evidence each step produced and what the citation checker
        decided about each claim. A claim the checker did not pass is struck through.
      </p>
      <ol aria-label="Steps" style={{ paddingLeft: 20 }}>
        {p.steps.map((s) => (
          <li key={s.step} style={{ marginBottom: 8 }}>
            <strong>{s.label}.</strong> {s.detail}
            {s.tools.length > 0 ? <div className="small">Tools: <span className="mono">{s.tools.join(', ')}</span></div> : null}
            {s.evidence_ids.length > 0 ? (
              <div className="small">Evidence: {s.evidence_ids.map((e) => <EvidenceChip key={e} meta={ev.meta(e)} onOpen={ev.open} />)}</div>
            ) : null}
          </li>
        ))}
      </ol>
      <h3 className="small">Citation checker, per claim</h3>
      <table className="data" aria-label="Citation checker result per claim">
        <thead>
          <tr>
            <th scope="col">Claim</th>
            <th scope="col">Result</th>
            <th scope="col">Evidence</th>
          </tr>
        </thead>
        <tbody>
          {p.claims.map((c) => (
            <tr key={c.claim_id}>
              <td style={{ whiteSpace: 'normal', height: 'auto', padding: '4px 8px' }}>
                <span className="mono small">{c.claim_id}</span> {c.struck ? <s>{c.text}</s> : c.text}
              </td>
              <td>{c.verification}{c.reason ? `: ${c.reason}` : ''}</td>
              <td>{c.evidence_ids.map((e) => <EvidenceChip key={e} meta={ev.meta(e)} onOpen={ev.open} />)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Challenge({ p, c }: { p: Panel; c: ChallengeResult }) {
  return (
    <div data-testid="challenge-result">
      <p className="small">{c.note}</p>
      <div className="two-sided" style={{ marginTop: 6 }}>
        <section aria-label="Original reading">
          <h4 style={{ margin: '0 0 4px', fontSize: '0.85rem' }}>Original reading</h4>
          <p style={{ margin: '0 0 4px' }}><DispositionTag value={p.disposition} /></p>
          <Claims claims={p.claims} empty="No claims." />
        </section>
        <section aria-label="Challenge: the other side">
          <h4 style={{ margin: '0 0 4px', fontSize: '0.85rem' }}>Challenge: the other side</h4>
          <p style={{ margin: '0 0 4px' }}>
            <DispositionTag value={c.challenge.disposition} />
            {c.challenge.proposed_disposition !== c.challenge.disposition ? <span className="small"> proposed <DispositionTag value={c.challenge.proposed_disposition} /></span> : null}
          </p>
          <Claims claims={c.challenge.claims} empty="No claims." />
          {c.challenge.floor_applied.length > 0 ? <p className="small">Policy floor: {c.challenge.floor_applied.join(', ')}.</p> : null}
        </section>
      </div>
      <p className="small muted">
        Model <span className="mono">{c.challenge.model_id}</span>, prompt <span className="mono">{c.challenge.prompt_version}</span>. Not stored: nothing was written.
      </p>
    </div>
  );
}

/**
 * The recommendation panel. The order is fixed: what was reviewed and what is missing come first, the suggested
 * disposition comes last. It is machine ink throughout. The server sends it only after the analyst has recorded
 * a view, so this component is mounted only once the workspace says it is revealed.
 */
export function RecommendationPanel({ alertId, runId }: { alertId: string; runId: string }) {
  const api = useApi();
  const ev = useEvidence();
  const q = useQuery({ queryKey: ['panel', api.mode, alertId, runId], queryFn: () => api.panel(alertId), retry: false });
  const [why, setWhy] = useState(false);
  const [side, setSide] = useState(false);
  const challenge = useMutation({ mutationFn: () => api.challenge(alertId, runId), onSuccess: () => setSide(true) });
  const replay = useMutation({ mutationFn: () => api.replay(runId) });

  if (q.isPending) return <p className="muted small" role="status">Loading the recommendation…</p>;
  if (q.isError) return <Notice role="alert">The recommendation panel could not be loaded: {errText(q.error)}</Notice>;
  const p = q.data;
  const met = p.indicators.filter((i) => i.status === 'met');
  const notMet = p.indicators.filter((i) => i.status === 'not_met');
  const skipped = p.indicators.filter((i) => i.status === 'could_not_evaluate');
  const live = p.claims.filter((c) => !c.struck);
  const supports = live.filter((c) => c.polarity === 'supports_suspicion');
  const mitigates = live.filter((c) => c.polarity === 'mitigates');
  const struck = p.claims.filter((c) => c.struck);
  const r = p.run;

  return (
    <MachineInk as="section" aria-label="Assistant recommendation" data-testid="rec-shown">
      <h3 style={{ fontSize: '0.85rem', margin: '0 0 4px' }}>Recommendation (advisory)</h3>
      <p className="small" style={{ margin: '0 0 6px' }}>
        Evidence reviewed: {p.evidence_reviewed} items. Indicators: {met.length} met, {notMet.length} not met, {skipped.length} could not be evaluated.
      </p>
      <details className="small" style={{ margin: '0 0 8px' }}>
        <summary>Indicators, one by one</summary>
        <table className="data" aria-label="Indicators">
          <thead>
            <tr><th scope="col">Indicator</th><th scope="col">Result</th></tr>
          </thead>
          <tbody>
            {p.indicators.map((i) => (
              <tr key={i.indicator_id}>
                <td style={{ whiteSpace: 'normal', height: 'auto', padding: '3px 8px' }}>
                  <span className="mono">{i.indicator_id}</span> {i.title}
                  {i.evidence_ids.map((e) => <EvidenceChip key={e} meta={ev.meta(e)} onOpen={ev.open} />)}
                </td>
                <td>{STATUS_WORD[i.status]}{i.polarity ? `, ${i.polarity.replace(/_/g, ' ')}` : ''}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>

      <div className="two-sided" style={{ marginTop: 4 }}>
        <section aria-label="Verified claims that support suspicion">
          <h4 style={{ margin: '0 0 4px', fontSize: '0.8rem' }}>Supports</h4>
          <Claims claims={supports} empty="Nothing verified." />
        </section>
        <section aria-label="Verified claims that mitigate">
          <h4 style={{ margin: '0 0 4px', fontSize: '0.8rem' }}>Mitigates</h4>
          <Claims claims={mitigates} empty="Nothing verified." />
        </section>
      </div>
      {struck.length > 0 ? (
        <section aria-label="Claims the checker did not pass" style={{ marginTop: 6 }}>
          <h4 style={{ margin: '0 0 4px', fontSize: '0.8rem' }}>Not passed by the citation checker</h4>
          <Claims claims={struck} empty="" />
        </section>
      ) : null}

      <h4 style={{ margin: '10px 0 4px', fontSize: '0.8rem' }}>Gaps</h4>
      {p.gaps.length ? <ul style={{ paddingLeft: 18, margin: 0 }}>{p.gaps.map((g) => <li key={g}>{g}</li>)}</ul> : <p className="small muted">None recorded.</p>}

      <div style={{ margin: '10px 0 4px' }}>
        <ConfidenceBand band={p.confidence.band} reasons={p.confidence.reasons} />
        {p.confidence.would_be_higher_if.length > 0 ? (
          <div className="small" style={{ marginTop: 4 }}>
            <strong>It would be higher if:</strong>
            <ul style={{ paddingLeft: 18, margin: '2px 0 0' }}>{p.confidence.would_be_higher_if.map((x) => <li key={x}>{x}</li>)}</ul>
          </div>
        ) : null}
        <p className="small muted" style={{ margin: '4px 0 0' }}>Not calibrated. {p.confidence.basis}</p>
      </div>

      <h4 style={{ margin: '10px 0 4px', fontSize: '0.8rem' }}>Human checks before acting: {p.human_checks.length}</h4>
      <ul style={{ paddingLeft: 18, margin: 0 }}>{p.human_checks.map((c) => <li key={c}>{c}</li>)}</ul>

      <p style={{ margin: '12px 0 4px' }} data-testid="suggested">
        Suggested disposition: <DispositionTag value={p.disposition} />
        {p.floor_applied.length > 0 ? <span className="small"> (policy floor applied; the model proposed <DispositionTag value={p.proposed_disposition} />)</span> : null}
      </p>

      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', margin: '8px 0' }} role="group" aria-label="Reasoning tools">
        <button type="button" className="btn" onClick={() => setWhy(true)}>Why? Reasoning and evidence</button>
        <button type="button" className="btn" disabled={challenge.isPending} onClick={() => challenge.mutate()}>
          {challenge.isPending ? 'Arguing the other side…' : 'Challenge this'}
        </button>
        <button type="button" className="btn" disabled={replay.isPending} onClick={() => replay.mutate()}>
          {replay.isPending ? 'Replaying…' : 'Replay'}
        </button>
      </div>
      <p className="visually-hidden" role="status" aria-live="polite">
        {replay.data ? (replay.data.match ? 'Replay matches the stored run.' : 'Replay does not match the stored run.') : ''}
      </p>
      {replay.data ? (
        <p className="small" data-testid="replay-result">
          {replay.data.match
            ? 'Replay matches the stored run byte for byte.'
            : replay.data.code === 'free_text_policy_changed'
              ? `Replay does not match, because the free-text setup changed after this run. ${replay.data.why ?? ''}`
              : 'Replay does not match the stored run. Treat this recommendation with care and tell an administrator.'}
        </p>
      ) : null}
      {replay.isError ? <Notice role="alert">Replay failed: {errText(replay.error)}</Notice> : null}
      {challenge.isError ? <Notice role="alert">The challenge could not run: {errText(challenge.error)}</Notice> : null}

      <p className="small muted" style={{ margin: 0 }} data-testid="run-line">
        Version {r.version}, run <span className="mono">{r.run_id}</span>. Model <span className="mono">{r.model_id}</span> ({r.model_tier}), prompt{' '}
        <span className="mono">{r.prompt_version}</span>, indicator pack <span className="mono">{r.indicator_pack_version}</span>, rubric{' '}
        <span className="mono">{r.rubric_version}</span>.
      </p>

      <Overlay title="Why this recommendation" isOpen={why} onClose={() => setWhy(false)}>
        <div style={{ minWidth: 'min(760px, 88vw)' }}><Trace p={p} /></div>
      </Overlay>
      <Overlay title="Challenge this: the other side, from the same evidence" isOpen={side && challenge.data !== undefined} onClose={() => setSide(false)}>
        <div style={{ minWidth: 'min(860px, 90vw)' }}>{challenge.data ? <Challenge p={p} c={challenge.data} /> : null}</div>
      </Overlay>
    </MachineInk>
  );
}
