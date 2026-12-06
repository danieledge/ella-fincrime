import type { HandleRows } from '@ella/view-registry';
import type { components } from './generated/schema';

type Page = components['schemas']['HandleRowsPage'];

/**
 * GET /handles/{id}/rows returns `{handle, view, offset, limit, row_count, columns, rows}` where
 * columns are `{name, role, type, surrogate}` and rows are objects keyed by column name.
 * `row_count` is the size of the whole result, not of this page.
 */
export function parsePage(raw: unknown): Page {
  if (typeof raw !== 'object' || raw === null) throw new Error('rows response is not an object');
  const o = raw as Partial<Page>;
  if (!Array.isArray(o.rows) || !Array.isArray(o.columns) || typeof o.row_count !== 'number') {
    throw new Error('rows response does not have the documented shape');
  }
  return o as Page;
}

/** Joins pages (in order) into one HandleRows. */
export function toHandleRows(handle: string, pages: Page[]): HandleRows {
  const first = pages[0];
  if (!first) throw new Error('rows response has no pages');
  const rows = pages.flatMap((p) => p.rows);
  return {
    handle,
    columns: first.columns.map((c) => ({ field: c.name, type: c.type, role: c.role })),
    rows,
    rowCount: first.row_count,
    truncated: rows.length < first.row_count,
  };
}
