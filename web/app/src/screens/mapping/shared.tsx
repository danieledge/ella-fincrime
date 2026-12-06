import type { ReactNode } from 'react';
import type { Proposal } from '@ella/api-client';
import { Glyph } from '@ella/ui';

export const BAND_WORD = { high: 'high', medium: 'medium', low: 'low' } as const;

export const STATUS_WORD: Record<Proposal['status'], string> = {
  pending: 'Pending',
  accepted: 'Accepted',
  edited: 'Edited',
  rejected: 'Rejected',
};

export const STATUS_GLYPH: Record<Proposal['status'], 'dotted' | 'check' | 'diamond' | 'cross'> = {
  pending: 'dotted',
  accepted: 'check',
  edited: 'diamond',
  rejected: 'cross',
};

/** Number, word and shape together, so the band never rests on colour. */
export function Conf({ p }: { p: Pick<Proposal, 'confidence' | 'band'> }) {
  return (
    <span className="conf" data-band={p.band}>
      <span className="mono">{p.confidence.toFixed(2)}</span> {BAND_WORD[p.band]}
    </span>
  );
}

export function StatusTag({ status }: { status: Proposal['status'] }) {
  return (
    <span className="tag">
      <Glyph name={STATUS_GLYPH[status]} />
      {STATUS_WORD[status]}
    </span>
  );
}

export function Flags({ p }: { p: Pick<Proposal, 'needs_you' | 'critical'> }): ReactNode {
  return (
    <>
      {p.needs_you ? (
        <span className="tag" data-flag="needs-you">
          <Glyph name="diamond" />
          Needs you
        </span>
      ) : null}{' '}
      {p.critical ? (
        <span className="tag" title="Critical: a wrong mapping here changes what the assistant concludes. Never bulk accepted.">
          <Glyph name="lock" />
          Critical
        </span>
      ) : null}
    </>
  );
}
