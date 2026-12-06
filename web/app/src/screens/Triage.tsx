import { useMemo, useState } from 'react';
import { Link, useNavigate, useParams } from '@tanstack/react-router';
import { useQuery } from '@tanstack/react-query';
import { Radio, RadioGroup } from 'react-aria-components';
import type { Claim, TriageOutput } from '@ella/api-client';
import {
  ConfidenceBand,
  DISPOSITION_ORDER,
  DispositionTag,
  EvidenceChip,
  HumanInk,
  MachineInk,
  Notice,
  Overlay,
  TabSet,
  dispositionLabel,
} from '@ella/ui';
import { useEvidence } from '@ella/view-registry';
import { useApi } from '../api';
import { WidgetFrame } from '../components/WidgetFrame';
import { useKeys } from '../lib/keys';
import { config } from '../config';
import { useEvidenceStore } from '../state/evidence';
import { useTriage } from '../state/triage';

const RULE_TEXT: Record<string, string> = {
  'RAPID-MOVEMENT': 'Large inbound funds moved out again within days.',
  'STRUCT-CASH': 'Repeated cash deposits just under the reporting threshold.',
  'HIGH-RISK-GEO': 'Payments to jurisdictions on the high-risk list.',
  'WATCHLIST-PAYMENT': 'Payment to a counterparty that matches the watchlist.',
};

const WHY = ['Missing data', 'Wrong reasoning', 'Policy difference', 'Other'];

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

function rationaleText(alertId: string, out: TriageOutput | undefined, revealed: boolean, view: string | null, reason: string): string {
  const lines = [`Alert ${alertId}. Advisory draft, not a decision.`];
  if (view) lines.push(`Analyst view: ${dispositionLabel(view)}. ${reason}`);
  if (out) {
    for (const c of out.claims) lines.push(`- ${c.text} [${c.evidence_ids.join(', ')}]`);
    if (revealed) lines.push(`Assistant suggestion: ${dispositionLabel(out.recommendation.disposition)}.`);
  }
  lines.push('Values are tokens. Nothing was sent to any system.');
  return lines.join('\n');
}

