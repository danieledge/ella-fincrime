import type { LayoutMode } from '../state/ask';

/** Columns (of 12) a widget wants when the layout is automatic. */
const WIDE = new Set(['stat-tiles', 'table']);

/**
 * Grid spans for the stage. Auto: figures rows and tables take the full width, charts sit two to a row,
 * and a chart left alone at the end of a row grows to fill it so there is no hole.
 */
export function stageSpans(kinds: string[], mode: LayoutMode): number[] {
  if (mode === 'single') return kinds.map(() => 12);
  if (mode === 'double') return kinds.map((k) => (WIDE.has(k) ? 12 : 6));
  const spans = kinds.map((k) => (WIDE.has(k) ? 12 : 6));
  let used = 0;
  let lastHalf = -1;
  spans.forEach((s, i) => {
    if (s === 12) {
      if (used === 6 && lastHalf >= 0) spans[lastHalf] = 12; // close the open row
      used = 0;
      lastHalf = -1;
    } else if (used === 0) {
      used = 6;
      lastHalf = i;
    } else {
      used = 0;
      lastHalf = -1;
    }
  });
  if (used === 6 && lastHalf >= 0) spans[lastHalf] = 12;
  return spans;
}
