import { useRef, useState } from 'react';
import { useNavigate, useSearch } from '@tanstack/react-router';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { KnowledgeFile, KnowledgeState, KnowledgeType, QueueItem } from '@ella/api-client';
import { Notice, TabSet } from '@ella/ui';
import { useApi } from '../api';
import { SourcesNav } from '../components/SourcesNav';
import { errText } from '../lib/errors';
import { useKeys } from '../lib/keys';
import { BatchesPanel } from './knowledge/Batches';
import { ItemDetail, TYPE_WORD } from './knowledge/ItemDetail';
import { CoveragePanel, DiffPanel } from './knowledge/Reports';

const ARCHIVE = /\.(zip|tar|tgz|tar\.gz)$/i;

function readFile(f: File, as: 'text' | 'base64'): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onerror = () => reject(new Error(`could not read ${f.name}`));
    r.onload = () => {
      const v = String(r.result ?? '');
      resolve(as === 'text' ? v : v.slice(v.indexOf(',') + 1));
    };
    if (as === 'text') r.readAsText(f);
    else r.readAsDataURL(f);
  });
}

async function toInput(files: File[]): Promise<{ files: KnowledgeFile[]; archive_base64?: string }> {
  const archive = files.find((f) => ARCHIVE.test(f.name));
  if (archive) return { files: [], archive_base64: await readFile(archive, 'base64') };
  const out: KnowledgeFile[] = [];
  for (const f of files) {
    const path = (f as File & { webkitRelativePath?: string }).webkitRelativePath || f.name;
    out.push({ path, text: await readFile(f, 'text') });
  }
  return { files: out };
}

function UploadPanel({ onRun }: { onRun: (id: string) => void }) {
  const api = useApi();
  const [files, setFiles] = useState<File[]>([]);
  const [source, setSource] = useState('uploaded-files');
  const [confirm, setConfirm] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const start = useMutation({
    mutationFn: async () => api.knowledgeStart({ source, ...(await toInput(files)), confirm_secrets: confirm }),
    onSuccess: (r) => onRun(r.id),
  });
  const secretStop = start.error instanceof Error && /secret/i.test(start.error.message);
  return (
    <section className="panel" aria-labelledby="up-h" style={{ marginBottom: 14 }}>
      <div className="panel-h"><h2 id="up-h">Start a run</h2></div>
      <div className="panel-b">
        <p className="small">
          Upload SQL views, dbt or other model files, a data dictionary or policy documents, or one zip or tar archive of them. Files are read in memory and
          never run. A model, if one is used, sees text with secrets and personal data removed.
        </p>
        <label className="lbl" htmlFor="kn-files">Files or an archive</label>
        <input ref={input} id="kn-files" type="file" multiple onChange={(e) => setFiles([...(e.target.files ?? [])])} />
        <p className="small" data-testid="picked">{files.length === 0 ? 'Nothing chosen.' : `${files.length} chosen: ${files.map((f) => f.name).join(', ')}`}</p>
        <label className="lbl" htmlFor="kn-source">Name for this source</label>
        <input id="kn-source" className="field" value={source} onChange={(e) => setSource(e.target.value)} />
        {secretStop ? (
          <label className="radio-row">
            <input type="checkbox" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} /> I know the files look like they hold a secret, and I want the run to go on with it removed
          </label>
        ) : null}
        {start.isError ? <Notice role="alert">{errText(start.error)}</Notice> : null}
        <p>
          <button type="button" className="btn btn-primary" disabled={files.length === 0 || !source.trim() || start.isPending} onClick={() => start.mutate()}>
            {start.isPending ? 'Reading…' : 'Start run'}
          </button>
        </p>
      </div>
    </section>
  );
}

const TYPES: (KnowledgeType | 'all')[] = ['all', 'concept', 'code_list', 'field_def', 'lineage', 'term'];

