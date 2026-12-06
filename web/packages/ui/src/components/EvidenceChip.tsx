import { Button, Tooltip, TooltipTrigger } from 'react-aria-components';
import { Glyph, type GlyphName } from './Glyph';

export type EvidenceKind = 'record' | 'query' | 'document' | 'path' | 'computation';
export type EvidenceState = 'verified' | 'weak' | 'stale' | 'restricted';

export interface EvidenceMeta {
  id: string;
  kind?: EvidenceKind;
  tool?: string;
  connector?: string;
  rowCount?: number;
  hash?: string;
  retrievedAt?: string;
  state?: EvidenceState;
  preview?: string;
}

const KIND_GLYPH: Record<EvidenceKind, GlyphName> = {
  record: 'record',
  query: 'query',
  document: 'doc',
  path: 'path',
  computation: 'calc',
};

/** The visible text is the whole id, so it appears word for word in the accessible name (WCAG 2.5.3). */
export function chipLabel(id: string): string {
  return id;
}

export function chipName(meta: EvidenceMeta): string {
  const parts = [`Evidence ${meta.id}`];
  if (meta.tool) parts.push(`${meta.kind ?? 'record'} from ${meta.tool}`);
  if (meta.retrievedAt) parts.push(`retrieved ${meta.retrievedAt}`);
  if (meta.state === 'weak') parts.push('weak support');
  if (meta.state === 'stale') parts.push('source changed since capture');
  if (meta.state === 'restricted') parts.push('access restricted');
  return parts.join(', ');
}

/** A chip is a button. Activating it opens the evidence drawer; hover and focus show where the item came from. */
export function EvidenceChip({
  meta,
  onOpen,
}: {
  meta: EvidenceMeta;
  onOpen?: (id: string) => void;
}) {
  const glyph: GlyphName =
    meta.state === 'stale' ? 'clock' : meta.state === 'restricted' ? 'lock' : KIND_GLYPH[meta.kind ?? 'record'];
  return (
    <TooltipTrigger delay={250} closeDelay={100}>
      <Button
        className="chip"
        data-state={meta.state ?? 'verified'}
        aria-label={chipName(meta)}
        onPress={() => onOpen?.(meta.id)}
      >
        <Glyph name={glyph} />
        {chipLabel(meta.id)}
      </Button>
      <Tooltip className="float popover" offset={6}>
        <strong className="mono">{meta.id}</strong>
        <dl style={{ margin: '4px 0 0', display: 'grid', gridTemplateColumns: 'auto 1fr', gap: '0 8px' }}>
          <dt className="muted">Source</dt>
          <dd style={{ margin: 0 }}>{meta.connector ?? 'not reported'}</dd>
          <dt className="muted">Query</dt>
          <dd style={{ margin: 0 }}>{meta.tool ?? 'not reported'}</dd>
          <dt className="muted">Rows</dt>
          <dd style={{ margin: 0 }}>{meta.rowCount ?? 'not reported'}</dd>
          <dt className="muted">Hash</dt>
          <dd style={{ margin: 0 }} className="mono">{meta.hash ? meta.hash.slice(0, 12) : 'not reported'}</dd>
        </dl>
        {meta.state === 'restricted' ? <div>Access restricted for your role. No preview.</div> : null}
        {meta.preview ? <div className="muted">{meta.preview}</div> : null}
      </Tooltip>
    </TooltipTrigger>
  );
}
