import { resolveSpec, specHandles } from '@ella/view-registry';
import type { Turn } from '../state/ask';

function toList(v: unknown): string[] {
  if (Array.isArray(v)) return v.map((x) => (typeof x === 'string' ? x : JSON.stringify(x)));
  if (typeof v === 'string' && v) return [v];
  if (v && typeof v === 'object') return Object.entries(v).map(([k, x]) => `${k}: ${typeof x === 'string' ? x : JSON.stringify(x)}`);
  return [];
}

export function HowAnswered({ turn }: { turn: Turn | undefined }) {
  if (!turn) {
    return (
      <aside className="panel how" aria-label="How this was answered">
        <div className="panel-h">
          <h2>How this was answered</h2>
        </div>
        <div className="panel-b small muted">Ask a question and the query, sources and assumptions appear here.</div>
      </aside>
    );
  }
  const s = turn.state;
  const specs = s.specs.map((r) => resolveSpec(r).spec).filter((x) => x !== null);
  const handles = [...new Set(specs.flatMap((x) => specHandles(x)))];
  const engines = [...new Set(specs.map((x) => x.provenance?.engine).filter(Boolean))] as string[];
  const fromSpecs = specs.reduce((n, sp) => {
    const d = sp.data as { rowCount?: number; nodeCount?: number; edgeCount?: number } | undefined;
    return n + (d?.rowCount ?? 0) + (d?.nodeCount ?? 0) + (d?.edgeCount ?? 0);
  }, 0);
  const rows = fromSpecs || s.evidence.reduce((n, e) => n + e.row_count, 0);
  const assumptions = toList(s.assumptions);
  return (
    <aside className="panel how" aria-label="How this was answered">
      <div className="panel-h">
        <h2>How this was answered</h2>
      </div>
      {/* The side column scrolls, so the content needs a tab stop for keyboard users. */}
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
      <div className="panel-b small" role="group" tabIndex={0} aria-label="Query, sources and assumptions">
        <h3>Read-only query</h3>
        {s.queries.length > 0 ? (
          s.queries.map((q, i) => (
            <div key={i}>
              {q.label ? <p className="muted" style={{ margin: '4px 0 0' }}>{q.label}</p> : null}
              <pre className="mono" style={{ whiteSpace: 'pre-wrap', background: 'var(--paper-sunk)', padding: 8, margin: '4px 0 8px', border: '1px solid var(--hairline)' }}>
                {q.text}
              </pre>
            </div>
          ))
        ) : (
          <p className="muted">The server did not send query text for this run.</p>
        )}
        <h3>Defined terms</h3>
        {s.concepts.length > 0 ? (
          <ul style={{ paddingLeft: 18, margin: 0 }} data-testid="concept-pins">
            {s.concepts.map((c) => (
              <li key={`${c.scope}:${c.concept_id}`}>
                <span className="mono">{c.concept_id}</span>, version {c.version} ({c.scope})
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted">No defined term was used.</p>
        )}
        <h3>Sources</h3>
        <p>
          Engine: {engines.length ? engines.join(', ') : 'not reported'}.<br />
          Handles: <span className="mono">{handles.join(', ') || 'none'}</span>
        </p>
        <h3>Rows</h3>
        <p>
          {rows} rows, nodes and edges in the results. Rows scanned by the source are not reported.
        </p>
        <h3>Privacy</h3>
        <p>The model saw tokens such as PERSON_001, not names or account numbers. Nothing was written to any source.</p>
        <h3>Assumptions</h3>
        {assumptions.length > 0 ? (
          <ul style={{ paddingLeft: 18, margin: 0 }}>
            {assumptions.map((a) => (
              <li key={a}>{a}</li>
            ))}
          </ul>
        ) : (
          <p className="muted">None stated.</p>
        )}
        {s.gaps > 0 || s.duplicates > 0 ? (
          <p className="notice">
            {s.gaps > 0 ? `${s.gaps} stream events were missed. ` : ''}
            {s.duplicates > 0 ? `${s.duplicates} repeated events were ignored.` : ''}
          </p>
        ) : null}
      </div>
    </aside>
  );
}
