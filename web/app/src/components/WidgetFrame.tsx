import { useId, useState } from 'react';
import { Link } from '@tanstack/react-router';
import { PinToInvestigation } from './PinToInvestigation';
import { EvidenceChip, Glyph, Overlay } from '@ella/ui';
import { SpecView, resolveSpec, specHandles, useEvidence } from '@ella/view-registry';

export interface Provenance {
  queries: { handle?: string | null; language?: string; text: string }[];
}

/**
 * One widget on the stage or in the chat: title, the controls (Query, Pin, Explorer, Expand) and the view.
 * The view itself is drawn by the registry from a validated spec.
 */
export function WidgetFrame({
  raw,
  pinned,
  onPin,
  provenance,
  headingLevel = 3,
  hidePin = false,
}: {
  raw: unknown;
  pinned: boolean;
  onPin: () => void;
  provenance?: Provenance;
  headingLevel?: 2 | 3;
  hidePin?: boolean;
}) {
  const id = useId();
  const ev = useEvidence();
  const [showQuery, setShowQuery] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const res = resolveSpec(raw);
  const spec = res.spec;
  const title = spec?.title ?? 'View not available';
  const handles = spec ? specHandles(spec) : [];
  const queries = (provenance?.queries ?? []).filter((q) => !q.handle || handles.includes(q.handle));
  const H = headingLevel === 2 ? 'h2' : 'h3';

  return (
    <section className="widget panel" aria-labelledby={`${id}-t`} data-widget-kind={spec?.kind ?? 'unusable'}>
      <header className="panel-h">
        <H id={`${id}-t`} style={{ textTransform: 'none', letterSpacing: 0, color: 'var(--ink)', fontSize: '0.95rem' }}>
          {title}
        </H>
        <div className="widget-controls" role="group" aria-label={`Controls for ${title}`}>
          <button type="button" className="btn btn-quiet" aria-expanded={showQuery} aria-controls={`${id}-q`} onClick={() => setShowQuery((v) => !v)}>
            Query
          </button>
          {hidePin ? null : (
            <button type="button" className="btn btn-quiet" aria-pressed={pinned} onClick={onPin}>
              <Glyph name={pinned ? 'square' : 'ring'} /> {pinned ? 'Pinned' : 'Pin'}
            </button>
          )}
          {handles[0] ? (
            <Link className="btn btn-quiet" to="/explore" search={{ handle: handles[0] }}>
              Explorer
            </Link>
          ) : null}
          <button type="button" className="btn btn-quiet" onClick={() => setExpanded(true)}>
            Expand
          </button>
          {hidePin || !spec ? null : <PinToInvestigation pin={{ kind: 'widget', spec: raw as Record<string, unknown>, title }} label="To investigation" />}
        </div>
      </header>
      <div className="panel-b">
        {showQuery ? (
          <div id={`${id}-q`} className="notice" style={{ marginTop: 0 }}>
            <strong>Read-only query</strong>
            {queries.length > 0 ? (
              queries.map((q, i) => (
                <pre key={i} className="mono small" style={{ whiteSpace: 'pre-wrap', margin: '4px 0 0' }}>
                  {q.text}
                </pre>
              ))
            ) : (
              <p className="small" style={{ margin: '4px 0 0' }}>
                The server did not send the query text for this view.
              </p>
            )}
            <p className="small muted" style={{ margin: '4px 0 0' }}>
              Handle{handles.length > 1 ? 's' : ''}: <span className="mono">{handles.join(', ') || 'none'}</span>
              {spec?.provenance?.engine ? `. Engine: ${spec.provenance.engine}` : ''}
              {spec?.provenance?.node ? `. Step: ${spec.provenance.node}` : ''}
            </p>
          </div>
        ) : null}
        <SpecView raw={raw} />
        {spec?.evidence && spec.evidence.length > 0 ? (
          <div className="small" style={{ marginTop: 6 }}>
            <span className="muted">Evidence:</span> {spec.evidence.map((e) => <EvidenceChip key={e} meta={ev.meta(e)} onOpen={ev.open} />)}
          </div>
        ) : null}
      </div>
      <Overlay title={title} isOpen={expanded} onClose={() => setExpanded(false)}>
        <div style={{ minWidth: 'min(820px, 88vw)' }}>
          <SpecView raw={raw} />
        </div>
      </Overlay>
    </section>
  );
}
