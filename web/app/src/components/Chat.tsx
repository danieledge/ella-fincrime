import { useEffect, useRef, useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import type { ConceptDraft } from '@ella/api-client';
import { MachineInk, Notice } from '@ella/ui';
import { useEvidence } from '@ella/view-registry';
import { useApi } from '../api';
import { CitedText } from '../lib/evidenceText';
import { useKeys } from '../lib/keys';
import { useAsk, type Turn } from '../state/ask';
import { FreeTextNotice } from './FreeTextNotice';
import { ConceptEditor, ShareDraft, isSimple } from './ConceptEditor';
import { WidgetFrame } from './WidgetFrame';

const STARTERS = [
  'Show the flows through ACCT_A',
  'Who shares an address or device with PERSON_001?',
  'Compare ACCT_A with its peer group',
  'Which customers are high-risk?',
];

function followUps(t: Turn): string[] {
  if (t.state.followups.length) return t.state.followups.slice(0, 4);
  const kinds = new Set(t.state.specs.map((s) => (s as { kind?: string })?.kind));
  const out: string[] = [];
  if (kinds.has('graph')) out.push('List the nodes as a table');
  if (kinds.has('timeseries')) out.push('Break the daily totals down by channel');
  if (kinds.has('table')) out.push('Show only the largest ten rows');
  return out;
}

function StepSummary({ t }: { t: Turn }) {
  const steps = t.state.steps;
  if (steps.length === 0) return null;
  const running = steps.find((s) => s.status === 'running');
  return (
    <details className="small muted" style={{ marginTop: 6 }}>
      <summary>
        {running ? `Working: ${running.step.replace(/_/g, ' ')}` : `${steps.length} steps`}
      </summary>
      <ol style={{ margin: '4px 0 0', paddingLeft: 18 }}>
        {steps.map((s, i) => (
          <li key={i}>
            {s.step.replace(/_/g, ' ')}: {s.status === 'ok' ? 'done' : s.status === 'failed' ? 'failed' : 'running'}
          </li>
        ))}
      </ol>
    </details>
  );
}

/** Keep, edit, share or discard a drafted definition, in the chat. */
function ConfirmConcept({ turn }: { turn: Turn }) {
  const api = useApi();
  const { respond } = useAsk();
  const [editing, setEditing] = useState(false);
  const [savedAs, setSavedAs] = useState<string | null>(null);
  const [kept, setKept] = useState(false);
  const it = turn.state.interrupt;
  const ref = String((it?.preview as { concept?: string } | null)?.concept ?? '');
  const m = /^(?:personal|shared):([^@]+)@(\d+)$/.exec(ref);
  const cid = m?.[1] ?? '';
  const ver = m ? Number(m[2]) : 0;
  const current = useMutation({ mutationFn: () => api.concept(cid) });
  const save = useMutation({
    mutationFn: (d: ConceptDraft) => api.saveConceptDraft(d),
    onSuccess: (r) => {
      setEditing(false);
      setSavedAs(`${r.id}@${r.version}`);
    },
  });
  if (!it) return null;
  const draft = current.data;
  return (
    <div className="notice" role="group" aria-label="Keep this definition?">
      <strong>{it.prompt}</strong>
      {it.preview?.sample ? (
        <p className="small mono" style={{ margin: '6px 0 0' }}>
          Sample: {JSON.stringify(it.preview.sample)}
        </p>
      ) : null}
      {savedAs ? <p className="small" role="status">Your edit is saved as {savedAs}. Keep it to carry on with the question.</p> : null}
      {editing && draft ? (
        isSimple(draft.expr) ? (
          <ConceptEditor term={draft.label} initial={draft} submitLabel="Save my edit" busy={save.isPending} onSubmit={(d) => save.mutate(d)} onCancel={() => setEditing(false)} />
        ) : (
          <Notice>This definition has a shape the form cannot show. It is kept as it is. Discard it and define it again, or keep it.</Notice>
        )
      ) : null}
      {save.isError ? <Notice role="alert">{save.error instanceof Error ? save.error.message : 'The edit could not be saved.'}</Notice> : null}
      {current.isError ? <Notice role="alert">The draft could not be read for editing: {current.error instanceof Error ? current.error.message : 'unknown error'}</Notice> : null}
      {!editing ? (
        <div style={{ display: 'flex', gap: 6, marginTop: 6, flexWrap: 'wrap' }}>
          {it.options.map((o) => (
            <button
              key={String(o.id)}
              type="button"
              className="btn"
              onClick={() => {
                if (String(o.id) === 'yes') setKept(true);
                void respond(api, turn.id, String(o.id));
              }}
            >
              {String(o.label)}
            </button>
          ))}
          {cid ? (
            <button type="button" className="btn" disabled={current.isPending} onClick={() => current.mutate(undefined, { onSuccess: () => setEditing(true) })}>
              Edit the definition
            </button>
          ) : null}
        </div>
      ) : null}
      {cid && !kept ? <details className="small" style={{ marginTop: 6 }}><summary>Share it with others</summary><ShareDraft id={cid} version={ver} /></details> : null}
    </div>
  );
}

function TurnView({ turn, inline }: { turn: Turn; inline: boolean }) {
  const api = useApi();
  const ev = useEvidence();
  const { selected, select, pinned, togglePin, respond, ask } = useAsk();
  const s = turn.state;
  const busy = s.status === 'running';
  const fu = s.status === 'done' ? followUps(turn) : [];
  return (
    <article className="turn" aria-label={`Question: ${turn.question}`} data-selected={selected === turn.id}>
      <p className="you">
        <span className="who">You</span> {turn.question}
      </p>
      <MachineInk as="section" aria-label="Assistant answer">
        {s.text ? (
          <p className="serif" style={{ margin: 0, fontSize: '1.02rem', lineHeight: 1.55 }}>
            <CitedText text={s.text} meta={ev.meta} onOpen={ev.open} handleEvidence={Object.fromEntries(s.evidence.map((e) => [e.handle, e.evidence_id]))} />
          </p>
        ) : busy ? (
          <p className="muted" role="status" style={{ margin: 0 }}>Working…</p>
        ) : null}
        <StepSummary t={turn} />
        <FreeTextNotice report={s.freeText} />
        {s.ambiguity ? (
          <div className="notice" role="group" aria-label={`Which meaning of ${s.ambiguity.term}?`}>
            <strong>"{s.ambiguity.term}" has more than one meaning here. Which one?</strong>
            <ul style={{ listStyle: 'none', padding: 0, margin: '6px 0 0' }}>
              {s.ambiguity.candidates.map((c) => (
                <li key={c.id} style={{ marginBottom: 6 }}>
                  <button type="button" className="btn" onClick={() => void respond(api, turn.id, c.id)}>
                    Use "{c.label}"{c.count != null ? ` (${c.count})` : ''}
                  </button>{' '}
                  <span className="small">{c.definition_text}</span>
                </li>
              ))}
            </ul>
            {s.ambiguity.allowAssumption ? (
              <button type="button" className="btn btn-quiet" onClick={() => void respond(api, turn.id, 'assume')}>
                Pick the most common meaning and say so
              </button>
            ) : null}{' '}
            <button type="button" className="btn btn-quiet" onClick={() => void respond(api, turn.id, 'cancel')}>
              Cancel this question
            </button>
            {s.interrupt?.kind === 'define_concept' ? (
              <div style={{ marginTop: 8 }}>
                <p className="small" style={{ margin: '0 0 6px' }}>
                  <strong>There is no definition for "{s.ambiguity.term}" yet.</strong> Write one here, or cancel the question. A definition you write is a
                  personal draft: it is used for this question at once, and the answer says it rests on a draft.
                </p>
                <ConceptEditor term={s.ambiguity.term} submitLabel="Use this definition for this question" onSubmit={(d: ConceptDraft) => void respond(api, turn.id, 'define', d as unknown as Record<string, unknown>)} />
              </div>
            ) : null}
          </div>
        ) : null}
        {s.interrupt?.kind === 'confirm_concept' ? <ConfirmConcept turn={turn} /> : null}
        {s.status === 'refused' ? <Notice>The assistant declined this question.</Notice> : null}
        {s.error ? <Notice role="alert">{s.error}</Notice> : null}
      </MachineInk>
      {inline && s.specs.length > 0 ? (
        <div className="inline-widgets" onFocus={() => select(turn.id)}>
          {s.specs.map((raw, i) => (
            <WidgetFrame
              key={i}
              raw={raw}
              pinned={pinned.includes(`${turn.id}:${i}`)}
              onPin={() => togglePin(`${turn.id}:${i}`)}
              provenance={{ queries: s.queries }}
              headingLevel={2}
            />
          ))}
        </div>
      ) : null}
      {!inline && s.specs.length > 0 ? (
        <p className="small muted">
          {s.specs.length} widgets on the stage.{' '}
          <button type="button" className="btn btn-quiet" onClick={() => select(turn.id)} disabled={selected === turn.id}>
            {selected === turn.id ? 'Shown' : 'Show on stage'}
          </button>
        </p>
      ) : null}
      {fu.length > 0 ? (
        <div className="followups" role="group" aria-label="Follow-up questions">
          {fu.map((f) => (
            <button key={f} type="button" className="btn" onClick={() => void ask(api, f)}>
              {f}
            </button>
          ))}
        </div>
      ) : null}
    </article>
  );
}

export function Chat({ inline }: { inline: boolean }) {
  const api = useApi();
  const { turns, ask, stop } = useAsk();
  const [text, setText] = useState('');
  const box = useRef<HTMLTextAreaElement>(null);
  const log = useRef<HTMLDivElement>(null);
  const running = turns.some((t) => t.state.status === 'running');

  useKeys({ '/': () => box.current?.focus() });
  useEffect(() => {
    log.current?.scrollTo?.({ top: log.current.scrollHeight });
  }, [turns]);

  const send = () => {
    const q = text.trim();
    if (!q || running) return;
    setText('');
    void ask(api, q);
  };

  return (
    <section className="chat" aria-label="Chat">
      {/* A scrollable region needs a tab stop so keyboard users can scroll it. */}
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
      <div className="chat-log" ref={log} role="log" aria-live="polite" aria-relevant="additions" tabIndex={0} aria-label="Conversation">
        {turns.length === 0 ? (
          <div className="empty">
            <h2>Ask about a customer, an account or an alert</h2>
            <p className="muted">
              Answers come from read-only queries. Every figure on screen is computed by the query engine, not typed by
              the model. Try one of these:
            </p>
            <div className="followups">
              {STARTERS.map((s) => (
                <button key={s} type="button" className="btn" onClick={() => void ask(api, s)}>
                  {s}
                </button>
              ))}
            </div>
          </div>
        ) : (
          turns.map((t) => <TurnView key={t.id} turn={t} inline={inline} />)
        )}
      </div>
      <form
        className="composer"
        onSubmit={(e) => {
          e.preventDefault();
          send();
        }}
      >
        <label htmlFor="ask-box" className="visually-hidden">
          Your question
        </label>
        <textarea
          id="ask-box"
          ref={box}
          className="field"
          rows={2}
          value={text}
          placeholder="Ask a question. Press / to jump here, Ctrl+Enter to send."
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
              e.preventDefault();
              send();
            }
          }}
        />
        <div className="composer-actions">
          {running ? (
            <button type="button" className="btn" onClick={stop}>
              Stop
            </button>
          ) : null}
          <button type="submit" className="btn btn-primary" disabled={!text.trim() || running}>
            Ask
          </button>
        </div>
      </form>
    </section>
  );
}
