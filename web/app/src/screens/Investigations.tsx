import { useState } from 'react';
import { Link, useNavigate, useSearch } from '@tanstack/react-router';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { InvItem, Investigation, NarrativeExport } from '@ella/api-client';
import { EvidenceChip, HumanInk, MachineInk, Notice, TabSet, type TabDef } from '@ella/ui';
import { useEvidence } from '@ella/view-registry';
import { useApi } from '../api';
import { WidgetFrame } from '../components/WidgetFrame';

const errText = (e: unknown) => (e instanceof Error ? e.message : 'The request failed.');
const when = (at: string) => at.slice(0, 16).replace('T', ' ');

function evidenceOf(it: InvItem): string[] {
  if (it.kind === 'evidence') return it.evidence_id ? [it.evidence_id] : [];
  return (it.spec as { evidence?: string[] } | null)?.evidence ?? [];
}

function Notes({ inv, itemId }: { inv: Investigation; itemId: number | null }) {
  return (
    <>
      {inv.annotation_list
        .filter((a) => a.item_id === itemId)
        .map((a) => (
          <HumanInk key={a.annotation_id} by={`${a.initials} (${a.author})`} at={when(a.at)}>{a.text}</HumanInk>
        ))}
    </>
  );
}

function Annotator({ id, itemId, onSaved, label }: { id: string; itemId: number | null; onSaved: (i: Investigation) => void; label: string }) {
  const api = useApi();
  const [text, setText] = useState('');
  const m = useMutation({
    mutationFn: () => api.annotate(id, text.trim(), itemId),
    onSuccess: (i) => {
      setText('');
      onSaved(i);
    },
  });
  const fid = `ann-${itemId ?? 'board'}`;
  return (
    <div>
      <label className="lbl" htmlFor={fid}>{label}</label>
      <textarea id={fid} className="field" rows={2} value={text} onChange={(e) => setText(e.target.value)} />
      <button type="button" className="btn" disabled={!text.trim() || m.isPending} onClick={() => m.mutate()}>Add note</button>
      {m.isError ? <Notice role="alert">{errText(m.error)}</Notice> : null}
    </div>
  );
}

function Card({ it, n, count, inv, onChange }: { it: InvItem; n: number; count: number; inv: Investigation; onChange: (i: Investigation) => void }) {
  const api = useApi();
  const ev = useEvidence();
  const id = inv.investigation_id;
  const move = useMutation({ mutationFn: (d: 'up' | 'down') => api.moveItem(id, it.item_id, d), onSuccess: onChange });
  const remove = useMutation({ mutationFn: () => api.unpin(id, it.item_id), onSuccess: onChange });
  const refs = evidenceOf(it);
  return (
    <li className="panel inv-card" aria-label={`Item ${n}: ${it.title}`} data-item-kind={it.kind}>
      <header className="panel-h">
        <h3>{n}. {it.kind === 'evidence' ? 'Evidence' : 'View'}: <span style={{ textTransform: 'none' }}>{it.title}</span></h3>
        <div role="group" aria-label={`Order and remove, item ${n}`} className="widget-controls">
          <button type="button" className="btn btn-quiet" disabled={n === 1 || move.isPending} onClick={() => move.mutate('up')}>Move up</button>
          <button type="button" className="btn btn-quiet" disabled={n === count || move.isPending} onClick={() => move.mutate('down')}>Move down</button>
          <button type="button" className="btn btn-quiet" disabled={remove.isPending} onClick={() => remove.mutate()}>Remove</button>
        </div>
      </header>
      <div className="panel-b">
        {it.kind === 'widget' ? (
          <WidgetFrame raw={it.spec} pinned={false} onPin={() => undefined} hidePin headingLevel={3} />
        ) : (
          <p className="small" style={{ margin: 0 }}>
            <EvidenceChip meta={ev.meta(it.evidence_id as string)} onOpen={ev.open} /> <span className="mono">{it.tool}</span>, {it.row_count} rows.
          </p>
        )}
        {it.kind === 'widget' ? (
          <p className="small muted" style={{ margin: '6px 0 0' }}>
            If the rows no longer load, the stored result has expired (results are kept for a day). The evidence records behind it still open from their chips.
          </p>
        ) : null}
        {refs.length > 0 && it.kind === 'widget' ? <p className="small" style={{ margin: '4px 0 0' }}>Evidence: {refs.map((e) => <EvidenceChip key={e} meta={ev.meta(e)} onOpen={ev.open} />)}</p> : null}
        <p className="small muted" style={{ margin: '4px 0 0' }}>Added by {it.added_by}, {when(it.added_at)}. Source: {it.source}.</p>
        <Notes inv={inv} itemId={it.item_id} />
        <Annotator id={id} itemId={it.item_id} onSaved={onChange} label={`Note on item ${n}`} />
        {move.isError ? <Notice role="alert">{errText(move.error)}</Notice> : null}
        {remove.isError ? <Notice role="alert">{errText(remove.error)}</Notice> : null}
      </div>
    </li>
  );
}

