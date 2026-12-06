import { useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from '@tanstack/react-router';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Radio, RadioGroup } from 'react-aria-components';
import type { Claim, FeedbackInput, Workspace } from '@ella/api-client';
import {
  DISPOSITION_ORDER,
  DispositionTag,
  EvidenceChip,
  HumanInk,
  MachineInk,
  Notice,
  Overlay,
} from '@ella/ui';
import { useEvidence } from '@ella/view-registry';
import { useApi } from '../api';
import { FreeTextNotice } from '../components/FreeTextNotice';
import { RecommendationPanel } from '../components/RecommendationPanel';
import { TriageViews, type EvidenceTab } from '../components/TriageViews';
import { useKeys } from '../lib/keys';
import { useEvidenceStore } from '../state/evidence';
import { useTriage } from '../state/triage';

const WHY: { key: NonNullable<FeedbackInput['differs_because']>; label: string }[] = [
  { key: 'missing_data', label: 'Missing data' },
  { key: 'wrong_reasoning', label: 'Wrong reasoning' },
  { key: 'policy_difference', label: 'Policy difference' },
  { key: 'other', label: 'Other' },
];

function ClaimList({ claims, empty }: { claims: Claim[]; empty: React.ReactNode }) {
  const ev = useEvidence();
  if (claims.length === 0) return <p className="muted small">{empty}</p>;
  return (
    <ul style={{ paddingLeft: 18, margin: 0 }}>
      {claims.map((c) => (
        <li key={c.id} style={{ marginBottom: 6 }}>
          {c.text} {c.evidence_ids.map((e) => <EvidenceChip key={e} meta={ev.meta(e)} onOpen={ev.open} />)}
        </li>
      ))}
    </ul>
  );
}

const errText = (e: unknown) => (e instanceof Error ? e.message : 'The request failed.');

