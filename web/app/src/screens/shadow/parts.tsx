import type { ReleaseState } from '@ella/api-client';
import { Glyph, type GlyphName } from '@ella/ui';

const WORD: Record<ReleaseState, string> = { draft: 'Draft', shadow: 'In shadow', live: 'Live', retired: 'Retired' };
const GLYPH: Record<ReleaseState, GlyphName> = { draft: 'dotted', shadow: 'ring', live: 'check', retired: 'dash' };

/** State as a word and a shape together, so colour is never the only signal. */
export function ReleaseTag({ state, skipped }: { state: ReleaseState; skipped?: boolean }) {
  return (
    <span className="tag" data-state={state} data-testid="release-state">
      <Glyph name={GLYPH[state]} />
      {WORD[state]}
      {skipped ? ', no shadow period' : ''}
    </span>
  );
}

export const pct = (x: number | null | undefined, digits = 2) => (x == null ? 'n/a' : `${(x * 100).toFixed(digits)}%`);
export const ratio = (x: number | null | undefined) => (x == null ? 'n/a' : `${x.toFixed(2)} times`);
export const day = (iso?: string | null) => (iso ? iso.slice(0, 10) : 'not yet');
