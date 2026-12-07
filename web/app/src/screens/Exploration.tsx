import { useEffect, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import type { ExploreConcept, ExploreFinding, HuntResult } from '@ella/api-client';
import { Notice } from '@ella/ui';
import { PlainTable } from '@ella/view-registry';
import { useApi, useRowSource } from '../api';
import { WidgetFrame } from '../components/WidgetFrame';
import { useExploration, type Digest } from '../state/exploration';
import { useSession } from '../state/session';

const message = (e: unknown) => (e instanceof Error ? e.message : 'the request failed');
const cell = (v: unknown) => (v === null || v === undefined ? '' : typeof v === 'number' ? v.toLocaleString('en-GB', { maximumFractionDigits: 2 }) : String(v));
const FLAGS: Record<string, string> = {
  unverified_figures: 'Code could not match every figure in this statement to the cited results. Check them before relying on it.',
};
const EXPLORATORY = 'Exploratory: ad hoc queries nobody has approved. Not for a recommendation, an indicator, an export or an evidence pack.';

function Tag({ kind }: { kind: 'exploratory' | 'governed' | 'draft' }) {
  const text = { exploratory: 'Exploratory', governed: 'Governed', draft: 'Not approved' }[kind];
  return <span className={`tag xp-tag xp-${kind}`}>{text}</span>;
}

function StartForm() {
  const api = useApi();
  const { start, open, streaming, runId } = useExploration();
  const sources = useQuery({ queryKey: ['explore-sources', api.mode], queryFn: () => api.exploreSources(), retry: false });
  const cases = useQuery({ queryKey: ['explore-cases', api.mode], queryFn: () => api.exploreUseCases(), retry: false });
  const runs = useQuery({ queryKey: ['explore-runs', api.mode, streaming], queryFn: () => api.exploreRuns(), retry: false });
  const [useCase, setUseCase] = useState('explore');
  const [question, setQuestion] = useState('');
  const source = sources.data?.[0];
  const chosen = cases.data?.find((c) => c.id === useCase);
  const blocked = source?.state === 'blocked';
  if (sources.isError) return <Notice role="alert">{message(sources.error)}</Notice>;
  return (
    <section className="panel" aria-label="Start a run">
      <div className="panel-b">
        <form
          className="xp-start"
          onSubmit={(e) => {
            e.preventDefault();
            if (!source || streaming) return;
            useExploration.getState().setHunt(null);
            void start(api, { source: source.name, use_case: useCase, question: question.trim() || undefined });
          }}
        >
          <div>
            <span className="lbl">Source</span>
            <p className="xp-source">
              <strong className="mono">{source?.name ?? '...'}</strong>{' '}
              <span className="small muted">{source ? `${source.objects ?? 0} tables, not modelled. ${source.detail}` : 'reading'}</span>
            </p>
          </div>
          <div>
            <label className="lbl" htmlFor="xp-case">What to do</label>
            <select id="xp-case" className="field" value={useCase} onChange={(e) => setUseCase(e.target.value)}>
              {(cases.data ?? []).map((c) => (
                <option key={c.id} value={c.id}>{c.title}</option>
              ))}
            </select>
          </div>
          <div className="xp-question">
            <label className="lbl" htmlFor="xp-q">Question</label>
            <input id="xp-q" className="field" value={question} onChange={(e) => setQuestion(e.target.value)} placeholder={chosen?.question ?? ''} maxLength={1000} />
          </div>
          <button type="submit" className="btn btn-primary" disabled={!source || streaming || blocked}>
            {streaming ? 'Running' : 'Start'}
          </button>
        </form>
        {runs.data && runs.data.length > 0 ? (
          <div className="xp-earlier">
            <label className="small" htmlFor="xp-runs">Earlier runs</label>{' '}
            <select id="xp-runs" className="field" value={runId ?? ''} onChange={(e) => e.target.value && void open(api, e.target.value)}>
              <option value="">Choose a run to replay</option>
              {runs.data.map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {r.run_id}: {r.use_case}, {r.status}
                </option>
              ))}
            </select>
          </div>
        ) : null}
      </div>
    </section>
  );
}

