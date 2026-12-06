import { describe, expect, it } from 'vitest';
import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expectNoViolations } from '../../test-a11y';
import { renderApp } from './test-utils';

async function openTriage() {
  const r = renderApp('/alerts/ALT-0001');
  await userEvent.click(await screen.findByRole('button', { name: 'Run the assistant' }));
  await screen.findByRole('tablist', { name: 'Evidence views' });
  return r;
}

async function reveal() {
  await userEvent.click(screen.getByRole('radio', { name: /Recommend close/ }));
  await userEvent.type(screen.getByLabelText('Reason, one line'), 'Looks like payroll');
  await userEvent.click(screen.getByRole('button', { name: /Record my view and show the assistant view/ }));
  return screen.findByRole('region', { name: 'Assistant recommendation' });
}

describe('Triage evidence tabs', () => {
  it('has the five tabs, and Documents says it is not connected', async () => {
    await openTriage();
    const tabs = screen.getAllByRole('tab').map((t) => t.textContent);
    expect(tabs).toEqual(expect.arrayContaining(['Flows', 'Timeline', 'Network', 'Records', 'Documents']));
    await userEvent.click(screen.getByRole('tab', { name: 'Documents' }));
    expect(await screen.findByText(/Not connected/)).toBeInTheDocument();
  });

  it('switches tab with f, t and g', async () => {
    await openTriage();
    await userEvent.keyboard('t');
    await waitFor(() => expect(screen.getByRole('tab', { name: 'Timeline' })).toHaveAttribute('aria-selected', 'true'));
    await userEvent.keyboard('g');
    await waitFor(() => expect(screen.getByRole('tab', { name: 'Network' })).toHaveAttribute('aria-selected', 'true'));
    await userEvent.keyboard('f');
    await waitFor(() => expect(screen.getByRole('tab', { name: 'Flows' })).toHaveAttribute('aria-selected', 'true'));
  });
});

describe('Recommendation panel', () => {
  it('puts gaps and checks before the disposition, and shows the run line', async () => {
    await openTriage();
    const rec = await reveal();
    await within(rec).findByText(/Version/);
    const text = rec.textContent ?? '';
    expect(text.indexOf('Gaps')).toBeLessThan(text.indexOf('Human checks'));
    expect(text.indexOf('Human checks')).toBeLessThan(text.indexOf('Suggested disposition'));
    expect(within(rec).getByText(/Not calibrated/)).toBeInTheDocument();
    expect(within(rec).getByTestId('run-line')).toHaveTextContent(/prompt/);
  });

  it('opens the reasoning trace', async () => {
    await openTriage();
    const rec = await reveal();
    await userEvent.click(await within(rec).findByRole('button', { name: /Why\?/ }));
    expect(await screen.findByRole('table', { name: 'Citation checker result per claim' })).toBeInTheDocument();
  });

  it('shows a challenge beside the original and replays', async () => {
    await openTriage();
    const rec = await reveal();
    await userEvent.click(await within(rec).findByRole('button', { name: 'Challenge this' }));
    const res = await screen.findByTestId('challenge-result');
    expect(within(res).getByRole('region', { name: 'Original reading' })).toBeInTheDocument();
    expect(within(res).getByRole('region', { name: /Challenge/ })).toBeInTheDocument();
    await userEvent.keyboard('{Escape}');
    await userEvent.click(within(rec).getByRole('button', { name: 'Replay' }));
    expect(await within(rec).findByTestId('replay-result')).toHaveTextContent(/matches/);
  });

  it('has no axe violations with the panel open', async () => {
    const { container } = await openTriage();
    await reveal();
    await screen.findByTestId('run-line');
    await expectNoViolations(container);
  });
});

