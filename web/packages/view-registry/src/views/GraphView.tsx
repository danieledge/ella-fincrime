import { useId, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import { EvidenceChip } from '@ella/ui';
import { useEvidence } from '../context';
import { formatValue } from '../format';
import {
  VIEW_H,
  VIEW_W,
  edgeStyle,
  mergeRows,
  nodeStyle,
  shapeGraph,
    type GNode,
  type LayoutName,
} from '../shape/graph';
import type { GraphSpec, Row } from '../types';
import { PlainTable } from './PlainTable';

function radius(n: GNode): number {
  return 10 + Math.min(n.degree, 8) * 1.4;
}

function NodeShape({ n, selected }: { n: GNode; selected: boolean }) {
  const st = nodeStyle(n.type);
  const r = radius(n);
  const common = { fill: st.color, fillOpacity: 0.85, stroke: 'var(--ink)', strokeWidth: selected ? 3 : 1.4 } as const;
  switch (st.shape) {
    case 'diamond':
      return <polygon {...common} points={`${n.x},${n.y - r * 1.25} ${n.x + r * 1.25},${n.y} ${n.x},${n.y + r * 1.25} ${n.x - r * 1.25},${n.y}`} />;
    case 'square':
      return <rect {...common} x={n.x - r} y={n.y - r} width={2 * r} height={2 * r} />;
    case 'triangle':
      return <polygon {...common} points={`${n.x},${n.y - r * 1.25} ${n.x + r * 1.2},${n.y + r * 0.9} ${n.x - r * 1.2},${n.y + r * 0.9}`} />;
    case 'hexagon': {
      const pts = Array.from({ length: 6 }, (_, i) => {
        const a = (Math.PI / 3) * i;
        return `${n.x + r * 1.15 * Math.cos(a)},${n.y + r * 1.15 * Math.sin(a)}`;
      }).join(' ');
      return <polygon {...common} points={pts} />;
    }
    default:
      return <circle {...common} cx={n.x} cy={n.y} r={r} />;
  }
}

/** Gives parallel edges between the same two nodes a slight curve so they do not overlap. */
function edgePath(a: GNode, b: GNode, idx: number): string {
  if (idx === 0) return `M${a.x},${a.y} L${b.x},${b.y}`;
  const mx = (a.x + b.x) / 2;
  const my = (a.y + b.y) / 2;
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const len = Math.hypot(dx, dy) || 1;
  const off = 22 * Math.ceil(idx / 2) * (idx % 2 ? 1 : -1);
  return `M${a.x},${a.y} Q${mx + (-dy / len) * off},${my + (dx / len) * off} ${b.x},${b.y}`;
}

export interface GraphViewProps {
  spec: GraphSpec;
  nodeRows: Row[];
  edgeRows: Row[];
  /** Taller canvas and a toolbar for the full link-analysis screen. */
  full?: boolean;
  /** Fetches the links around one node, already in graph row form. Absent when the API cannot. */
  onExpand?: (nodeId: string) => Promise<{ nodeRows: Row[]; edgeRows: Row[] }>;
}

export function GraphView({ spec, nodeRows: baseNodes, edgeRows: baseEdges, full, onExpand }: GraphViewProps) {
  const ev = useEvidence();
  const uid = useId();
  const [layoutName, setLayoutName] = useState<LayoutName>(spec.body.layout ?? 'force');
  const [hiddenTypes, setHiddenTypes] = useState<Set<string>>(new Set());
  const [selected, setSelected] = useState<string | null>(spec.body.focus?.[0] ?? null);
  const [asList, setAsList] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [focusId, setFocusId] = useState<string | null>(null);
  const [added, setAdded] = useState<{ nodeRows: Row[]; edgeRows: Row[] }>({ nodeRows: [], edgeRows: [] });
  const [expand, setExpand] = useState<{ state: 'idle' | 'busy' | 'error'; message: string }>({ state: 'idle', message: '' });
  const nodeRows = useMemo(() => mergeRows(baseNodes, added.nodeRows, (r) => String(r.id)), [baseNodes, added.nodeRows]);
  const edgeRows = useMemo(
    () => mergeRows(baseEdges, added.edgeRows, (r) => `${String(r.source)}|${String(r.target)}|${String(r.type)}`),
    [baseEdges, added.edgeRows],
  );
  const nodeRefs = useRef(new Map<string, SVGGElement>());

  const shaped = useMemo(
    () => shapeGraph(spec, nodeRows, edgeRows, { layout: layoutName, hiddenEdgeTypes: hiddenTypes }),
    [spec, nodeRows, edgeRows, layoutName, hiddenTypes],
  );
  const byId = useMemo(() => new Map(shaped.nodes.map((n) => [n.id, n])), [shaped.nodes]);
  const allEdgeTypes = useMemo(() => [...new Set(edgeRows.map((r) => String(r.type ?? 'other')))].sort(), [edgeRows]);
  const nodeTypes = useMemo(() => [...new Set(shaped.nodes.map((n) => n.type))].sort(), [shaped.nodes]);
  const order = useMemo(() => [...shaped.nodes].sort((a, b) => b.degree - a.degree || a.id.localeCompare(b.id)), [shaped.nodes]);
  const sel = selected ? byId.get(selected) : undefined;
  const tabStop = focusId && byId.has(focusId) ? focusId : (sel?.id ?? order[0]?.id ?? null);

  const parallel = useMemo(() => {
    const seen = new Map<string, number>();
    return new Map(
      shaped.edges.map((e) => {
        const k = e.source < e.target ? `${e.source}|${e.target}` : `${e.target}|${e.source}`;
        const i = seen.get(k) ?? 0;
        seen.set(k, i + 1);
        return [e.id, i] as const;
      }),
    );
  }, [shaped.edges]);

  const moveFocus = (from: string, delta: number) => {
    const i = order.findIndex((n) => n.id === from);
    const next = order[(i + delta + order.length) % order.length];
    if (next) {
      setFocusId(next.id);
      nodeRefs.current.get(next.id)?.focus();
    }
  };

  const onNodeKey = (e: KeyboardEvent, id: string) => {
    if (e.key === 'ArrowRight' || e.key === 'ArrowDown') {
      e.preventDefault();
      moveFocus(id, 1);
    } else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') {
      e.preventDefault();
      moveFocus(id, -1);
    } else if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      setSelected(id);
    }
  };

  const onContainerKey = (e: KeyboardEvent) => {
    if ((e.target as HTMLElement).closest('input,select,textarea')) return;
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === '+' || e.key === '=') setZoom((z) => Math.min(3, z * 1.25));
    else if (e.key === '-') setZoom((z) => Math.max(0.5, z / 1.25));
    else if (e.key === 'f') setZoom(1);
    else if (e.key === 't') setAsList((v) => !v);
  };

  const vw = VIEW_W / zoom;
  const vh = VIEW_H / zoom;
  const cx = sel ? Math.min(Math.max(sel.x, vw / 2), VIEW_W - vw / 2) : VIEW_W / 2;
  const cy = sel ? Math.min(Math.max(sel.y, vh / 2), VIEW_H - vh / 2) : VIEW_H / 2;
  const viewBox = zoom === 1 ? `0 0 ${VIEW_W} ${VIEW_H}` : `${cx - vw / 2} ${cy - vh / 2} ${vw} ${vh}`;

  const incident = sel ? shaped.edges.filter((e) => e.source === sel.id || e.target === sel.id) : [];

  return (
    // The container handles the graph shortcuts (+, -, f, t) for whatever is focused inside it.
    // eslint-disable-next-line jsx-a11y/no-static-element-interactions
    <div onKeyDown={onContainerKey} data-testid="graph-view">
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center', marginBottom: 6 }}>
        {full ? (
          <>
            <label className="small">
              Layout{' '}
              <select className="field" value={layoutName} onChange={(e) => setLayoutName(e.target.value as LayoutName)}>
                <option value="force">Force</option>
                <option value="radial">Radial from focus</option>
                <option value="hierarchy">Hierarchy from focus</option>
              </select>
            </label>
            <fieldset style={{ border: 0, padding: 0, margin: 0, display: 'flex', gap: 10, flexWrap: 'wrap' }}>
              <legend className="visually-hidden">Link types shown</legend>
              {allEdgeTypes.map((t) => (
                <label key={t} className="small" style={{ display: 'inline-flex', gap: 4, alignItems: 'center' }}>
                  <input
                    type="checkbox"
                    checked={!hiddenTypes.has(t)}
                    onChange={() =>
                      setHiddenTypes((h) => {
                        const n = new Set(h);
                        if (n.has(t)) n.delete(t);
                        else n.add(t);
                        return n;
                      })
                    }
                  />
                  {edgeStyle(t).label}
                </label>
              ))}
            </fieldset>
          </>
        ) : null}
        <span style={{ flex: 1 }} />
        <span className="small muted">
          {shaped.nodes.length} nodes, {shaped.edges.length} links
        </span>
        <button type="button" className="btn" onClick={() => setZoom((z) => Math.max(0.5, z / 1.25))} aria-label="Zoom out">
          -
        </button>
        <button type="button" className="btn" onClick={() => setZoom((z) => Math.min(3, z * 1.25))} aria-label="Zoom in">
          +
        </button>
        <button type="button" className="btn" onClick={() => setZoom(1)}>
          Fit
        </button>
        <button type="button" className="btn" aria-pressed={asList} onClick={() => setAsList((v) => !v)}>
          List
        </button>
      </div>

      {shaped.droppedNoEvidence > 0 || shaped.droppedMissingNode > 0 ? (
        <p className="small muted" role="note">
          {shaped.droppedNoEvidence > 0 ? `${shaped.droppedNoEvidence} ${shaped.droppedNoEvidence === 1 ? 'link has' : 'links have'} no evidence and ${shaped.droppedNoEvidence === 1 ? 'is' : 'are'} not drawn. ` : ''}
          {shaped.droppedMissingNode > 0 ? `${shaped.droppedMissingNode} links name a node that was not returned. ` : ''}
        </p>
      ) : null}

      {asList ? (
        <GraphLists shaped={shaped} spec={spec} />
      ) : (
        <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'flex-start' }}>
          <div style={{ flex: '1 1 460px', minWidth: 0 }}>
            <svg
              viewBox={viewBox}
              role="group"
              aria-label={`Link graph. ${spec.a11y.summary} Use arrow keys to move between nodes, Enter to select, plus and minus to zoom, t for the list.`}
              style={{ width: '100%', height: full ? 560 : 340, border: '1px solid var(--hairline)', background: 'var(--paper)' }}
            >
              <g>
                {shaped.edges.map((e) => {
                  const a = byId.get(e.source);
                  const b = byId.get(e.target);
                  if (!a || !b) return null;
                  const st = edgeStyle(e.type);
                  const wMax = Math.max(1, ...shaped.edges.map((x) => x.weight ?? 0));
                  const w = e.weight ? 1.2 + (e.weight / wMax) * 3.5 : 1.4;
                  return (
                    <path
                      key={e.id}
                      d={edgePath(a, b, parallel.get(e.id) ?? 0)}
                      fill="none"
                      stroke={e.onPath ? 'var(--accent)' : 'var(--muted)'}
                      strokeWidth={e.onPath ? Math.max(w, 3.5) : w}
                      strokeDasharray={st.dash || undefined}
                      opacity={sel && e.source !== sel.id && e.target !== sel.id ? 0.55 : 1}
                    />
                  );
                })}
              </g>
              <g>
                {shaped.nodes.map((n) => {
                  const st = nodeStyle(n.type);
                  return (
                    <g
                      key={n.id}
                      ref={(el) => {
                        if (el) nodeRefs.current.set(n.id, el);
                        else nodeRefs.current.delete(n.id);
                      }}
                      role="button"
                      tabIndex={n.id === tabStop ? 0 : -1}
                      aria-pressed={n.id === selected}
                      aria-label={`${st.label} ${n.label}, ${n.degree} links${n.focus ? ', focus of this view' : ''}`}
                      onClick={() => setSelected(n.id)}
                      onFocus={() => setFocusId(n.id)}
                      onKeyDown={(e) => onNodeKey(e, n.id)}
                      style={{ cursor: 'pointer' }}
                      data-node={n.id}
                    >
                      <NodeShape n={n} selected={n.id === selected} />
                      <text
                        x={n.x}
                        y={n.y + radius(n) + 14}
                        textAnchor="middle"
                        fontSize="12.5"
                        fill="var(--ink)"
                        stroke="var(--paper)"
                        strokeWidth="3"
                        paintOrder="stroke"
                        fontFamily="var(--font-mono)"
                      >
                        {n.label}
                      </text>
                    </g>
                  );
                })}
              </g>
            </svg>
            <Legend nodeTypes={nodeTypes} edgeTypes={allEdgeTypes} idPrefix={uid} />
          </div>
          <aside aria-label="Selection" style={{ flex: '0 1 250px', minWidth: 210 }} className="panel">
            <div className="panel-h">
              <h3>Selection</h3>
            </div>
            <div className="panel-b small">
              {sel ? (
                <>
                  <p style={{ marginBottom: 4 }}>
                    <strong className="mono">{sel.label}</strong>
                    <br />
                    {nodeStyle(sel.type).label}, {sel.degree} links
                    {sel.cluster ? `, group ${sel.cluster}` : ''}
                  </p>
                  <ul style={{ paddingLeft: 16, margin: '0 0 8px' }}>
                    {incident.map((e) => {
                      const other = byId.get(e.source === sel.id ? e.target : e.source);
                      return (
                        <li key={e.id}>
                          {edgeStyle(e.type).label} with <span className="mono">{other?.label}</span>
                          {e.weight !== null ? <>, {formatValue(spec.body.edgeWeight === undefined ? 'number' : 'currency', e.weight)}</> : null}
                          {e.evidence ? <EvidenceChip meta={ev.meta(e.evidence)} onOpen={ev.open} /> : null}
                        </li>
                      );
                    })}
                  </ul>
                  {onExpand ? (
                    <>
                      <button
                        type="button"
                        className="btn"
                        aria-disabled={expand.state === 'busy'}
                        aria-describedby={`${uid}-why`}
                        onClick={() => {
                          if (expand.state === 'busy') return;
                          setExpand({ state: 'busy', message: `Looking up the links of ${sel.label}.` });
                          onExpand(sel.id).then(
                            (more) => {
                              const n = more.edgeRows.length;
                              setAdded((a) => ({ nodeRows: [...a.nodeRows, ...more.nodeRows], edgeRows: [...a.edgeRows, ...more.edgeRows] }));
                              setExpand({ state: 'idle', message: `${sel.label} has ${n} ${n === 1 ? 'link' : 'links'} in the data. New ones are drawn.` });
                            },
                            (e: unknown) => setExpand({ state: 'error', message: e instanceof Error ? e.message : 'The lookup failed.' }),
                          );
                        }}
                      >
                        Expand links
                      </button>
                      <p id={`${uid}-why`} className="muted" style={{ marginTop: 6 }} role={expand.state === 'error' ? 'alert' : 'status'}>
                        {expand.message || 'Runs a read-only query for this node and adds what it finds.'}
                      </p>
                    </>
                  ) : (
                    <>
                      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                        {['Counterparties', 'Devices', 'Addresses'].map((l) => (
                          <button key={l} type="button" className="btn" aria-disabled="true" aria-describedby={`${uid}-why`}>
                            Expand {l.toLowerCase()}
                          </button>
                        ))}
                      </div>
                      <p id={`${uid}-why`} className="muted" style={{ marginTop: 6 }}>
                        Expanding needs the graph traversal API, which is not connected in this build.
                      </p>
                    </>
                  )}
                </>
              ) : (
                <p className="muted">Select a node to see its links and evidence.</p>
              )}
            </div>
          </aside>
        </div>
      )}
    </div>
  );
}