function RunBar({ d }: { d: Digest }) {
  const { runId, modelId, streaming } = useExploration();
  const meters: [string, string][] = [['turns', 'Turns'], ['queries', 'Queries'], ['tool_calls', 'Tool calls'], ['tokens', 'Tokens']];
  const state = streaming ? 'running' : d.status;
  return (
    <div className="xp-runbar">
      <p role="status" aria-live="polite" className="xp-state">
        Run {state}. {d.log.filter((l) => l.kind === 'query').length} queries, {d.findings.length} findings.
        {d.detail ? ` ${d.detail}` : ''}
      </p>
      <span className="small muted mono">{runId}</span>
      {modelId ? (
        <span className="small">
          {modelId.startsWith('scripted/') ? 'Scripted stand-in, not a model' : `Model: ${modelId}`}
        </span>
      ) : null}
      {d.budget
        ? meters.map(([k, label]) => (
            <label key={k} className="small xp-meter">
              {label} {Math.round(d.budget?.used[k] ?? 0)} of {d.budget?.limits[k]}
              <progress value={d.budget?.used[k] ?? 0} max={d.budget?.limits[k] ?? 1} />
            </label>
          ))
        : null}
    </div>
  );
}

function SchemaMap({ d }: { d: Digest }) {
  return (
    <section className="panel" aria-labelledby="xp-schema">
      <header className="panel-h"><h2 id="xp-schema">Schema map</h2></header>
      <div className="panel-b">
        {d.tables.length === 0 ? <p className="muted small">Nothing listed yet.</p> : null}
        <ul className="xp-tables">
          {d.tables.map((t) => (
            <li key={t.name}>
              {t.columns ? (
                <details>
                  <summary>
                    <span className="mono">{t.name}</span> <span className="small muted">{t.rows ?? '?'} rows, {t.columns.length} columns read</span>
                  </summary>
                  <ul className="xp-cols">
                    {t.columns.map((c) => (
                      <li key={c.name}>
                        <span className="mono">{c.name}</span> <span className="small muted">{c.class === 'token' ? 'shown as tokens' : c.class}</span>
                      </li>
                    ))}
                  </ul>
                </details>
              ) : (
                <span>
                  <span className="mono">{t.name}</span> <span className="small muted">{t.rows ?? '?'} rows, not looked at</span>
                </span>
              )}
            </li>
          ))}
        </ul>
        {d.plan ? (
          <>
            <h3 className="xp-sub">Plan</h3>
            <p className="small xp-pre">{d.plan}</p>
          </>
        ) : null}
      </div>
    </section>
  );
}

function QueryLog({ d }: { d: Digest }) {
  return (
    <section className="panel" aria-labelledby="xp-log">
      <header className="panel-h"><h2 id="xp-log">Queries and refusals</h2></header>
      <div className="panel-b">
        {d.log.length === 0 ? <p className="muted small">No query yet.</p> : null}
        <ol className="xp-log">
          {d.log.map((l) =>
            l.kind === 'query' ? (
              <li key={l.seq}>
                <p className="small">
                  <strong>{l.id}</strong>: {l.rows} rows <Tag kind="exploratory" />
                </p>
                <pre className="mono small">{l.text}</pre>
              </li>
            ) : (
              <li key={l.seq} className="xp-refusal">
                <p className="small">
                  <strong>Refused</strong> ({l.tool}, {l.code}): {l.reason}
                </p>
              </li>
            ),
          )}
        </ol>
      </div>
    </section>
  );
}

function ModelSaw({ d }: { d: Digest }) {
  const [at, setAt] = useState<number | null>(null);
  const src = useRowSource();
  const item = d.seen.find((s) => s.seq === at) ?? [...d.seen].reverse().find((s) => s.handle) ?? d.seen.at(-1);
  const rows = src.useRows(item?.handle ? [item.handle] : []);
  const held = item?.handle && rows.status === 'ok' ? rows.rows[item.handle] : undefined;
  return (
    <section className="panel" aria-labelledby="xp-saw">
      <header className="panel-h"><h2 id="xp-saw">What the model saw</h2></header>
      <div className="panel-b">
        {!item ? <p className="muted small">Nothing has been sent back to the model yet.</p> : null}
        {item ? (
          <>
            <label className="small" htmlFor="xp-step">Step</label>{' '}
            <select id="xp-step" className="field" value={item.seq} onChange={(e) => setAt(Number(e.target.value))}>
              {d.seen.map((s, i) => (
                <option key={s.seq} value={s.seq}>
                  {i + 1}. {s.tool}: {s.status === 'ok' ? s.summary : s.status}
                </option>
              ))}
            </select>
            <div className="xp-sides">
              <div>
                <h3 className="xp-sub">Sent to the model</h3>
                {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- a scrolling region must be keyboard reachable */}
                <pre className="mono small xp-scroll" tabIndex={0} aria-label="Text sent to the model">{item.text}</pre>
              </div>
              <div>
                <h3 className="xp-sub">Held for you</h3>
                {held ? (
                  <div>
                    <p className="small muted">{held.rowCount} rows, identifiers as tokens.</p>
                    <PlainTable
                      label={`First rows of ${item.handle}`}
                      columns={held.columns.map((c) => c.field)}
                      rows={held.rows.slice(0, 15).map((r) => held.columns.map((c) => cell(r[c.field])))}
                    />
                  </div>
                ) : (
                  <p className="muted small">{item.handle && rows.status === 'loading' ? 'Loading rows' : 'This step returned no rows.'}</p>
                )}
              </div>
            </div>
          </>
        ) : null}
      </div>
    </section>
  );
}

