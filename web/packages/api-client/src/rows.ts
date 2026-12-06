import type { HandleRows } from '@ella/view-registry';

type Raw = Record<string, unknown>;

/**
 * Accept the shapes a rows endpoint plausibly returns and turn them into HandleRows.
 * Rows may be objects or arrays aligned with `columns`. Columns may be names or {field|name, type}.
 */
export function parseRows(handle: string, raw: unknown): HandleRows {
  if (typeof raw !== 'object' || raw === null) throw new Error('rows response is not an object');
  const o = raw as Raw;
  const rowsIn = Array.isArray(o.rows) ? (o.rows as unknown[]) : Array.isArray(raw) ? (raw as unknown[]) : null;
  if (!rowsIn) throw new Error('rows response has no rows array');
  let columns: { field: string; type?: string }[] = [];
  if (Array.isArray(o.columns)) {
    columns = (o.columns as unknown[]).map((c) => {
      if (typeof c === 'string') return { field: c };
      const r = c as Raw;
      return { field: String(r.field ?? r.name ?? ''), type: typeof r.type === 'string' ? r.type : undefined };
    });
  }
  const rows = rowsIn.map((r) => {
    if (Array.isArray(r)) {
      const out: Raw = {};
      r.forEach((v, i) => {
        const f = columns[i]?.field ?? `col_${i}`;
        out[f] = v;
      });
      return out;
    }
    return r as Raw;
  });
  if (columns.length === 0 && rows[0]) columns = Object.keys(rows[0]).map((field) => ({ field }));
  const count = o.rowCount ?? o.row_count ?? o.total;
  return {
    handle,
    columns,
    rows,
    rowCount: typeof count === 'number' ? count : rows.length,
    truncated: Boolean(o.truncated),
  };
}
