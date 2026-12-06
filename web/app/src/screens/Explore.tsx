import { useEffect, useState } from 'react';
import { Link, useNavigate, useSearch } from '@tanstack/react-router';
import { reduceEvent, startAsk } from '@ella/stream-client';
import { Notice } from '@ella/ui';
import { GraphView, TableView, fallbackTableSpec, resolveSpec, useEvidence, type GraphSpec } from '@ella/view-registry';
import { useApi, useRowSource } from '../api';
import { useKeys } from '../lib/keys';

function ExploreNav({ current }: { current: 'data' | 'graph' }) {
  return (
    <nav aria-label="Explore" className="subnav">
      <Link to="/explore" aria-current={current === 'data' ? 'page' : undefined}>Data</Link>
      <Link to="/explore/graph" aria-current={current === 'graph' ? 'page' : undefined}>Link analysis</Link>
    </nav>
  );
}

/** Loads one handle into a plain table so it can be read and sorted by hand. */
export function ExploreData() {
  const { handle } = useSearch({ from: '/explore' });
  const navigate = useNavigate();
  const [text, setText] = useState(handle ?? '');
  const src = useRowSource();
  const valid = handle !== undefined && /^h_[0-9a-z]{4,32}$/.test(handle);
  const r = src.useRows(valid ? [handle] : []);
  const rows = r.status === 'ok' && valid ? r.rows[handle]?.rows : undefined;
  const spec = rows
    ? fallbackTableSpec(handle as string, `Handle ${handle}`, Object.keys(rows[0] ?? {}), '')
    : null;
  return (
    <div className="page">
      <ExploreNav current="data" />
      <div className="page-head">
        <h1>Data explorer</h1>
      </div>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void navigate({ to: '/explore', search: { handle: text.trim() || undefined } });
        }}
        style={{ display: 'flex', gap: 8, alignItems: 'end', marginBottom: 10 }}
      >
        <div>
          <label className="lbl" htmlFor="handle">Result handle</label>
          <input id="handle" className="field mono" value={text} onChange={(e) => setText(e.target.value)} placeholder="h_tx01" />
        </div>
        <button type="submit" className="btn">Load</button>
      </form>
      {!handle ? <p className="muted">Enter a handle from an answer, or use Explorer on a widget. Pivoting and SQL are not in this version.</p> : null}
      {handle && !valid ? <Notice role="alert">That is not a handle. Handles look like h_7c2e91.</Notice> : null}
      {valid && r.status === 'loading' ? <p className="muted" role="status">Loading rows…</p> : null}
      {valid && r.status === 'error' ? <Notice role="alert">{r.message}</Notice> : null}
      {spec && rows ? (
        <section className="panel">
          <div className="panel-b">
            <TableView spec={{ ...spec, body: { ...spec.body, pageSize: 100 } }} rows={rows} />
          </div>
        </section>
      ) : null}
    </div>
  );
}

/** Pulls the first graph spec out of an answer to a fixed question, so the screen works the same in mock and real mode. */
function useGraphSpec(question: string) {
  const api = useApi();
  const [state, setState] = useState<{ status: 'loading' | 'ok' | 'none' | 'error'; spec?: GraphSpec; message?: string }>({ status: 'loading' });
  useEffect(() => {
    const ctl = new AbortController();
    (async () => {
      let s = startAsk(question);
      try {
        for await (const ev of api.ask(question, ctl.signal)) s = reduceEvent(s, ev);
        const g = s.specs.map((x) => resolveSpec(x).spec).find((x) => x?.kind === 'graph');
        setState(g ? { status: 'ok', spec: g as GraphSpec } : { status: 'none' });
      } catch (e) {
        if ((e as { name?: string }).name !== 'AbortError') setState({ status: 'error', message: e instanceof Error ? e.message : 'failed' });
      }
    })();
    return () => ctl.abort();
  }, [api, question]);
  return state;
}

export function ExploreGraph() {
  const g = useGraphSpec('Who shares an address or device with PERSON_001?');
  const src = useRowSource();
  const ev = useEvidence();
  const spec = g.spec;
  const r = src.useRows(spec ? [spec.data.nodes, spec.data.edges] : []);
  useKeys({});
  return (
    <div className="page">
      <ExploreNav current="graph" />
      <div className="page-head">
        <h1>Link analysis</h1>
        {spec ? <span className="small muted">{spec.title}</span> : null}
      </div>
      {g.status === 'loading' ? <p className="muted" role="status">Loading the network…</p> : null}
      {g.status === 'none' ? <Notice>The answer had no graph view.</Notice> : null}
      {g.status === 'error' ? <Notice role="alert">{g.message}</Notice> : null}
      {spec && r.status === 'loading' ? <p className="muted" role="status">Loading rows…</p> : null}
      {spec && r.status === 'error' ? <Notice role="alert">{r.message}</Notice> : null}
      {spec && r.status === 'ok' ? (
        <section className="panel" aria-label="Link graph">
          <div className="panel-b">
            <GraphView spec={spec} nodeRows={r.rows[spec.data.nodes]?.rows ?? []} edgeRows={r.rows[spec.data.edges]?.rows ?? []} full />
            {spec.evidence?.length ? (
              <p className="small muted" style={{ marginTop: 6 }}>
                Evidence: {spec.evidence.join(', ')} ({ev.meta(spec.evidence[0] as string).tool ?? 'no detail'})
              </p>
            ) : null}
          </div>
        </section>
      ) : null}
    </div>
  );
}
