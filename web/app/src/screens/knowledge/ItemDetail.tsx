import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { KnowledgeConflict, KnowledgeItem } from '@ella/api-client';
import { Glyph, Notice } from '@ella/ui';
import { useApi } from '../../api';
import { errText } from '../../lib/errors';

export const TYPE_WORD: Record<string, string> = {
  concept: 'Concept',
  code_list: 'Code list',
  field_def: 'Field definition',
  lineage: 'Lineage',
  term: 'Policy term',
};

function Cell({ v }: { v: unknown }) {
  return <td className="mono">{v === null || v === undefined ? '' : String(v)}</td>;
}

export function ConflictBox({ c, onResolved }: { c: KnowledgeConflict; onResolved: () => void }) {
  const api = useApi();
  const [note, setNote] = useState('');
  const resolve = useMutation({
    mutationFn: (d: 'code' | 'document' | 'other') => api.knowledgeResolve(c.id, d, note),
    onSuccess: onResolved,
  });
  return (
    <section className="conflict" role="group" aria-label="Conflict between document and code" data-testid="conflict">
      <h4>
        <Glyph name="diamond" /> The document and the code disagree
      </h4>
      <p>{c.summary}.</p>
      <div className="side-by-side">
        <blockquote>
          <span className="small muted">Document, {c.document.citation.path}{c.document.citation.start_line ? ` line ${c.document.citation.start_line}` : ''}</span>
          <br />
          {c.document.definition}
        </blockquote>
        <blockquote>
          <span className="small muted">Code, {c.code.citation.path}{c.code.citation.start_line ? ` line ${c.code.citation.start_line}` : ''}</span>
          <br />
          <span className="mono">{c.code.predicate}</span>
        </blockquote>
      </div>
      {c.data.comparable ? (
        <p className="small">
          On the data: {c.data.both} rows match both, {c.data.code_only} match the code only, {c.data.document_only} match the document only.
        </p>
      ) : null}
      <p className="small" data-testid="precedence-rule">
        <strong>Precedence rule.</strong> {c.rule} For now the {c.default_taken} wins, and questions that depend on this term are held back from triage until someone decides.
      </p>
      {c.status === 'resolved' ? (
        <p role="status">Resolved in favour of {c.resolution?.decision} by {c.resolution?.by}: {c.resolution?.note}</p>
      ) : (
        <div>
          <label className="lbl" htmlFor={`res-${c.id}`}>Reason for the decision (approver or administrator)</label>
          <input id={`res-${c.id}`} className="field" style={{ width: '100%', maxWidth: 480 }} value={note} onChange={(e) => setNote(e.target.value)} />
          <p style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            {(['code', 'document', 'other'] as const).map((d) => (
              <button key={d} type="button" className="btn" disabled={!note.trim() || resolve.isPending} onClick={() => resolve.mutate(d)}>
                {d === 'code' ? 'The code is right' : d === 'document' ? 'The document is right' : 'Neither, owner to decide'}
              </button>
            ))}
          </p>
          {resolve.isError ? <Notice role="alert">{errText(resolve.error)}</Notice> : null}
        </div>
      )}
    </section>
  );
}