export function Triage() {
  const { alertId } = useParams({ from: '/alerts/$alertId' });
  const api = useApi();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const ev = useEvidence();
  const store = useTriage();
  const draft = store.get(alertId);
  const [evOpen, setEvOpen] = useState(false);
  const [tab, setTab] = useState<EvidenceTab>('flows');
  const [copyText, setCopyText] = useState<string | null>(null);
  const [note, setNote] = useState('');
  const [say, setSay] = useState('');
  const registerEvidence = useEvidenceStore((s) => s.register);

  const alerts = useQuery({ queryKey: ['alerts', api.mode], queryFn: () => api.alerts(), retry: false });
  const wsKey = ['workspace', api.mode, alertId];
  const ws = useQuery({ queryKey: wsKey, retry: false, queryFn: () => api.workspace(alertId) });
  const w = ws.data;
  const setW = (next: Workspace) => qc.setQueryData(wsKey, next);

  useEffect(() => {
    if (!w?.run) return;
    registerEvidence(w.evidence.map((r) => ({ id: r.evidence_id, tool: r.tool, rowCount: r.row_count, hash: r.content_hash, kind: 'query' })));
    store.markOpened(alertId);
    // Registering the same items again is harmless, and the store functions are stable.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [w?.run?.run_id, w?.evidence.length]);

  const run = useMutation({ mutationFn: () => api.runTriage(alertId), onSuccess: setW });
  const assess = useMutation({
    mutationFn: () =>
      api.assess(alertId, { run_id: w?.run?.run_id ?? '', view: (draft.view ?? 'NOT_SURE') as never, reason: draft.reason.trim() }),
    onSuccess: (next) => {
      setW(next);
      setSay('Your view is recorded. The assistant view is now shown.');
    },
  });
  const rec = w?.recommendation ?? null;
  const agrees = w?.assessment && rec ? w.assessment.view === rec.disposition : false;
  const feedback = useMutation({
    mutationFn: () =>
      api.feedback(alertId, {
        run_id: w?.run?.run_id ?? '',
        independent_review: draft.independent,
        reviewed_evidence_ids: draft.reviewed,
        ...(agrees ? {} : { differs_because: draft.disagreeWhy as never }),
      }),
    onSuccess: setW,
  });
  const addNote = useMutation({
    mutationFn: () => api.note(alertId, note.trim()),
    onSuccess: (next) => {
      setW(next);
      setNote('');
    },
  });

  const promote = useMutation({
    mutationFn: () => api.promote(alertId),
    onSuccess: (r) => void navigate({ to: '/investigations', search: { id: r.investigation.investigation_id } }),
  });
  const copy = useMutation({
    mutationFn: () => api.rationale(alertId),
    onSuccess: (r) => {
      // The server has audited the request. If the browser refuses the clipboard, the text is shown to copy by hand.
      const done = () => setSay('Rationale copied as plain text. Nothing was sent anywhere.');
      const nope = () => {
        setCopyText(r.text);
        setSay('The browser blocked the clipboard. The text is shown so you can copy it.');
      };
      if (navigator.clipboard?.writeText) void navigator.clipboard.writeText(r.text).then(done, nope);
      else nope();
    },
  });
  const showTab = (t: EvidenceTab) => {
    setTab(t);
    requestAnimationFrame(() => document.querySelector<HTMLElement>('[aria-label="Evidence views"] [role="tab"][aria-selected="true"]')?.focus());
  };
  const toggleTable = () => document.querySelector<HTMLElement>('[data-testid="evidence-tabs"] [role="tabpanel"] button[aria-pressed]')?.click();

  const alertRow = alerts.data?.find((a) => a.alert_id === alertId);
  const idx = alerts.data?.findIndex((a) => a.alert_id === alertId) ?? -1;
  const go = (d: number) => {
    const n = alerts.data?.[idx + d];
    if (n) void navigate({ to: '/alerts/$alertId', params: { alertId: n.alert_id } });
  };

  const canRecord = Boolean(w?.run) && Boolean(draft.view) && (draft.view === 'NOT_SURE' || draft.reason.trim().length >= 3) && !w?.assessment;
  const record = () => {
    if (!w?.run) setSay('The assistant has not run on this alert yet.');
    else if (w.assessment) setSay('Your view is already recorded.');
    else if (!canRecord) setSay('Choose your own view and give a short reason first. Then press r.');
    else assess.mutate();
  };

  useKeys({
    r: record,
    e: () => setEvOpen(true),
    n: () => document.getElementById('note-box')?.focus(),
    c: () => {
      if (!copy.isPending) copy.mutate();
    },
    f: () => w?.run && showTab('flows'),
    t: () => w?.run && showTab('timeline'),
    g: () => w?.run && showTab('network'),
    v: () => w?.run && toggleTable(),
    '[': () => go(-1),
    ']': () => go(1),
  });

  const claims = w?.claims ?? [];
  const supports = claims.filter((c) => c.polarity === 'supports_suspicion');
  const mitigates = claims.filter((c) => c.polarity === 'mitigates');
  const neutral = claims.filter((c) => c.polarity === 'neutral');
  const failed = w ? Object.entries(w.coverage).filter(([, v]) => v !== 'ok').map(([k]) => k) : [];
  const checked = w ? Object.entries(w.coverage).filter(([, v]) => v === 'ok').map(([k]) => k) : [];
  const alertEv = w?.evidence.find((e) => e.tool.startsWith('alerts'));
  const feedbackReady = agrees ? draft.reviewed.length > 0 || draft.independent : Boolean(draft.disagreeWhy);

  return (
    <div className="triage">
      <div className="page-head">
        <Link to="/alerts" className="small">Alerts</Link>
        <h1 className="mono">{alertId}</h1>
        <span>{w ? `${w.alert.scenario}. ${w.alert.rule_text}` : ''}</span>
        <span className="small">
          Subject <span className="mono">{w?.alert.customer ?? alertRow?.customer_id ?? '...'}</span>, account{' '}
          <span className="mono">{w?.alert.account ?? alertRow?.account_id ?? '...'}</span>
        </span>
        <span className="small muted">Source status: {w?.alert.status ?? alertRow?.status ?? '...'}</span>
        <span style={{ marginLeft: 'auto', display: 'flex', gap: 6 }} className="no-print" role="group" aria-label="Alert actions">
          <button type="button" className="btn" disabled={!w || copy.isPending} onClick={() => copy.mutate()}>
            Copy rationale <kbd>c</kbd>
          </button>
          <button type="button" className="btn" disabled={!w?.run || promote.isPending} onClick={() => promote.mutate()}>
            {promote.isPending ? 'Opening…' : 'Promote to investigation'}
          </button>
        </span>
      </div>
      {promote.isError ? <Notice role="alert">The investigation could not be opened: {errText(promote.error)}</Notice> : null}
      {copy.isError ? <Notice role="alert">The rationale could not be prepared: {errText(copy.error)}</Notice> : null}
      {ws.isError ? <Notice role="alert">The alert could not be loaded: {errText(ws.error)}</Notice> : null}
      {w && !w.run ? (
        <Notice>
          The assistant has not run on this alert. Running it calls the model and is logged.{' '}
          <button type="button" className="btn" onClick={() => run.mutate()} disabled={run.isPending}>
            {run.isPending ? 'Running…' : 'Run the assistant'}
          </button>
        </Notice>
      ) : null}
      {run.isError ? <Notice role="alert">The assistant run failed: {errText(run.error)}</Notice> : null}
      {w?.run ? <FreeTextNotice report={w.free_text_notice} /> : null}

      <div className="triage-cols">
        <section aria-labelledby="col-facts" className="col col-facts">
          <h2 id="col-facts" className="col-h">1 Alert facts</h2>
          <div data-ink="source">
            <dl className="facts">
              <dt>Rule</dt>
              <dd>{w?.alert.scenario} {alertEv ? <EvidenceChip meta={ev.meta(alertEv.evidence_id)} onOpen={ev.open} /> : null}</dd>
              <dt>Score</dt>
              <dd className="mono">{w?.alert.score.toFixed(2)}</dd>
              <dt>Window</dt>
              <dd>{w?.alert.window_start} to {w?.alert.window_end}</dd>
              <dt>Raised</dt>
              <dd>{w?.alert.created_date}</dd>
              <dt>What the rule looks for</dt>
              <dd>{w?.alert.rule_text}</dd>
            </dl>
          </div>
          <MachineInk as="section" aria-label="Explain this alert">
            <h3 style={{ fontSize: '0.85rem', margin: '0 0 4px' }}>Explain this alert</h3>
            {w?.run ? (
              <>
                <ClaimList claims={neutral} empty="Nothing to add beyond the facts." />
                {w.indicator_hits.length > 0 ? (
                  <p className="small" style={{ marginTop: 8 }}>
                    Indicators met: {w.indicator_hits.map((h) => h.indicator_id).join(', ')}.
                  </p>
                ) : null}
              </>
            ) : (
              <p className="small muted">Appears once the assistant has run. The rule description above comes from the monitoring platform.</p>
            )}
          </MachineInk>
        </section>

        <section aria-labelledby="col-ev" className="col col-ev">
          <h2 id="col-ev" className="col-h">2 Evidence</h2>
          {w?.run ? <TriageViews w={w} tab={tab} onTab={setTab} /> : <Notice>No evidence has been gathered yet.</Notice>}
          <div className="two-sided">
            <section aria-labelledby="sup-h">
              <h3 id="sup-h">Supports suspicion</h3>
              <ClaimList claims={supports} empty={<>None found. Checks done: {checked.join(', ') || 'none'}.</>} />
            </section>
            <section aria-labelledby="mit-h">
              <h3 id="mit-h">Mitigates suspicion</h3>
              <ClaimList claims={mitigates} empty={<>None found. Checks done: {checked.join(', ') || 'none'}.</>} />
            </section>
          </div>
          {w?.run ? (
            <p className="small" data-testid="not-checked">
              <strong>Not checked:</strong>{' '}
              {failed.length + w.not_evaluated.length === 0
                ? 'nothing was skipped.'
                : [...failed.map((f) => `${f} source failed`), ...w.not_evaluated.map((n) => `${n} not evaluated`)].join('; ') + '.'}
            </p>
          ) : null}
        </section>

        <section aria-labelledby="col-as" className="col col-as">
          <h2 id="col-as" className="col-h">3 Assessment</h2>
          <fieldset className="assess">
            <legend>Your provisional view</legend>
            <RadioGroup
              aria-label="Your provisional view"
              value={w?.assessment?.view ?? draft.view ?? ''}
              onChange={(v) => store.patch(alertId, { view: v })}
              isDisabled={Boolean(w?.assessment)}
            >
              {DISPOSITION_ORDER.map((d) => (
                <Radio key={d} value={d} className="radio">
                  <span className="radio-dot" aria-hidden="true" />
                  <DispositionTag value={d} />
                </Radio>
              ))}
            </RadioGroup>
            <label className="lbl" htmlFor="reason" style={{ marginTop: 8 }}>
              Reason, one line
            </label>
            <textarea
              id="reason"
              className="field"
              rows={2}
              value={w?.assessment?.reason ?? draft.reason}
              disabled={Boolean(w?.assessment)}
              onChange={(e) => store.patch(alertId, { reason: e.target.value })}
            />
            {!w?.assessment ? (
              <button type="button" className="btn btn-primary" style={{ marginTop: 8 }} aria-disabled={!canRecord || assess.isPending} onClick={record}>
                Record my view and show the assistant view <kbd>r</kbd>
              </button>
            ) : null}
          </fieldset>
          <p className="visually-hidden" role="status" aria-live="polite">{say}</p>
          {say ? <p className="small" aria-hidden="true">{say}</p> : null}
          {assess.isError ? <Notice role="alert">{errText(assess.error)}</Notice> : null}

          {!w?.revealed ? (
            <section className="hidden-rec" aria-label="Assistant view, hidden" data-testid="rec-hidden">
              <p className="small muted">
                The assistant view is not shown until you record your own. Both are kept side by side afterwards.
              </p>
              <div aria-hidden="true" className="bars">
                <span /><span /><span />
              </div>
            </section>
          ) : rec && w?.run ? (
            <RecommendationPanel alertId={alertId} runId={w.run.run_id} />
          ) : null}

          {w?.revealed && rec && w.assessment ? (
            <section className="feedback" aria-label="Your decision on the recommendation">
              <p>
                Your view: <DispositionTag value={w.assessment.view} /> Assistant: <DispositionTag value={rec.disposition} />
              </p>
              {w.feedback ? (
                <p className="small" role="status" data-testid="feedback-recorded">
                  Your feedback is recorded: {w.feedback.agrees ? 'you agree with the assistant' : `you differ (${String(w.feedback.differs_because ?? '').replace(/_/g, ' ')})`}.
                </p>
              ) : (
                <>
                  {!agrees ? (
                    <>
                      <label className="lbl" htmlFor="why">Why do you differ?</label>
                      <select id="why" className="field" value={draft.disagreeWhy} onChange={(e) => store.patch(alertId, { disagreeWhy: e.target.value })}>
                        <option value="">Choose</option>
                        {WHY.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}
                      </select>
                    </>
                  ) : (
                    <fieldset style={{ border: 0, padding: 0, margin: 0 }}>
                      <legend className="small">Which evidence did you review? Agreeing needs at least one.</legend>
                      {w.evidence.map((e) => (
                        <label key={e.evidence_id} className="small" style={{ display: 'flex', gap: 6, minHeight: 24 }}>
                          <input
                            type="checkbox"
                            checked={draft.reviewed.includes(e.evidence_id)}
                            onChange={() =>
                              store.patch(alertId, {
                                reviewed: draft.reviewed.includes(e.evidence_id) ? draft.reviewed.filter((x) => x !== e.evidence_id) : [...draft.reviewed, e.evidence_id],
                              })
                            }
                          />
                          <span className="mono">{e.evidence_id}</span> {e.tool}
                        </label>
                      ))}
                      <label className="small" style={{ display: 'flex', gap: 6, minHeight: 24 }}>
                        <input type="checkbox" checked={draft.independent} onChange={(e) => store.patch(alertId, { independent: e.target.checked })} />
                        I reviewed independently
                      </label>
                    </fieldset>
                  )}
                  <button
                    type="button"
                    className="btn"
                    style={{ marginTop: 8 }}
                    aria-disabled={!feedbackReady || feedback.isPending}
                    onClick={() => {
                      if (feedbackReady) feedback.mutate();
                      else setSay('Choose a reason, or tick what you reviewed.');
                    }}
                  >
                    Record my feedback
                  </button>
                  {feedback.isError ? <Notice role="alert">{errText(feedback.error)}</Notice> : null}
                </>
              )}
            </section>
          ) : null}

          <section aria-label="Notes" style={{ marginTop: 14 }}>
            <h3 className="small">Notes</h3>
            {(w?.notes ?? []).map((n, i) => (
              <HumanInk key={i} by="You" at={n.recorded_at.slice(0, 16).replace('T', ' ')}>{n.text}</HumanInk>
            ))}
            <label className="lbl" htmlFor="note-box">Add a note <kbd>n</kbd></label>
            <textarea id="note-box" className="field" rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
            <button type="button" className="btn" disabled={!note.trim() || addNote.isPending} onClick={() => addNote.mutate()}>
              Add note
            </button>
            {addNote.isError ? <Notice role="alert">{errText(addNote.error)}</Notice> : null}
          </section>
        </section>
      </div>
      <div className="triage-keys small muted no-print">
        <kbd>e</kbd> evidence list <kbd>f</kbd> flows <kbd>t</kbd> timeline <kbd>g</kbd> network <kbd>v</kbd> chart or table <kbd>n</kbd> note{' '}
        <kbd>c</kbd> copy rationale <kbd>r</kbd> record view <kbd>[</kbd> <kbd>]</kbd> previous, next alert
      </div>
      <Overlay title="Rationale, to copy by hand" isOpen={copyText !== null} onClose={() => setCopyText(null)}>
        <textarea className="field" readOnly rows={14} style={{ minWidth: 'min(640px, 80vw)' }} value={copyText ?? ''} aria-label="Rationale text" onFocus={(e) => e.currentTarget.select()} />
      </Overlay>
      <Overlay title="Evidence for this alert" isOpen={evOpen} onClose={() => setEvOpen(false)} side="right">
        {w?.run ? (
          <ul style={{ listStyle: 'none', padding: 0 }}>
            {w.evidence.map((e) => (
              <li key={e.evidence_id} style={{ marginBottom: 8 }}>
                <EvidenceChip meta={ev.meta(e.evidence_id)} onOpen={(id) => { setEvOpen(false); ev.open(id); }} /> {e.tool}, {e.row_count} rows
              </li>
            ))}
          </ul>
        ) : (
          <p>No evidence yet.</p>
        )}
      </Overlay>
    </div>
  );
}
