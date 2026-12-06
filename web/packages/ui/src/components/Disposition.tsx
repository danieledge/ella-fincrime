import { Glyph, type GlyphName } from './Glyph';

export type Disposition =
  | 'ESCALATE'
  | 'SAR_CONSIDERATION'
  | 'REQUEST_INFORMATION'
  | 'INSUFFICIENT_EVIDENCE'
  | 'CLOSE_FALSE_POSITIVE'
  | 'NOT_SURE';

export const DISPOSITION_ORDER: Disposition[] = [
  'ESCALATE',
  'CLOSE_FALSE_POSITIVE',
  'REQUEST_INFORMATION',
  'SAR_CONSIDERATION',
  'INSUFFICIENT_EVIDENCE',
  'NOT_SURE',
];

const META: Record<Disposition, { label: string; glyph: GlyphName }> = {
  ESCALATE: { label: 'Escalate', glyph: 'up' },
  SAR_CONSIDERATION: { label: 'SAR consideration', glyph: 'diamond' },
  REQUEST_INFORMATION: { label: 'Request information', glyph: 'ring' },
  INSUFFICIENT_EVIDENCE: { label: 'Insufficient evidence', glyph: 'dotted' },
  CLOSE_FALSE_POSITIVE: { label: 'Recommend close', glyph: 'down' },
  NOT_SURE: { label: 'Not sure yet', glyph: 'dash' },
};

export function dispositionLabel(d: string): string {
  return (META as Record<string, { label: string }>)[d]?.label ?? d;
}

/** Neutral tag: label plus glyph. No colour carries the disposition. */
export function DispositionTag({ value }: { value: string }) {
  const m = (META as Record<string, { label: string; glyph: GlyphName }>)[value];
  return (
    <span className="tag" data-disposition={value}>
      <Glyph name={m?.glyph ?? 'dash'} />
      {m?.label ?? value}
    </span>
  );
}