export function Triage() {
  const { alertId } = useParams({ from: '/alerts/$alertId' });
  const api = useApi();
  const navigate = useNavigate();
  const ev = useEvidence();
  const store = useTriage();
  const local = store.get(alertId);
  const [tab, setTab] = useState('flows');
  const [evOpen, setEvOpen] = useState(false);
  const [note, setNote] = useState('');
  const [say, setSay] = useState('');
  const [started, setStarted] = useState(config.mode === 'mock');
  const registerEvidence = useEvidenceStore((s) => s.register);

  const alerts = useQuery({ queryKey: ['alerts', api.mode], queryFn: () => api.alerts(), retry: false });
  const alert = alerts.data?.find((a) => a.alert_id === alertId);
  const triage = useQuery({
    queryKey: ['triage', api.mode, alertId],
    enabled: started,
    retry: false,
    staleTime: Infinity,
    queryFn: async () => {
      const out = await api.triage(alertId);
      registerEvidence(out.evidence.map((r) => ({ id: r.evidence_id, tool: r.tool, rowCount: r.row_count, hash: r.content_hash, kind: 'query' })));
      store.markOpened(alertId);
      return out;
    },
  });
  const views = useQuery({ queryKey: ['triage-views', api.mode, alertId], queryFn: () => api.triageViews(alertId), retry: false, staleTime: Infinity });
  const out = triage.data;

  const idx = alerts.data?.findIndex((a) => a.alert_id === alertId) ?? -1;
  const go = (d: number) => {
    const n = alerts.data?.[idx + d];
    if (n) void navigate({ to: '/alerts/$alertId', params: { alertId: n.alert_id } });
  };

  const canReveal = Boolean(local.view) && (local.view === 'NOT_SURE' || local.reason.trim().length >= 3) && Boolean(out);
  const reveal = () => {
    if (!out) setSay('The assistant view is not ready yet.');
    else if (!canReveal) setSay('Record your own view and a short reason first. Then press r.');
    else {
      store.patch(alertId, { revealed: true });
      setSay('Assistant view revealed.');
    }
  };

  useKeys({
    r: reveal,
    e: () => setEvOpen(true),
    g: () => setTab('network'),
    t: () => setTab('timeline'),
    n: () => document.getElementById('note-box')?.focus(),
    c: () => {
      const text = rationaleText(alertId, out, local.revealed, local.view, local.reason);
      void navigator.clipboard?.writeText(text).then(
        () => setSay('Rationale copied as plain text.'),
        () => setSay('Copy was blocked by the browser.'),
      );
    },
    '[': () => go(-1),
    ']': () => go(1),
  });

  const claims = out?.claims ?? [];
  const supports = claims.filter((c) => c.polarity === 'supports_suspicion');
  const mitigates = claims.filter((c) => c.polarity === 'mitigates');
  const neutral = claims.filter((c) => c.polarity === 'neutral');
  const failed = out ? Object.entries(out.coverage).filter(([, v]) => v !== 'ok').map(([k]) => k) : [];
  const checked = out ? Object.entries(out.coverage).filter(([, v]) => v === 'ok').map(([k]) => k) : [];
  const rec = out?.recommendation;
  const alertEv = out?.evidence.find((e) => e.tool.startsWith('alerts.get'));

  const tabViews = useMemo(() => {
    const v = views.data ?? [];
    const pick = (i: number) => v[i];
    return { flows: pick(0), timeline: pick(1), network: pick(2), records: pick(3) };
  }, [views.data]);

  const tabContent = (raw: unknown) =>
    raw ? (
      <WidgetFrame raw={raw} pinned={false} onPin={() => {}} hidePin />
    ) : (
      <Notice>{views.isPending ? 'Loading views…' : 'The API does not provide views for this alert yet.'}</Notice>
    );

  return (
    <div className="triage">
      <div className="page-head">
        <Link to="/alerts" className="small">Alerts</Link>
        <h1 className="mono">{alertId}</h1>
        <span>{alert ? `${alert.scenario}. ${RULE_TEXT[alert.scenario] ?? ''}` : ''}</span>
        <span className="small">
          Subject <span className="mono">{alert?.customer_id ?? '...'}</span>, account <span className="mono">{alert?.account_id ?? '...'}</span>
        </span>
        <span className="small muted">Source status: {alert?.status === 'open' ? 'Open' : (alert?.status ?? '...')}</span>
      </div>
      {alerts.isError ? <Notice role="alert">The alert could not be loaded: {alerts.error instanceof Error ? alerts.error.message : ''}</Notice> : null}
      {!started ? (
        <Notice>
          The assistant has not run on this alert. Running it calls the model and is logged.{' '}
          <button type="button" className="btn" onClick={() => setStarted(true)}>
            Run the assistant
          </button>
        </Notice>
      ) : null}
      {triage.isError ? <Notice role="alert">The assistant run failed: {triage.error instanceof Error ? triage.error.message : 'unknown error'}</Notice> : null}

      <div className="triage-cols">
        <section aria-labelledby="col-facts" className="col col-facts">
          <h2 id="col-facts" className="col-h">1 Alert facts</h2>
          <div data-ink="source">
            <dl className="facts">
              <dt>Rule</dt>
              <dd>{alert?.scenario} {alertEv ? <EvidenceChip meta={ev.meta(alertEv.evidence_id)} onOpen={ev.open} /> : null}</dd>
              <dt>Score</dt>
              <dd className="mono">{alert?.score.toFixed(2)}</dd>
              <dt>Window</dt>
              <dd>{alert?.window_start} to {alert?.window_end}</dd>
              <dt>Raised</dt>
              <dd>{alert?.created_date}</dd>
              <dt>What the rule looks for</dt>
              <dd>{alert ? (RULE_TEXT[alert.scenario] ?? 'No description for this rule.') : ''}</dd>
            </dl>
          </div>
          <MachineInk as="section" aria-label="Explain this alert">
            <h3 style={{ fontSize: '0.85rem', margin: '0 0 4px' }}>Explain this alert</h3>
            {out ? (
              <>
                <ClaimList claims={neutral} empty="Nothing to add beyond the facts." />
                {out.indicator_hits.length > 0 ? (
                  <p className="small" style={{ marginTop: 8 }}>
                    Indicators met: {out.indicator_hits.map((h) => h.indicator_id).join(', ')}.
                  </p>
                ) : null}
              </>
            ) : (
              <p className="small muted">Appears once the assistant has run. The rule description above comes from the TM platform.</p>
            )}
          </MachineInk>
        </section>

        <section aria-labelledby="col-ev" className="col col-ev">
          <h2 id="col-ev" className="col-h">2 Evidence</h2>
          <TabSet
            label="Evidence views"
            selected={tab}
            onSelect={setTab}
            tabs={[
              { id: 'flows', label: 'Flows', content: tabContent(tabViews.flows) },
              { id: 'timeline', label: 'Timeline', content: tabContent(tabViews.timeline) },
              { id: 'network', label: 'Network', content: tabContent(tabViews.network) },
              { id: 'records', label: 'Records', content: tabContent(tabViews.records) },
            ]}
          />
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
          {out ? (
            <p className="small" data-testid="not-checked">
              <strong>Not checked:</strong>{' '}
              {failed.length + out.not_evaluated.length === 0
                ? 'nothing was skipped.'
                : [...failed.map((f) => `${f} source failed`), ...out.not_evaluated.map((n) => `${n} not evaluated`)].join('; ') + '.'}
            </p>
          ) : null}
        </section>

        <section aria-labelledby="col-as" className="col col-as">
          <h2 id="col-as" className="col-h">3 Assessment</h2>
          <fieldset className="assess">
            <legend>Your provisional view</legend>
            <RadioGroup
              aria-label="Your provisional view"
              value={local.view ?? ''}
              onChange={(v) => store.patch(alertId, { view: v })}
              isDisabled={local.revealed}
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
              value={local.reason}
              disabled={local.revealed}
              onChange={(e) => store.patch(alertId, { reason: e.target.value })}
            />
            {!local.revealed ? (
              <button type="button" className="btn btn-primary" style={{ marginTop: 8 }} aria-disabled={!canReveal} onClick={reveal}>
                Reveal assistant view <kbd>r</kbd>
              </button>
            ) : null}
          </fieldset>
          <p className="visually-hidden" role="status" aria-live="polite">{say}</p>
          {say ? <p className="small" aria-hidden="true">{say}</p> : null}

          {!local.revealed ? (
            <section className="hidden-rec" aria-label="Assistant view, hidden">
              <p className="small muted">
                The assistant view is not shown until you record your own. Both are kept side by side afterwards.
              </p>
              <div aria-hidden="true" className="bars">
                <span /><span /><span />
              </div>
            </section>
          ) : rec && out ? (
            <MachineInk as="section" aria-label="Assistant recommendation">
              <p className="small" style={{ margin: '0 0 6px' }}>
                Based on: {checked.length ? checked.join(', ') : 'nothing'}.
                {failed.length ? ` Not checked: ${failed.join(', ')}.` : ''}
              </p>
              <p className="small" style={{ margin: '0 0 6px' }}>
                Evidence reviewed: {out.evidence.length} items. Indicators: {out.indicator_hits.length} met, {out.not_evaluated.length} not evaluated.
              </p>
              <h3 style={{ fontSize: '0.85rem' }}>Gaps</h3>
              {rec.gaps.length ? (
                <ul style={{ paddingLeft: 18, margin: '0 0 6px' }}>{rec.gaps.map((g) => <li key={g}>{g}</li>)}</ul>
              ) : (
                <p className="small muted">None recorded.</p>
              )}
              {rec.needs_human ? <p className="small"><strong>Human check needed</strong> before anyone acts on this.</p> : null}
              {rec.confidence ? (
                <div style={{ margin: '6px 0' }}>
                  <ConfidenceBand band={rec.confidence.band} reasons={rec.confidence.reasons} />
                </div>
              ) : (
                <p className="small muted">Confidence band: not reported by this API version.</p>
              )}
              <p style={{ margin: '8px 0 4px' }}>
                Suggested disposition: <DispositionTag value={rec.disposition} />
              </p>
              <p className="small muted" style={{ margin: 0 }}>
                Run {out.run_id}. Model {rec.pins.model_id ?? 'unknown'}, indicator pack {rec.pins.indicator_pack_version ?? 'unknown'}.
              </p>
            </MachineInk>
          ) : null}

          {local.revealed && rec ? (
            <section className="feedback" aria-label="Your decision on the recommendation">
              <p>
                Your view: <DispositionTag value={local.view ?? 'NOT_SURE'} /> Assistant: <DispositionTag value={rec.disposition} />
              </p>
              {local.view !== rec.disposition ? (
                <>
                  <label className="lbl" htmlFor="why">Why do you differ?</label>
                  <select id="why" className="field" value={local.disagreeWhy} onChange={(e) => store.patch(alertId, { disagreeWhy: e.target.value })}>
                    <option value="">Choose</option>
                    {WHY.map((w) => <option key={w}>{w}</option>)}
                  </select>
                </>
              ) : (
                <fieldset style={{ border: 0, padding: 0, margin: 0 }}>
                  <legend className="small">Which evidence did you review? Agreeing needs at least one.</legend>
                  {out?.evidence.map((e) => (
                    <label key={e.evidence_id} className="small" style={{ display: 'flex', gap: 6, minHeight: 24 }}>
                      <input
                        type="checkbox"
                        checked={local.reviewed.includes(e.evidence_id)}
                        onChange={() =>
                          store.patch(alertId, {
                            reviewed: local.reviewed.includes(e.evidence_id) ? local.reviewed.filter((x) => x !== e.evidence_id) : [...local.reviewed, e.evidence_id],
                          })
                        }
                      />
                      <span className="mono">{e.evidence_id}</span> {e.tool}
                    </label>
                  ))}
                  <label className="small" style={{ display: 'flex', gap: 6, minHeight: 24 }}>
                    <input type="checkbox" checked={local.independent} onChange={(e) => store.patch(alertId, { independent: e.target.checked })} />
                    I reviewed independently
                  </label>
                </fieldset>
              )}
              <button
                type="button"
                className="btn"
                style={{ marginTop: 8 }}
                aria-disabled={local.view !== rec.disposition ? !local.disagreeWhy : !(local.reviewed.length || local.independent)}
                onClick={() => {
                  const ok = local.view !== rec.disposition ? Boolean(local.disagreeWhy) : local.reviewed.length > 0 || local.independent;
                  if (ok) store.patch(alertId, { saved: true });
                  else setSay('Choose a reason, or tick what you reviewed.');
                }}
              >
                Keep my feedback
              </button>
              {local.saved ? <p className="small" role="status">Kept in this browser session only. The API has no feedback endpoint yet.</p> : null}
            </section>
          ) : null}

          <section aria-label="Notes" style={{ marginTop: 14 }}>
            <h3 className="small">Notes</h3>
            {local.notes.map((n, i) => (
              <HumanInk key={i} by="You" at={n.at}>{n.text}</HumanInk>
            ))}
            <label className="lbl" htmlFor="note-box">Add a note <kbd>n</kbd></label>
            <textarea id="note-box" className="field" rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
            <button
              type="button"
              className="btn"
              disabled={!note.trim()}
              onClick={() => {
                store.patch(alertId, { notes: [...local.notes, { text: note.trim(), at: config.mode === 'mock' ? config.mockAsOf.slice(11) : new Date().toISOString().slice(11, 16) }] });
                setNote('');
              }}
            >
              Add note
            </button>
          </section>
        </section>
      </div>
      <div className="triage-keys small muted no-print">
        <kbd>e</kbd> evidence <kbd>g</kbd> network <kbd>t</kbd> timeline <kbd>n</kbd> note <kbd>c</kbd> copy rationale <kbd>r</kbd> reveal <kbd>[</kbd> <kbd>]</kbd> previous, next alert
      </div>
      <Overlay title="Evidence for this alert" isOpen={evOpen} onClose={() => setEvOpen(false)} side="right">
        {out ? (
          <ul style={{ listStyle: 'none', padding: 0 }}>
            {out.evidence.map((e) => (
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
