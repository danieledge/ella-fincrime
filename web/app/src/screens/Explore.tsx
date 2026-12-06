import { useEffect, useState } from 'react';
import { Link, useNavigate, useSearch } from '@tanstack/react-router';
import { reduceEvent, startAsk } from '@ella/stream-client';
import { Notice } from '@ella/ui';
import { GraphView, TableView, fallbackTableSpec, resolveSpec, toGraphRows, useEvidence, type GraphSpec } from '@ella/view-registry';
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

/**
 * The questions asked, in order, to get a graph on this screen. The mock answers a network question
 * directly. The real API builds a graph from the rows of an earlier answer, so it is asked for a
 * small set of customers first and then for those as a graph.
 */
const GRAPH_STEPS: Record<'mock' | 'real', string[]> = {
  mock: ['Who shares an address or device with PERSON_001?'],
  real: ['Show me 5 wholesale customers', 'Show those as a graph'],
};

/** Runs the steps and pulls the first graph spec out of the last answer. */
function useGraphSpec(steps: string[]) {
  const api = useApi();
  const [state, setState] = useState<{ status: 'loading' | 'ok' | 'none' | 'error'; spec?: GraphSpec; message?: string }>({ status: 'loading' });
  const key = steps.join('|');
  useEffect(() => {
    const ctl = new AbortController();
    (async () => {
      let s = startAsk(steps[0] ?? '');
      try {
        let previous: string | null = null;
        for (const q of steps) {
          s = startAsk(q);
          for await (const ev of api.ask(q, { previousRunId: previous, signal: ctl.signal })) s = reduceEvent(s, ev);
          if (s.status === 'waiting') {
            setState({ status: 'error', message: 'The question needs a choice from you first. Ask it on the Ask screen.' });
            return;
          }
          previous = s.runId;
        }
        const g = s.specs.map((x) => resolveSpec(x).spec).find((x) => x?.kind === 'graph');
        setState(g ? { status: 'ok', spec: g as GraphSpec } : { status: 'none' });
      } catch (e) {
        if ((e as { name?: string }).name !== 'AbortError') setState({ status: 'error', message: e instanceof Error ? e.message : 'failed' });
      }
    })();
    return () => ctl.abort();
    // `steps` is a stable constant per mode; `key` stands in for it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, key]);
  return state;
}

export function ExploreGraph() {
  const api = useApi();
  const g = useGraphSpec(GRAPH_STEPS[api.mode]);
  const src = useRowSource();
  const ev = useEvidence();
  const spec = g.spec;
  const r = src.useRows(spec ? [spec.data.nodes, spec.data.edges] : []);
  const graphRows = toGraphRows(
    spec && r.status === 'ok' ? r.rows[spec.data.nodes] : undefined,
    spec && r.status === 'ok' ? r.rows[spec.data.edges] : undefined,
  );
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
            <GraphView
              spec={spec}
              nodeRows={graphRows.nodeRows}
              edgeRows={graphRows.edgeRows}
              full
              onExpand={src.expand ? (node) => (src.expand as NonNullable<typeof src.expand>)(spec.data.edges, node).then((x) => toGraphRows(x.nodes, x.edges)) : undefined}
            />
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
