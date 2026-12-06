import { describe, expect, it } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expectNoViolations } from '../../../test-a11y';
import { RowSourceProvider, type RowSource } from './context';
import { SpecView, resolveSpec } from './SpecView';
import type { HandleRows, Row } from './types';

const mkRows = (handle: string, rows: Row[]): HandleRows => ({
  handle,
  columns: Object.keys(rows[0] ?? {}).map((field) => ({ field })),
  rows,
  rowCount: rows.length,
});

function source(data: Record<string, Row[]>): RowSource {
  return {
    useRows(handles) {
      const rows: Record<string, HandleRows> = {};
      for (const h of handles) {
        const r = data[h];
        if (!r) return { status: 'error', message: `no ${h}` };
        rows[h] = mkRows(h, r);
      }
      return { status: 'ok', rows };
    },
  };
}

const env = { specVersion: '1.0', id: 'vs_test01', title: 'A title', a11y: { summary: 'A summary.' } };

function show(raw: unknown, data: Record<string, Row[]>) {
  return render(
    <RowSourceProvider source={source(data)}>
      <SpecView raw={raw} />
    </RowSourceProvider>,
  );
}

describe('SpecView', () => {
  const tableSpec = { ...env, kind: 'table', data: { handle: 'h_tx01' }, body: { columns: [{ field: 'who', label: 'Who' }, { field: 'amt', label: 'Amount', format: 'currency' }] } };
  const tableRows = { h_tx01: [{ who: 'PERSON_001', amt: 9800 }, { who: 'ORG_014', amt: 120 }] };

  it('renders a valid table from rows fetched by handle', () => {
    show(tableSpec, tableRows);
    const t = screen.getByRole('table', { name: 'A summary.' });
    expect(within(t).getByText('9,800.00')).toBeInTheDocument();
    expect(within(t).getByText('PERSON_001')).toBeInTheDocument();
    expect(screen.queryByTestId('notice')).toBeNull();
  });

  it('degrades an invalid spec to a plain table with a visible notice', () => {
    show({ ...tableSpec, body: { columns: [{ field: 'who' }], script: 'alert(1)' } }, tableRows);
    expect(screen.getByTestId('notice')).toHaveTextContent(/not valid/i);
    expect(screen.getByRole('columnheader', { name: /amt/i })).toBeInTheDocument(); // all columns of the handle
  });

  it('degrades an unknown kind the same way when it names a handle', () => {
    show({ ...tableSpec, kind: 'pie' }, tableRows);
    expect(screen.getByTestId('notice')).toHaveTextContent(/not available in this version/i);
    expect(screen.getByText('ORG_014')).toBeInTheDocument();
  });

  it('shows only a notice when there is no handle to fall back on', () => {
    show({ kind: 'pie', title: 'x' }, {});
    expect(screen.getByTestId('notice')).toHaveTextContent(/no data/i);
    expect(screen.queryByRole('table')).toBeNull();
  });

  it('shows the server notice on a spec the server degraded itself', () => {
    show({ ...tableSpec, notice: 'The server could not draw the chart.' }, tableRows);
    expect(screen.getByTestId('notice')).toHaveTextContent('The server could not draw the chart.');
  });

  it('reports rows that cannot be loaded', () => {
    show(tableSpec, {});
    expect(screen.getByRole('alert')).toHaveTextContent(/could not be loaded/i);
  });

  it('never puts spec text into the page as markup', () => {
    // A title with markup fails validation, so it is replaced; and row values are text nodes.
    show(tableSpec, { h_tx01: [{ who: '<img src=x onerror=alert(1)>', amt: 1 }] });
    expect(document.querySelector('img')).toBeNull();
    expect(screen.getByText('<img src=x onerror=alert(1)>')).toBeInTheDocument();
  });

  it('sorts when a column header is pressed', async () => {
    show(tableSpec, tableRows);
    await userEvent.click(screen.getByRole('button', { name: /Amount/ }));
    const cells = screen.getAllByRole('row').slice(1).map((r) => r.textContent);
    expect(cells[0]).toContain('120.00');
  });

  it('renders stat tiles with the comparison in words', () => {
    const spec = {
      ...env,
      kind: 'stat-tiles',
      body: { tiles: [{ label: 'Credits', handle: 'h_aaaa', field: 'c', format: 'currency', compareTo: { handle: 'h_bbbb', field: 'c', label: 'before' } }] },
    };
    show(spec, { h_aaaa: [{ c: 200 }], h_bbbb: [{ c: 100 }] });
    expect(screen.getByText('200.00')).toBeInTheDocument();
    expect(screen.getByText(/up 100% against before/)).toBeInTheDocument();
  });

  it('renders a comparison with differences marked in words', () => {
    const spec = { ...env, kind: 'comparison', data: { left: 'h_left', right: 'h_rght' }, body: { leftLabel: 'Left one', rightLabel: 'Right one', attributes: [{ field: 'a', label: 'Attr' }, { field: 'b', label: 'Same' }] } };
    show(spec, { h_left: [{ a: 'x', b: 'k' }], h_rght: [{ a: 'y', b: 'k' }] });
    expect(screen.getByText('differs')).toBeInTheDocument();
    expect(screen.getByText('same')).toBeInTheDocument();
  });

  it('draws charts with a table twin when the chart cannot be laid out', async () => {
    const spec = { ...env, kind: 'sankey', data: { handle: 'h_flow' }, body: { source: 's', target: 't', value: 'v' } };
    show(spec, { h_flow: [{ s: 'A', t: 'B', v: 10 }] });
    expect(await screen.findByRole('img', { name: /Flow chart/ })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Show as table' }));
    const t = screen.getByRole('table');
    expect(within(t).getByText('A')).toBeInTheDocument();
    expect(within(t).getByText('100%')).toBeInTheDocument();
  });

  it('has no accessibility violations for table, tiles, comparison and a chart', async () => {
    const specs: { spec: object; data: Record<string, Row[]> }[] = [
      { spec: tableSpec, data: tableRows },
      { spec: { ...env, kind: 'stat-tiles', body: { tiles: [{ label: 'L', handle: 'h_aaaa', field: 'c' }] } }, data: { h_aaaa: [{ c: 1 }] } },
      { spec: { ...env, kind: 'comparison', data: { left: 'h_left', right: 'h_rght' }, body: { attributes: [{ field: 'a' }] } }, data: { h_left: [{ a: 1 }], h_rght: [{ a: 2 }] } },
      { spec: { ...env, kind: 'timeseries', data: { handle: 'h_tsr1' }, body: { x: 'd', series: [{ field: 'v' }] } }, data: { h_tsr1: [{ d: '2026-03-01', v: 1 }] } },
    ];
    for (const s of specs) {
      const { container, unmount } = show(s.spec, s.data);
      await expectNoViolations(container);
      unmount();
    }
  });
});

describe('resolveSpec', () => {
  it('returns the spec untouched when valid', () => {
    const r = resolveSpec({ ...env, kind: 'table', data: { handle: 'h_aaaa' }, body: { columns: [{ field: 'a' }] } });
    expect(r.spec?.kind).toBe('table');
    expect(r.degraded).toBeNull();
  });
});