function Legend({ nodeTypes, edgeTypes, idPrefix }: { nodeTypes: string[]; edgeTypes: string[]; idPrefix: string }) {
  return (
    <div className="small" style={{ display: 'flex', flexWrap: 'wrap', gap: '4px 18px', marginTop: 6 }} id={`${idPrefix}-legend`}>
      <span className="muted">Nodes:</span>
      {nodeTypes.map((t) => {
        const s = nodeStyle(t);
        const fake: GNode = { id: t, label: '', type: t, cluster: null, degree: 0, x: 12, y: 12, focus: false };
        return (
          <span key={t} style={{ display: 'inline-flex', gap: 4, alignItems: 'center' }}>
            <svg width="22" height="24" viewBox="0 0 24 24" aria-hidden="true">
              <NodeShape n={fake} selected={false} />
            </svg>
            {s.label}
          </span>
        );
      })}
      <span className="muted">Links:</span>
      {edgeTypes.map((t) => {
        const s = edgeStyle(t);
        return (
          <span key={t} style={{ display: 'inline-flex', gap: 4, alignItems: 'center' }}>
            <svg width="34" height="10" viewBox="0 0 34 10" aria-hidden="true">
              <line x1="1" y1="5" x2="33" y2="5" stroke="var(--ink)" strokeWidth="2" strokeDasharray={s.dash || undefined} />
            </svg>
            {s.label} ({s.note})
          </span>
        );
      })}
    </div>
  );
}