function Queue({ runId }: { runId: string }) {
  const api = useApi();
  const qc = useQueryClient();
  const [type, setType] = useState<KnowledgeType | 'all'>('all');
  const [state, setState] = useState<KnowledgeState | 'all'>('pending');
  const [conf, setConf] = useState(false);
  const [sel, setSel] = useState<string | null>(null);
  const q = useQuery({
    queryKey: ['kn-queue', api.mode, runId, type, state, conf],
    queryFn: () => api.knowledgeQueue(runId, { type: type === 'all' ? undefined : type, state, conflictsOnly: conf }),
    retry: false,
  });
  const items = q.data?.items ?? [];
  const idx = Math.max(0, items.findIndex((i) => i.id === sel));
  const cur: QueueItem | undefined = items[idx];
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['kn-queue', api.mode, runId] });
    void qc.invalidateQueries({ queryKey: ['kn-run', api.mode, runId] });
  };
  const move = (d: number) => {
    const n = items[Math.max(0, Math.min(items.length - 1, idx + d))];
    if (n) setSel(n.id);
  };
  const click = (id: string) => () => document.getElementById(id)?.click();
  useKeys({ j: () => move(1), k: () => move(-1), a: click('kn-accept'), e: click('kn-edit'), x: click('kn-reject') });

  return (
    <div>
      <div className="mapping-tools" role="group" aria-label="Filter the queue">
        <label className="lbl" htmlFor="kn-type" style={{ display: 'inline' }}>Kind</label>{' '}
        <select id="kn-type" className="field" value={type} onChange={(e) => setType(e.target.value as KnowledgeType | 'all')}>
          {TYPES.map((t) => <option key={t} value={t}>{t === 'all' ? 'All kinds' : TYPE_WORD[t]}</option>)}
        </select>{' '}
        <label className="lbl" htmlFor="kn-state" style={{ display: 'inline' }}>State</label>{' '}
        <select id="kn-state" className="field" value={state} onChange={(e) => setState(e.target.value as KnowledgeState | 'all')}>
          <option value="pending">Pending</option>
          <option value="accepted">Accepted</option>
          <option value="rejected">Rejected</option>
          <option value="all">All</option>
        </select>{' '}
        <label className="radio-row" style={{ display: 'inline-flex' }}>
          <input type="checkbox" checked={conf} onChange={(e) => setConf(e.target.checked)} /> Conflicts only
        </label>
        <span className="small muted">j and k move, a accepts, e edits, x rejects.</span>
      </div>
      {q.isError ? <Notice role="alert">{errText(q.error)}</Notice> : null}
      <div className="mapping-body">
        <table className="data" aria-label="Review queue">
          <thead>
            <tr><th scope="col">Item</th><th scope="col">Kind</th><th scope="col">Confidence</th><th scope="col">Impact</th><th scope="col">State</th></tr>
          </thead>
          <tbody>
            {items.map((i) => (
              <tr key={i.id} tabIndex={0} aria-selected={cur?.id === i.id} data-selected={cur?.id === i.id ? 'true' : undefined} onClick={() => setSel(i.id)} onFocus={() => setSel(i.id)} data-conflict={i.conflicts > 0 ? 'true' : undefined}>
                <td>
                  {i.title}{' '}
                  {i.conflicts > 0 ? <span className="tag" data-flag="conflict">Conflict</span> : null}{' '}
                  {i.machine_drafted ? <span className="tag">Machine-drafted</span> : null}
                </td>
                <td>{TYPE_WORD[i.type] ?? i.type}</td>
                <td><span className="mono">{i.confidence.toFixed(2)}</span> {i.band}, tier {i.tier}</td>
                <td className="mono">{i.impact}</td>
                <td>{i.state}</td>
              </tr>
            ))}
            {q.data && items.length === 0 ? <tr><td colSpan={5} className="muted">Nothing in the queue with these filters.</td></tr> : null}
          </tbody>
        </table>
        {cur ? <ItemDetail key={cur.id} itemId={cur.id} onChanged={refresh} /> : null}
      </div>
    </div>
  );
}

/** Upload, review, bulk accept with a QA sample, coverage and gaps, and the diff against the previous run. */
export function KnowledgeReview() {
  const api = useApi();
  const search = useSearch({ strict: false }) as { run?: string };
  const navigate = useNavigate();
  const qc = useQueryClient();
  const runs = useQuery({ queryKey: ['kn-runs', api.mode], queryFn: () => api.knowledgeRuns(), retry: false });
  const runId = search.run ?? null;
  const run = useQuery({ queryKey: ['kn-run', api.mode, runId], queryFn: () => api.knowledgeRun(runId as string), enabled: Boolean(runId), retry: false });
  const open = (id: string) => {
    void qc.invalidateQueries({ queryKey: ['kn-runs', api.mode] });
    void navigate({ to: '/sources/knowledge', search: { run: id } });
  };
  const [tab, setTab] = useState('queue');
  const r = run.data;

  return (
    <div className="page">
      <div className="page-head">
        <h1>Knowledge review</h1>
        <span className="small muted">Everything here is a machine draft until a person accepts it.</span>
      </div>
      <SourcesNav />
      <details open={!r} className="fold">
        <summary>Start a run or open an earlier one</summary>
      <UploadPanel onRun={open} />

      <section className="panel" aria-labelledby="runs-h" style={{ marginBottom: 14 }}>
        <div className="panel-h"><h2 id="runs-h">Earlier runs</h2></div>
        <div className="panel-b">
          {runs.data && runs.data.length > 0 ? (
            <ul className="plain-list" aria-label="Earlier runs">
              {runs.data.map((x) => (
                <li key={x.id}>
                  <button type="button" className="btn btn-quiet" aria-current={x.id === runId ? 'true' : undefined} onClick={() => open(x.id)}>{x.id}</button>{' '}
                  <span className="small muted">{x.source}, {x.counts.items} items, {x.counts.conflicts} conflicts, {x.created_at.slice(0, 16).replace('T', ' ')}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="small muted">{runs.isError ? errText(runs.error) : 'No run yet.'}</p>
          )}
        </div>
      </section>
      </details>

      {r ? (
        <>
          <section aria-label="Run summary" className="panel" style={{ marginBottom: 14 }} data-testid="run-summary">
            <div className="panel-b">
              <p>
                <span className="mono">{r.id}</span>: {r.counts.items} candidates from {r.inventory.files.length} files.{' '}
                {r.counts.machine_drafted} are machine-drafted, {r.counts.conflicts} conflicts, {r.counts.flagged} flagged by a check against the data.
                {r.secret_findings > 0 ? ` ${r.secret_findings} possible secrets were removed before anything was read further.` : ''}
              </p>
              {r.inventory.skipped.length > 0 ? <p className="small muted">Skipped: {r.inventory.skipped.map((s) => `${s.path} (${s.reason})`).join(', ')}</p> : null}
            </div>
          </section>
          <TabSet
            label="Knowledge views"
            selected={tab}
            onSelect={setTab}
            tabs={[
              { id: 'queue', label: 'Queue', content: <Queue runId={r.id} /> },
              { id: 'batches', label: 'Bulk accept', content: <BatchesPanel runId={r.id} onChanged={() => void qc.invalidateQueries({ queryKey: ['kn-queue', api.mode, r.id] })} /> },
              { id: 'coverage', label: 'Coverage and gaps', content: <CoveragePanel runId={r.id} /> },
              { id: 'diff', label: 'Changes since the last run', content: <DiffPanel runId={r.id} /> },
            ]}
          />
        </>
      ) : null}
      {run.isError ? <Notice role="alert">{errText(run.error)}</Notice> : null}
    </div>
  );
}
