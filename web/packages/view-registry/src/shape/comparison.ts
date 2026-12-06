import { formatValue, humanise } from '../format';
import type { ComparisonSpec, Row } from '../types';

export interface ComparisonRow {
  label: string;
  left: string;
  right: string;
  differs: boolean;
}

export interface ComparisonGroup {
  key: string | null;
  rows: ComparisonRow[];
}

/**
 * Align the two handles. With a keyField, rows are matched by that key and one group is made per key;
 * without one, the first row of each side is compared. A side with no row shows empty values.
 */
export function shapeComparison(spec: ComparisonSpec, left: Row[], right: Row[]): ComparisonGroup[] {
  const attrs = spec.body.attributes;
  const flag = spec.body.flagDifferences !== false;
  const build = (l: Row | undefined, r: Row | undefined): ComparisonRow[] =>
    attrs.map((a) => {
      const lv = formatValue(a.format, l?.[a.field]);
      const rv = formatValue(a.format, r?.[a.field]);
      return { label: a.label ?? humanise(a.field), left: lv, right: rv, differs: flag && lv !== rv };
    });
  const kf = spec.body.keyField;
  if (!kf) return [{ key: null, rows: build(left[0], right[0]) }];
  const keys: string[] = [];
  const seen = new Set<string>();
  for (const r of [...left, ...right]) {
    const k = String(r[kf] ?? '');
    if (!seen.has(k)) {
      seen.add(k);
      keys.push(k);
    }
  }
  return keys.map((k) => ({
    key: k,
    rows: build(
      left.find((r) => String(r[kf] ?? '') === k),
      right.find((r) => String(r[kf] ?? '') === k),
    ),
  }));
}