function GraphLists({ shaped, spec }: { shaped: ReturnType<typeof shapeGraph>; spec: GraphSpec }) {
  const label = (id: string) => shaped.nodes.find((n) => n.id === id)?.label ?? id;
  return (
    <div>
      <h3 className="small">Nodes</h3>
      <PlainTable
        label={`Nodes. ${spec.a11y.summary}`}
        columns={['Node', 'Type', 'Links', 'Group']}
        rows={shaped.nodes.map((n) => [n.label, nodeStyle(n.type).label, String(n.degree), n.cluster ?? ''])}
      />
      <h3 className="small" style={{ marginTop: 10 }}>
        Links
      </h3>
      <PlainTable
        label="Links"
        columns={['From', 'To', 'Type', 'Weight', 'Evidence']}
        rows={shaped.edges.map((e) => [label(e.source), label(e.target), edgeStyle(e.type).label, e.weight === null ? '' : formatValue('currency', e.weight), e.evidence ?? ''])}
      />
      {shaped.paths.length > 0 ? (
        <>
          <h3 className="small" style={{ marginTop: 10 }}>
            Highlighted paths
          </h3>
          <ul>
            {shaped.paths.map((p, i) => (
              <li key={i}>
                {p.label}: {p.nodes.map(label).join(' to ')}
              </li>
            ))}
          </ul>
        </>
      ) : null}
    </div>
  );
}