function Finding({ f, runId, done, onPromoted }: { f: ExploreFinding; runId: string; done: boolean; onPromoted: () => void }) {
  const api = useApi();
  const [error, setError] = useState('');
  const [made, setMade] = useState<ExploreConcept | null>(null);
  const [busy, setBusy] = useState(false);
  const promote = async () => {
    setBusy(true);
    setError('');
    try {
      setMade(await api.explorePromote(runId, f.id, 'shared'));
      onPromoted();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <li className="xp-finding">
      <h3>{f.title}</h3>
      <p className="small">
        <Tag kind="exploratory" /> Confidence: {f.confidence}. Cites {f.queries.join(', ') || f.handles.join(', ')}.
      </p>
      <p>{f.statement}</p>
      {f.caveats.length > 0 ? <p className="small muted">Caveats: {f.caveats.join(' ')}</p> : null}
      {f.flags.length > 0 ? <Notice>{f.flags.map((x) => FLAGS[x] ?? x).join(' ')}</Notice> : null}
      {made ? (
        <p className="small" role="status">Draft concept {made.id} v{made.version} created. It needs a second person.</p>
      ) : (
        <button type="button" className="btn" disabled={!done || busy} onClick={() => void promote()} aria-label={`Promote to a concept: ${f.title}`}>
          Promote to a concept
        </button>
      )}
      {error ? <Notice role="alert">{error}</Notice> : null}
    </li>
  );
}

function Concept({ c, onChanged }: { c: ExploreConcept; onChanged: () => void }) {
  const api = useApi();
  const setHunt = useExploration((s) => s.setHunt);
  const [error, setError] = useState('');
  const [subject, setSubject] = useState(c.subject_field);
  const [least, setLeast] = useState(c.min_count);
  const [busy, setBusy] = useState(false);
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError('');
    try {
      await fn();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
      onChanged();
    }
  };
  const approved = c.status === 'approved' && c.scope === 'shared';
  const origin = { model: 'proposed by the assistant', query: 'taken from a query filter', person: 'written by a person' }[c.origin ?? ''] ?? 'unknown origin';
  const id = `${c.id}-${c.version}`;
  return (
    <li className="xp-finding" aria-label={`Concept ${c.label}`}>
      <h3>{c.label} <span className="small muted">v{c.version}</span></h3>
      <p className="small">
        <Tag kind={approved ? 'governed' : 'draft'} /> {c.status.replace('_', ' ')}. By {c.author}, {origin}.
        {c.approved_by ? ` Approved by ${c.approved_by}.` : ''}
      </p>
      <p className="mono small">{c.entity}: {c.text}</p>
      <p className="small muted">Matches {c.preview_rows} rows today.</p>
      <div className="xp-actions">
        {c.status === 'draft' && c.scope === 'shared' ? (
          <button type="button" className="btn" disabled={busy} onClick={() => void run(() => api.exploreDecide('submit', c.id, c.version))}>
            Send for approval
          </button>
        ) : null}
        {c.status === 'in_review' ? (
          <>
            <button type="button" className="btn" disabled={busy} onClick={() => void run(() => api.exploreDecide('approve', c.id, c.version))}>
              Approve
            </button>
            <button type="button" className="btn btn-quiet" disabled={busy} onClick={() => void run(() => api.exploreDecide('request-changes', c.id, c.version))}>
              Send back
            </button>
          </>
        ) : null}
        <label className="small" htmlFor={`${id}-s`}>Rank by</label>
        <select id={`${id}-s`} className="field mono" value={subject} onChange={(e) => setSubject(e.target.value)}>
          {c.subject_candidates.map((s) => (
            <option key={s} value={s}>{s}</option>
          ))}
        </select>
        <label className="small" htmlFor={`${id}-n`}>At least</label>
        <input id={`${id}-n`} className="field xp-count" type="number" min={1} max={10000} value={least} onChange={(e) => setLeast(Number(e.target.value) || 1)} />
        <button
          type="button"
          className="btn btn-primary"
          disabled={busy}
          onClick={() => void run(async () => setHunt(await api.exploreHunt({ concept_id: c.id, version: c.version, scope: c.scope, subject_field: subject, min_count: least })))}
        >
          Run hunt
        </button>
      </div>
      {error ? <Notice role="alert">{error}</Notice> : null}
    </li>
  );
}

