import { describe, expect, it } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expectNoViolations } from '../../../test-a11y';
import { GraphView } from './views/GraphView';
import { toGraphRows } from './shape/graph';
import type { GraphSpec } from './types';

const spec: GraphSpec = {
  specVersion: '1.0',
  id: 'vs_graph01',
  kind: 'graph',
  title: 'Network',
  a11y: { summary: 'Three entities.' },
  data: { nodes: 'h_nnnn', edges: 'h_eeee' },
  body: { focus: ['PERSON_001'], highlightPaths: [{ nodes: ['PERSON_001', 'ADDR_003', 'PERSON_007'], label: 'shared address' }] },
};
const nodes = [
  { id: 'PERSON_001', label: 'PERSON_001', type: 'person' },
  { id: 'PERSON_007', label: 'PERSON_007', type: 'person' },
  { id: 'ADDR_003', label: 'ADDR_003', type: 'address' },
  { id: 'ORG_014', label: 'ORG_014', type: 'org' },
];
const edges = [
  { source: 'PERSON_001', target: 'ADDR_003', type: 'shares_address', evidence_id: 'EV-aaaaaaaa' },
  { source: 'PERSON_007', target: 'ADDR_003', type: 'shares_address', evidence_id: 'EV-bbbbbbbb' },
  { source: 'ORG_014', target: 'PERSON_001', type: 'pays', evidence_id: 'EV-cccccccc' },
];

describe('GraphView', () => {
  it('makes every node a labelled button with one tab stop', () => {
    render(<GraphView spec={spec} nodeRows={nodes} edgeRows={edges} full />);
    const btns = screen.getAllByRole('button', { name: /links/ });
    expect(btns).toHaveLength(4);
    expect(btns.filter((b) => b.getAttribute('tabindex') === '0')).toHaveLength(1);
    expect(screen.getByRole('button', { name: /Person PERSON_001, 2 links, focus of this view/ })).toBeInTheDocument();
  });

  it('moves between nodes with the arrow keys and selects with Enter', async () => {
    render(<GraphView spec={spec} nodeRows={nodes} edgeRows={edges} full />);
    const start = screen.getByRole('button', { name: /PERSON_001/ });
    start.focus();
    await userEvent.keyboard('{ArrowRight}');
    const next = document.activeElement as HTMLElement;
    expect(next).not.toBe(start);
    expect(next.getAttribute('role')).toBe('button');
    await userEvent.keyboard('{Enter}');
    expect(next.getAttribute('aria-pressed')).toBe('true');
    const sel = screen.getByRole('complementary', { name: 'Selection' });
    expect(within(sel).getByText(/links/)).toBeInTheDocument();
  });

  it('shows the selection with its evidence chips', () => {
    render(<GraphView spec={spec} nodeRows={nodes} edgeRows={edges} full />);
    const sel = screen.getByRole('complementary', { name: 'Selection' });
    expect(within(sel).getAllByRole('button', { name: /^Evidence EV-/ }).length).toBeGreaterThan(0);
    expect(within(sel).getByText(/Shared address with/)).toBeInTheDocument();
  });

  it('keeps the expand controls visible but disabled when the API cannot expand', () => {
    render(<GraphView spec={spec} nodeRows={nodes} edgeRows={edges} full />);
    const b = screen.getByRole('button', { name: 'Expand counterparties' });
    expect(b).toHaveAttribute('aria-disabled', 'true');
    expect(b).toHaveAccessibleDescription(/not connected/);
  });

  it('offers the node, link and path lists as a table twin', async () => {
    render(<GraphView spec={spec} nodeRows={nodes} edgeRows={edges} full />);
    await userEvent.click(screen.getByRole('button', { name: 'List' }));
    expect(screen.getByRole('table', { name: /Nodes/ })).toBeInTheDocument();
    expect(screen.getByRole('table', { name: 'Links' })).toBeInTheDocument();
    expect(screen.getByText(/shared address: PERSON_001 to ADDR_003 to PERSON_007/)).toBeInTheDocument();
  });

  it('toggles the list with the t key while the graph has focus', async () => {
    render(<GraphView spec={spec} nodeRows={nodes} edgeRows={edges} full />);
    screen.getByRole('button', { name: /PERSON_001/ }).focus();
    await userEvent.keyboard('t');
    expect(screen.getByRole('table', { name: 'Links' })).toBeInTheDocument();
  });

  it('says how many links were left out for lack of evidence', () => {
    const noEv = [...edges, { source: 'ORG_014', target: 'PERSON_007', type: 'pays', evidence_id: '' }];
    render(<GraphView spec={spec} nodeRows={nodes} edgeRows={noEv} full />);
    expect(screen.getByRole('note')).toHaveTextContent('1 link has no evidence');
  });

  it('has no accessibility violations, in graph and list form', async () => {
    const { container } = render(<GraphView spec={spec} nodeRows={nodes} edgeRows={edges} full />);
    await expectNoViolations(container);
    await userEvent.click(screen.getByRole('button', { name: 'List' }));
    await expectNoViolations(container);
  });

  it('expands a selected node by asking the server and drawing only what is new', async () => {
    const calls: string[] = [];
    const onExpand = async (id: string) => {
      calls.push(id);
      return {
        nodeRows: [{ id: 'ORG_099', label: 'ORG_099', type: 'org' }],
        edgeRows: [
          { source: 'ORG_099', target: 'PERSON_001', type: 'pays' },
          { source: 'ORG_014', target: 'PERSON_001', type: 'pays' },
        ],
      };
    };
    const plain = edges.map(({ evidence_id: _e, ...r }) => r);
    render(<GraphView spec={spec} nodeRows={nodes} edgeRows={plain} full onExpand={onExpand} />);
    await userEvent.click(screen.getByRole('button', { name: /Person PERSON_001/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Expand links' }));
    expect(await screen.findByText(/PERSON_001 has 2 links in the data/)).toBeInTheDocument();
    expect(calls).toEqual(['PERSON_001']);
    expect(screen.getByText('5 nodes, 4 links')).toBeInTheDocument();
  });
});

describe('toGraphRows', () => {
  const col = (name: string, role: string) => ({ field: name, role });
  it('reads the server node and edge handles', () => {
    const r = toGraphRows(
      { handle: 'h_n', columns: [col('node_id', 'id')], rows: [{ node_id: 'ACCT_1', node_kind: 'acct', degree: 2 }, { node_id: 'MERCHANT_4', node_kind: 'merchant', degree: 1 }], rowCount: 2 },
      { handle: 'h_e', columns: [col('account_id', 'id'), col('counterparty_id', 'id'), col('n', 'measure')], rows: [{ account_id: 'ACCT_1', counterparty_id: 'MERCHANT_4', n: 3 }], rowCount: 1 },
    );
    expect(r.nodeRows.map((x) => [x.id, x.type])).toEqual([['ACCT_1', 'account'], ['MERCHANT_4', 'org']]);
    expect(r.edgeRows[0]).toMatchObject({ source: 'ACCT_1', target: 'MERCHANT_4' });
  });
  it('leaves rows that already have the graph columns alone', () => {
    const rows = [{ source: 'a', target: 'b', type: 'pays' }];
    expect(toGraphRows(undefined, { handle: 'h', columns: [], rows, rowCount: 1 }).edgeRows).toEqual(rows);
  });
});