describe('Promote and investigations', () => {
  it('promotes an alert and lands on the board with pinned items', async () => {
    await openTriage();
    await userEvent.click(screen.getByRole('button', { name: 'Promote to investigation' }));
    expect(await screen.findByRole('heading', { name: 'Investigations' })).toBeInTheDocument();
    expect(await screen.findByRole('list', { name: 'Pinned items, in order' })).toBeInTheDocument();
  });

  it('adds a note in human ink with initials, and exports with a draft header', async () => {
    await openTriage();
    await userEvent.click(screen.getByRole('button', { name: 'Promote to investigation' }));
    await screen.findByRole('list', { name: 'Pinned items, in order' });
    await userEvent.click(screen.getByRole('tab', { name: 'Notebook' }));
    await userEvent.type(await screen.findByLabelText('Add a note to the notebook'), 'Check the second payee');
    await act(async () => userEvent.click(screen.getByRole('button', { name: 'Add note' })));
    expect((await screen.findByText('Check the second payee')).closest('[data-ink="human"]')).not.toBeNull();
    await userEvent.click(screen.getByRole('button', { name: /Prepare the draft/ }));
    expect(await screen.findByTestId('draft-header')).toHaveTextContent(/Draft, advisory/);
    expect(screen.getByText(/tipping-off check is a stub/)).toBeInTheDocument();
  });

  it('reorders items from the keyboard', async () => {
    await openTriage();
    await userEvent.click(screen.getByRole('button', { name: 'Promote to investigation' }));
    const list = await screen.findByRole('list', { name: 'Pinned items, in order' });
    const before = within(list).getAllByRole('listitem', { name: /^Item \d/ }).map((i) => i.getAttribute('aria-label'));
    expect(before.length).toBeGreaterThan(1);
    const first = within(list).getAllByRole('button', { name: 'Move down' })[0] as HTMLElement;
    first.focus();
    await userEvent.keyboard('{Enter}');
    await waitFor(() => {
      const after = within(screen.getByRole('list', { name: 'Pinned items, in order' })).getAllByRole('listitem', { name: /^Item \d/ });
      expect(after[1]?.textContent).toContain(before[0]?.replace(/^Item 1: /, '') ?? '?');
    });
  });

  it('has no axe violations on the board', async () => {
    const { container } = await openTriage();
    await userEvent.click(screen.getByRole('button', { name: 'Promote to investigation' }));
    await screen.findByRole('list', { name: 'Pinned items, in order' });
    await expectNoViolations(container);
  });
});

describe('Governance', () => {
  it('shows tables, marks what is not measured, and has no axe violations', async () => {
    const { container } = renderApp('/governance');
    expect(await screen.findByRole('table', { name: 'Not measured' })).toBeInTheDocument();
    expect(screen.getByRole('table', { name: 'Connector acknowledgements' })).toBeInTheDocument();
    expect(screen.getByRole('table', { name: 'Models in use' })).toBeInTheDocument();
    expect(screen.getByTestId('g-runs')).toBeInTheDocument();
    await expectNoViolations(container);
  });
});

describe('define_concept in chat', () => {
  it('offers a form, previews the count, and carries on with a personal draft', async () => {
    renderApp('/');
    await userEvent.type(await screen.findByRole('textbox', { name: /question/i }), 'Show wholesale customers');
    await userEvent.keyboard('{Control>}{Enter}{/Control}');
    const form = await screen.findByRole('form', { name: /Definition of wholesale/ });
    await userEvent.type(within(form).getByLabelText('Field'), 'segment_code');
    await userEvent.type(within(form).getByLabelText(/Values/), 'W1');
    await userEvent.click(within(form).getByRole('button', { name: 'Preview the count' }));
    expect(await within(form).findByTestId('concept-preview')).toHaveTextContent(/would select/);
    expect(within(form).getByText(/personal draft/)).toBeInTheDocument();
    await userEvent.click(within(form).getByRole('button', { name: /Use this definition/ }));
    expect(await screen.findByText(/personal draft definition/)).toBeInTheDocument();
  });
});