function Board({ inv, onChange }: { inv: Investigation; onChange: (i: Investigation) => void }) {
  if (inv.item_list.length === 0) return <p className="muted">Nothing is pinned yet. Use "To investigation" on a widget, or "Add to investigation" on an evidence record.</p>;
  return (
    <ol className="inv-board" style={{ listStyle: 'none', padding: 0, margin: 0 }} aria-label="Pinned items, in order">
      {inv.item_list.map((it, i) => <Card key={it.item_id} it={it} n={i + 1} count={inv.item_list.length} inv={inv} onChange={onChange} />)}
    </ol>
  );
}

function LedgerList({ inv }: { inv: Investigation }) {
  const ev = useEvidence();
  const cited = (e: string) => inv.item_list.filter((i) => evidenceOf(i).includes(e)).map((i) => i.position);
  const rows = inv.item_list.flatMap((it) => evidenceOf(it).map((e) => ({ it, e })));
  return (
    <table className="data" aria-label="Evidence ledger for this investigation">
      <thead>
        <tr>
          <th scope="col">Item</th>
          <th scope="col">Type</th>
          <th scope="col">Evidence</th>
          <th scope="col">Source</th>
          <th scope="col">Added by</th>
          <th scope="col">Cited in items</th>
        </tr>
      </thead>
      <tbody>
        {rows.length === 0 ? <tr><td colSpan={6}>Nothing pinned yet.</td></tr> : null}
        {rows.map(({ it, e }) => (
          <tr key={`${it.item_id}-${e}`}>
            <td className="num">{it.position}</td>
            <td>{it.kind === 'evidence' ? it.tool : `view: ${it.title}`}</td>
            <td><EvidenceChip meta={ev.meta(e)} onOpen={ev.open} /></td>
            <td>{it.source}</td>
            <td>{it.added_by}</td>
            <td>{cited(e).join(', ')}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Notebook({ inv, onChange }: { inv: Investigation; onChange: (i: Investigation) => void }) {
  const api = useApi();
  const [out, setOut] = useState<NarrativeExport | null>(null);
  const [say, setSay] = useState('');
  const exp = useMutation({ mutationFn: () => api.exportNarrative(inv.investigation_id), onSuccess: (r) => { setOut(r); setSay('Draft prepared.'); } });
  const copy = () => {
    if (!out) return;
    const nope = () => setSay('The browser blocked the clipboard. Select the text and copy it by hand.');
    if (navigator.clipboard?.writeText) void navigator.clipboard.writeText(out.text).then(() => setSay('Draft copied. Nothing was sent anywhere.'), nope);
    else nope();
  };
  const download = () => {
    if (!out) return;
    const url = URL.createObjectURL(new Blob([out.text], { type: 'text/plain;charset=utf-8' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = out.filename;
    a.click();
    URL.revokeObjectURL(url);
    setSay(`Downloaded ${out.filename}.`);
  };
  return (
    <div className="inv-notebook">
      <section aria-label="Notebook">
        <h3 className="small">Notebook</h3>
        <p className="small muted">Your notes, in your own words. They are kept as written, with your initials and the time.</p>
        <Notes inv={inv} itemId={null} />
        <Annotator id={inv.investigation_id} itemId={null} onSaved={onChange} label="Add a note to the notebook" />
        {inv.item_list.some((i) => inv.annotation_list.some((a) => a.item_id === i.item_id)) ? (
          <>
            <h3 className="small" style={{ marginTop: 12 }}>Notes on items</h3>
            <ul style={{ paddingLeft: 18 }}>
              {inv.item_list.filter((i) => inv.annotation_list.some((a) => a.item_id === i.item_id)).map((i) => (
                <li key={i.item_id}>Item {i.position}, {i.title}: {inv.annotation_list.filter((a) => a.item_id === i.item_id).map((a) => `${a.text} (${a.initials})`).join('; ')}</li>
              ))}
            </ul>
          </>
        ) : null}
      </section>
      <section aria-label="Draft narrative" style={{ marginTop: 14 }}>
        <h3 className="small">Draft narrative</h3>
        <p className="small muted">
          Plain text with the evidence references. Downloading or copying is logged with a hash of the text. Nothing is sent to a case system.
        </p>
        <button type="button" className="btn" disabled={exp.isPending} onClick={() => exp.mutate()}>
          {exp.isPending ? 'Preparing…' : out ? 'Prepare again' : 'Prepare the draft'}
        </button>
        {exp.isError ? <Notice role="alert">{errText(exp.error)}</Notice> : null}
        {out ? (
          <div style={{ marginTop: 8 }}>
            <MachineInk as="section" aria-label="Draft narrative text" label="Draft, advisory">
              <p style={{ margin: '0 0 4px', fontWeight: 700 }} data-testid="draft-header">Draft, advisory. Generated with AI assistance. Not filed. Verify before use.</p>
              {/* A scrollable region needs a tab stop. */}
              {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
              <pre tabIndex={0} aria-label="Narrative text" data-testid="draft-text" style={{ whiteSpace: 'pre-wrap', maxHeight: 320, overflow: 'auto', margin: 0, fontFamily: 'var(--font-serif)' }}>{out.text}</pre>
            </MachineInk>
            <ul aria-label="Checks on the draft" style={{ paddingLeft: 18 }}>
              {out.checks.map((c) => <li key={c.id} data-check-status={c.status}><strong>{c.status === 'ok' ? 'OK' : 'Check'}:</strong> {c.text}</li>)}
            </ul>
            <p className="small muted">
              The tipping-off check is a stub. It looks for a short fixed list of phrases and is not a review. Read the draft yourself before it goes anywhere.
            </p>
            <div style={{ display: 'flex', gap: 6 }}>
              <button type="button" className="btn" onClick={copy}>Copy text</button>
              <button type="button" className="btn" onClick={download}>Download .txt</button>
            </div>
            <p className="small" role="status">{say}</p>
          </div>
        ) : null}
      </section>
    </div>
  );
}

function Detail({ id }: { id: string }) {
  const api = useApi();
  const qc = useQueryClient();
  const [view, setView] = useState('board');
  const q = useQuery({ queryKey: ['investigation', api.mode, id], queryFn: () => api.investigation(id), retry: false });
  const onChange = (i: Investigation) => {
    qc.setQueryData(['investigation', api.mode, id], i);
    void qc.invalidateQueries({ queryKey: ['investigations'] });
  };
  if (q.isPending) return <p role="status">Loading…</p>;
  if (q.isError) return <Notice role="alert">The investigation could not be loaded: {errText(q.error)}</Notice>;
  const inv = q.data;
  const tabs: TabDef[] = [
    { id: 'board', label: 'Board', content: <Board inv={inv} onChange={onChange} /> },
    { id: 'notebook', label: 'Notebook', content: <Notebook inv={inv} onChange={onChange} /> },
    { id: 'list', label: 'List', content: <LedgerList inv={inv} /> },
  ];
  return (
    <section aria-label={`Investigation ${inv.title}`}>
      <h2 style={{ fontSize: '1.05rem', margin: '0 0 2px' }}>{inv.title}</h2>
      <p className="small muted" style={{ margin: '0 0 8px' }}>
        <span className="mono">{inv.investigation_id}</span>
        {inv.alert_id ? <> started from alert <Link to="/alerts/$alertId" params={{ alertId: inv.alert_id }}>{inv.alert_id}</Link></> : null}. {inv.items} items, {inv.annotations} notes.
        Kept in ELLA's own store. Nothing here is written to a source system.
      </p>
      <TabSet tabs={tabs} selected={view} onSelect={setView} label="Investigation views" />
    </section>
  );
}

export function Investigations() {
  const api = useApi();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const { id } = useSearch({ from: '/investigations' });
  const [title, setTitle] = useState('');
  const list = useQuery({ queryKey: ['investigations', api.mode], queryFn: () => api.investigations(), retry: false });
  const create = useMutation({
    mutationFn: () => api.createInvestigation(title.trim()),
    onSuccess: (i) => {
      setTitle('');
      void qc.invalidateQueries({ queryKey: ['investigations'] });
      void navigate({ to: '/investigations', search: { id: i.investigation_id } });
    },
  });
  const open = id ?? list.data?.[0]?.investigation_id;
  return (
    <div className="page">
      <div className="page-head">
        <h1>Investigations</h1>
        <span className="small muted">An evidence board and notebook. Read-only toward every source; your notes stay in ELLA.</span>
      </div>
      <div className="inv-layout">
        <nav aria-label="Your investigations" className="inv-list">
          {list.isError ? <Notice role="alert">The list could not be loaded: {errText(list.error)}</Notice> : null}
          {list.data && list.data.length === 0 ? <p className="small muted">None yet. Promote an alert from its triage screen, or start one here.</p> : null}
          <ul style={{ listStyle: 'none', padding: 0, margin: '0 0 12px' }}>
            {(list.data ?? []).map((i) => (
              <li key={i.investigation_id} style={{ marginBottom: 4 }}>
                <Link to="/investigations" search={{ id: i.investigation_id }} aria-current={open === i.investigation_id ? 'page' : undefined} className="inv-link">
                  {i.title}
                </Link>
                <div className="small muted">{i.items} items, {i.annotations} notes</div>
              </li>
            ))}
          </ul>
          <label className="lbl" htmlFor="inv-title">New investigation</label>
          <input id="inv-title" className="field" style={{ width: '100%' }} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="A short title" />
          <button type="button" className="btn" style={{ marginTop: 4 }} aria-disabled={title.trim().length < 3 || create.isPending} onClick={() => title.trim().length >= 3 && create.mutate()}>
            Start
          </button>
          {create.isError ? <Notice role="alert">{errText(create.error)}</Notice> : null}
        </nav>
        <div className="inv-main">{open ? <Detail id={open} key={open} /> : <p className="muted">Choose an investigation, or start one.</p>}</div>
      </div>
    </div>
  );
}