function Leads({ h }: { h: HuntResult }) {
  const cols = [...new Set(h.leads.flatMap((r) => Object.keys(r)))];
  return (
    <section className="panel" aria-labelledby="xp-leads">
      <header className="panel-h"><h2 id="xp-leads">Leads</h2></header>
      <div className="panel-b">
        <p>
          <Tag kind="governed" /> {h.lead_count} of {h.population.subjects}{h.population.subjects_capped ? ' or more' : ''} subjects have at least{' '}
          {h.min_count} rows matching <strong>{h.concept.label}</strong>, from {h.population.rows} rows in <span className="mono">{h.population.table}</span>.
          {h.leads_capped ? ' The list was cut at its limit.' : ''}
        </p>
        <p className="small muted">Ranked {h.ranking}. Evidence {h.evidence_id}. {h.note}</p>
        <PlainTable label="Ranked leads" columns={cols} rows={h.leads.map((r) => cols.map((c) => cell(r[c])))} />
        <details className="small">
          <summary>Query that ran</summary>
          <pre className="mono">{h.query}</pre>
        </details>
      </div>
    </section>
  );
}

function Governed() {
  const api = useApi();
  const qc = useQueryClient();
  const hunt = useExploration((s) => s.hunt);
  const concepts = useQuery({ queryKey: ['explore-concepts', api.mode], queryFn: () => api.exploreConcepts(), retry: false });
  const changed = () => void qc.invalidateQueries({ queryKey: ['explore-concepts'] });
  return (
    <>
      <section className="panel" aria-labelledby="xp-concepts">
        <header className="panel-h"><h2 id="xp-concepts">Concepts from this source</h2></header>
        <div className="panel-b">
          {concepts.data?.length ? (
            <ul className="xp-list">
              {concepts.data.map((c) => (
                <Concept key={`${c.scope}-${c.id}-${c.version}-${c.author}`} c={c} onChanged={changed} />
              ))}
            </ul>
          ) : (
            <p className="muted small">None yet. Promote a finding to make a draft.</p>
          )}
        </div>
      </section>
      {hunt ? <Leads h={hunt} /> : null}
    </>
  );
}

export function Exploration() {
  const qc = useQueryClient();
  const { digest: d, runId, streaming, error } = useExploration();
  // A different mock user or token sees different runs and concepts.
  const who = useSession((s) => `${s.mockRole} ${s.token ?? ''}`);
  useEffect(() => void qc.invalidateQueries(), [who, qc]);
  return (
    <div className="page">
      <div className="page-head">
        <h1>Explore a new source</h1>
        <span className="small muted">{EXPLORATORY}</span>
      </div>
      <StartForm />
      {error ? <Notice role="alert">{error}</Notice> : null}
      {d ? (
        <>
          <RunBar d={d} />
          <div className="xp-grid">
            <div className="xp-col">
              <SchemaMap d={d} />
              <QueryLog d={d} />
            </div>
            <div className="xp-col">
              <section className="panel" aria-labelledby="xp-findings">
                <header className="panel-h"><h2 id="xp-findings">Findings</h2></header>
                <div className="panel-b">
                  {d.findings.length === 0 ? <p className="muted small">{streaming ? 'Nothing recorded yet.' : 'The run recorded no finding.'}</p> : null}
                  <ul className="xp-list">
                    {d.findings.map((f) => (
                      <Finding
                        key={`${runId}-${f.id}`}
                        f={f}
                        runId={runId ?? ''}
                        done={!streaming}
                        onPromoted={() => void qc.invalidateQueries({ queryKey: ['explore-concepts'] })}
                      />
                    ))}
                  </ul>
                  {d.answer ? (
                    <>
                      <h3 className="xp-sub">The assistant's summary</h3>
                      <p>{d.answer}</p>
                    </>
                  ) : null}
                </div>
              </section>
              {d.views.map((v) => (
                <WidgetFrame key={`${runId}-${v.id}`} raw={v} pinned={false} onPin={() => undefined} hidePin provenance={{ queries: d.log.flatMap((l) => (l.kind === 'query' ? [{ handle: l.handle, text: l.text }] : [])) }} />
              ))}
              <ModelSaw d={d} />
            </div>
          </div>
        </>
      ) : null}
      <Governed />
    </div>
  );
}