export function ItemDetail({ itemId, onChanged }: { itemId: string; onChanged: () => void }) {
  const api = useApi();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ['kn-item', api.mode, itemId], queryFn: () => api.knowledgeItem(itemId), retry: false });
  const [editing, setEditing] = useState(false);
  const [desc, setDesc] = useState('');
  const [rejecting, setRejecting] = useState(false);
  const [why, setWhy] = useState('');
  const done = () => {
    void qc.invalidateQueries({ queryKey: ['kn-item', api.mode, itemId] });
    onChanged();
  };
  const accept = useMutation({ mutationFn: (edits?: Record<string, unknown>) => api.knowledgeAccept(itemId, edits), onSuccess: () => { setEditing(false); done(); } });
  const reject = useMutation({ mutationFn: () => api.knowledgeReject(itemId, why), onSuccess: () => { setRejecting(false); setWhy(''); done(); } });
  const it: KnowledgeItem | undefined = q.data;
  if (q.isError) return <Notice role="alert">{errText(q.error)}</Notice>;
  if (!it) return <p role="status">Loading…</p>;
  const pending = it.state === 'pending';
  const err = accept.error ?? reject.error;
  const sampleCols = it.sample_rows[0] ? Object.keys(it.sample_rows[0]) : [];
  const description = typeof it.payload.description === 'string' ? it.payload.description : '';

  return (
    <section className="panel" aria-label={`Item ${it.title}`} data-testid="item-detail">
      <div className="panel-h">
        <h3>{it.title}</h3>
        <span>
          {it.machine_drafted ? <span className="tag" data-testid="machine-drafted">Machine-drafted</span> : null}{' '}
          <span className="tag">{TYPE_WORD[it.type] ?? it.type}</span> <span className="tag">Tier {it.tier}</span>
        </span>
      </div>
      <div className="panel-b">
        {it.conflicts.map((c) => (
          <ConflictBox key={c.id} c={c} onResolved={done} />
        ))}
        <p className="small">
          Confidence <span className="mono">{it.confidence.toFixed(2)}</span> ({it.band}), found by {it.origin.replace(/_/g, ' ')}. State: {it.state}.
          {it.needs_revalidation ? ' This changed since the earlier run, so check it again.' : ''}
        </p>
        {it.flags.length > 0 ? <Notice>{it.flags.join('. ')}</Notice> : null}

        <div className="side-by-side">
          <div>
            <h4 className="small">Where it came from</h4>
            {it.sources.length === 0 ? <p className="muted small">No source lines are held for this item.</p> : null}
            {it.sources.map((s) => (
              <figure key={`${s.path}${s.start_line ?? ''}`} className="cite" aria-label={`Source ${s.path}`}>
                <figcaption className="small mono">{s.path}{s.start_line ? `:${s.start_line}` : ''}</figcaption>
                {/* A scrolling code block must be reachable by keyboard (axe scrollable-region-focusable). */}
                {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
                <pre tabIndex={0} aria-label={`Lines of ${s.path}`}>
                  {s.lines.map((l) => (
                    <span key={l.n} className="src-line">
                      <span className="ln">{l.n}</span>
                      {l.text}
                      {'\n'}
                    </span>
                  ))}
                </pre>
              </figure>
            ))}
          </div>
          <div>
            <h4 className="small">What ELLA proposes</h4>
            {description ? <p className="machine">{description}</p> : null}
            {typeof it.payload.entity === 'string' ? <p className="small">Entity: <span className="mono">{String(it.payload.entity)}</span></p> : null}
            {it.payload.synonyms && it.payload.synonyms.length > 0 ? <p className="small">Also called: {it.payload.synonyms.join(', ')}</p> : null}
            {it.validation?.compiled_text ? (
              <>
                <p className="small">Compiled predicate, as it would run:</p>
                <pre className="mono machine" aria-label="Compiled predicate">{it.validation.compiled_text}</pre>
                <p className="small">
                  Checked against the data: {it.validation.selected} of {it.validation.entity_rows} rows selected
                  {typeof it.validation.share === 'number' ? ` (${Math.round(it.validation.share * 100)}%)` : ''}. Result: {it.validation.status}.
                </p>
              </>
            ) : null}
            <h4 className="small">Sample rows, tokenised</h4>
            {sampleCols.length > 0 ? (
              <table className="data" aria-label="Masked sample rows">
                <thead><tr>{sampleCols.map((c) => <th key={c} scope="col">{c}</th>)}</tr></thead>
                <tbody>
                  {it.sample_rows.map((r, i) => (
                    <tr key={i}>{sampleCols.map((c) => <Cell key={c} v={r[c]} />)}</tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="small muted">No sample rows for this kind of item.</p>
            )}
          </div>
        </div>

        {it.signals.length > 0 ? (
          <details>
            <summary>Why this confidence</summary>
            <ul className="plain-list">
              {it.signals.map((s) => (
                <li key={s.name}>{s.name}, {s.effect >= 0 ? '+' : ''}{s.effect.toFixed(2)}{s.note ? `: ${s.note}` : ''}</li>
              ))}
            </ul>
          </details>
        ) : null}

        {err ? <Notice role="alert">{errText(err)}</Notice> : null}
        {pending ? (
          editing ? (
            <form onSubmit={(e) => { e.preventDefault(); accept.mutate({ description: desc }); }}>
              <label className="lbl" htmlFor="edit-desc">Description</label>
              <textarea id="edit-desc" className="field" rows={3} value={desc} onChange={(e) => setDesc(e.target.value)} ref={(el) => el?.focus()} />
              <p>
                <button type="submit" className="btn btn-primary" disabled={accept.isPending || !desc.trim()}>Accept with this edit</button>{' '}
                <button type="button" className="btn" onClick={() => setEditing(false)}>Cancel</button>
              </p>
            </form>
          ) : rejecting ? (
            <form onSubmit={(e) => { e.preventDefault(); reject.mutate(); }}>
              <label className="lbl" htmlFor="rej-why">Why is this wrong?</label>
              <input id="rej-why" className="field" style={{ width: '100%', maxWidth: 480 }} value={why} onChange={(e) => setWhy(e.target.value)} ref={(el) => el?.focus()} />
              <p>
                <button type="submit" className="btn btn-primary" disabled={reject.isPending || !why.trim()}>Reject</button>{' '}
                <button type="button" className="btn" onClick={() => setRejecting(false)}>Cancel</button>
              </p>
            </form>
          ) : (
            <p style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <button type="button" id="kn-accept" className="btn btn-primary" disabled={accept.isPending} onClick={() => accept.mutate(undefined)} aria-keyshortcuts="a">Accept <kbd>a</kbd></button>
              <button type="button" id="kn-edit" className="btn" onClick={() => { setDesc(description); setEditing(true); }} aria-keyshortcuts="e">Edit <kbd>e</kbd></button>
              <button type="button" id="kn-reject" className="btn" onClick={() => setRejecting(true)} aria-keyshortcuts="x">Reject <kbd>x</kbd></button>
            </p>
          )
        ) : (
          <p role="status">This item is {it.state}{it.reject_reason ? `: ${it.reject_reason}` : ''}.</p>
        )}
        {pending && it.type === 'concept' ? (
          <p className="small muted">Accepting a concept saves it as a draft in the registry. Approval stays on the Governance screen.</p>
        ) : null}
      </div>
    </section>
  );
}
