import { formatValue, humanise, isNumericFormat, toNumber } from '../format';
import type { Format, Row, TableSpec } from '../types';

export interface ShapedColumn {
  field: string;
  label: string;
  format: Format | undefined;
  numeric: boolean;
}

export interface ShapedRow {
  key: string;
  cells: string[];
  tone?: 'notice' | 'warning';
  evidence: string[];
}

export interface ShapedTable {
  columns: ShapedColumn[];
  rows: ShapedRow[];
  total: number;
  shown: number;
  truncated: boolean;
}

const isEmpty = (v: unknown) => v === null || v === undefined || v === '';

/** Compare two cells. Empty values sort last in both directions, so the direction flip skips them. */
function compare(a: unknown, b: unknown, numeric: boolean, dir: 'asc' | 'desc'): number {
  if (isEmpty(a) || isEmpty(b)) return isEmpty(a) === isEmpty(b) ? 0 : isEmpty(a) ? 1 : -1;
  const d = numeric ? (toNumber(a) ?? 0) - (toNumber(b) ?? 0) : String(a).localeCompare(String(b), 'en-GB');
  return dir === 'desc' ? -d : d;
}

function matches(row: Row, h: NonNullable<TableSpec['body']['highlight']>[number]): boolean {
  const v = row[h.field];
  switch (h.op) {
    case 'eq':
      return v === h.value || String(v) === String(h.value);
    case 'gt': {
      const n = toNumber(v);
      const t = toNumber(h.value);
      return n !== null && t !== null && n > t;
    }
    case 'lt': {
      const n = toNumber(v);
      const t = toNumber(h.value);
      return n !== null && t !== null && n < t;
    }
  }
}

/** Apply the spec's columns, sort and highlight rules to fetched rows. Pure. */
export function shapeTable(
  spec: TableSpec,
  rows: Row[],
  override?: { sortField?: string; direction?: 'asc' | 'desc'; limit?: number },
): ShapedTable {
  const columns: ShapedColumn[] = spec.body.columns.map((c) => ({
    field: c.field,
    label: c.label ?? humanise(c.field),
    format: c.format,
    numeric: isNumericFormat(c.format),
  }));
  const sortField = override?.sortField ?? spec.body.sort?.field;
  const dir = override?.direction ?? spec.body.sort?.direction ?? 'asc';
  let ordered = rows.map((r, i) => ({ r, i }));
  if (sortField) {
    const col = columns.find((c) => c.field === sortField);
    const numeric = col?.numeric ?? false;
    ordered.sort((x, y) => {
      return compare(x.r[sortField], y.r[sortField], numeric, dir) || x.i - y.i; // stable
    });
  }
  const limit = override?.limit ?? spec.body.pageSize ?? 50;
  const total = ordered.length;
  ordered = ordered.slice(0, limit);
  const evField = spec.body.rowEvidenceField;
  return {
    columns,
    total,
    shown: ordered.length,
    truncated: total > ordered.length,
    rows: ordered.map(({ r, i }) => {
      let tone: ShapedRow['tone'];
      for (const h of spec.body.highlight ?? []) {
        if (matches(r, h)) {
          // A warning outranks a notice.
          if (h.tone === 'warning') tone = 'warning';
          else tone ??= 'notice';
        }
      }
      const ev = evField ? r[evField] : undefined;
      return {
        key: String(i),
        cells: columns.map((c) => formatValue(c.format, r[c.field])),
        tone,
        evidence: typeof ev === 'string' && ev ? [ev] : Array.isArray(ev) ? ev.map(String) : [],
      };
    }),
  };
}

/** Build the fallback table spec used when a spec is invalid or its kind is unknown. */
export function fallbackTableSpec(handle: string, title: string, fields: string[], notice: string): TableSpec {
  return {
    specVersion: '1.0',
    id: 'vs_fallback',
    kind: 'table',
    title,
    notice,
    data: { handle },
    a11y: { summary: `Plain table of handle ${handle}. The requested view could not be drawn.` },
    body: { columns: fields.map((f) => ({ field: f })) },
  };
}
