import { describe, expect, it } from 'vitest';
import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expectNoViolations } from '../../test-a11y';
import { renderApp } from './test-utils';

describe('Ask and explore', () => {
  it('answers with cited text, widgets, follow-up chips and the how-answered panel', async () => {
    renderApp('/');
    await userEvent.click(await screen.findByRole('button', { name: 'Show the flows through ACCT_A' }));
    const answer = await screen.findByRole('region', { name: 'Assistant answer' });
    expect(await within(answer).findAllByRole('button', { name: /^Evidence EV-/ })).not.toHaveLength(0);
    expect(within(answer).getByText('AI DRAFT')).toBeInTheDocument();
    expect(await screen.findByRole('region', { name: 'Flow of funds through ACCT_A, 1 to 14 March' })).toBeInTheDocument();
    expect(await screen.findByRole('group', { name: 'Follow-up questions' })).toBeInTheDocument();
    const how = screen.getByRole('complementary', { name: 'How this was answered' });
    expect(within(how).getByText(/SELECT counterparty_from/)).toBeInTheDocument();
    expect(within(how).getByText('Window is 1 to 14 March 2026, the alert window.')).toBeInTheDocument();
    expect(within(how).getByText(/Nothing was written to any source/)).toBeInTheDocument();
  });

  it('asks a follow-up when a chip is pressed', async () => {
    renderApp('/');
    await userEvent.click(await screen.findByRole('button', { name: 'Show the flows through ACCT_A' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Compare ACCT_A with its peer group' }, { timeout: 3000 }));
    expect(await screen.findAllByRole('article')).toHaveLength(2);
  });

  it('puts the question to the user when a term is ambiguous, then carries on', async () => {
    renderApp('/');
    await userEvent.click(await screen.findByRole('button', { name: 'Which customers are high-risk?' }));
    const group = await screen.findByRole('group', { name: /Which meaning of high-risk/ });
    await userEvent.click(within(group).getByRole('button', { name: /High-risk jurisdiction/ }));
    expect(await screen.findByText(/Using "High-risk jurisdiction"/)).toBeInTheDocument();
    expect(await screen.findByRole('region', { name: /Flow of funds/ })).toBeInTheDocument();
  });

  it('keeps a pinned widget on the stage across the next question', async () => {
    renderApp('/');
    await userEvent.click(await screen.findByRole('button', { name: /Adaptive stage/ }));
    await userEvent.click(await screen.findByRole('button', { name: 'Show the flows through ACCT_A' }));
    const frame = await screen.findByRole('region', { name: 'Daily credits and debits, ACCT_A' });
    await userEvent.click(within(frame).getByRole('button', { name: /Pin/ }));
    expect(within(frame).getByRole('button', { name: /Pinned/ })).toHaveAttribute('aria-pressed', 'true');
    await userEvent.click(await screen.findByRole('button', { name: 'Compare ACCT_A with its peer group' }, { timeout: 3000 }));
    expect(await screen.findByRole('region', { name: 'Monthly credits, same segment against all accounts' })).toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'Daily credits and debits, ACCT_A' })).toBeInTheDocument(); // still there
    expect(screen.queryByRole('region', { name: 'Flow of funds through ACCT_A, 1 to 14 March' })).toBeNull(); // not pinned, gone
  });

  it('shows the read-only query from a widget control', async () => {
    renderApp('/');
    await userEvent.click(await screen.findByRole('button', { name: 'Show the flows through ACCT_A' }));
    const frame = await screen.findByRole('region', { name: 'Flow of funds through ACCT_A, 1 to 14 March' });
    await userEvent.click(within(frame).getByRole('button', { name: 'Query' }));
    expect(within(frame).getByText(/SELECT counterparty_from/)).toBeInTheDocument();
  });

  it('has no axe violations with an answer on screen', async () => {
    const { container } = renderApp('/');
    await userEvent.click(await screen.findByRole('button', { name: 'Show the flows through ACCT_A' }));
    await screen.findByRole('region', { name: /Transactions, ACCT_A/ });
    await expectNoViolations(container);
  });

  it('shows the persistent read-only strip on every screen', async () => {
    renderApp('/alerts');
    expect(await screen.findByTestId('status-strip')).toHaveTextContent('READ-ONLY · advisory only');
  });
});

describe('Alert queue', () => {
  it('lists alerts as a read-only mirror, with no assign or close controls', async () => {
    renderApp('/alerts');
    const table = await screen.findByRole('table', { name: 'Alerts' });
    await screen.findByText('ALT-0008');
    expect(within(table).getAllByRole('row')).toHaveLength(9);
    expect(screen.getByText(/Read-only mirror/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /assign|close|escalate|claim/i })).toBeNull();
  });

  it('moves with j and k, opens with Enter', async () => {
    const { router } = renderApp('/alerts');
    await screen.findByRole('table', { name: 'Alerts' });
    await userEvent.keyboard('jj');
    const cur = screen.getAllByRole('row').find((r) => r.getAttribute('aria-current') === 'true');
    expect(cur).toHaveTextContent('ALT-0003');
    await userEvent.keyboard('k{Enter}');
    await waitFor(() => expect(router.state.location.pathname).toBe('/alerts/ALT-0002'));
  });

  it('filters by text and moves focus to the filter on /', async () => {
    renderApp('/alerts');
    await screen.findByRole('table', { name: 'Alerts' });
    await userEvent.keyboard('/');
    expect(screen.getByRole('searchbox')).toHaveFocus();
    await userEvent.keyboard('STRUCT');
    expect(screen.getAllByRole('row')).toHaveLength(3);
  });
});

describe('Triage with assess before reveal', () => {
  const recommendation = () => screen.queryByRole('region', { name: 'Assistant recommendation' });

  it('does not put the recommendation in the page until the analyst has recorded a view', async () => {
    renderApp('/alerts/ALT-0001');
    await screen.findByRole('region', { name: 'Explain this alert' });
    await screen.findAllByText(/Escalate/);
    expect(recommendation()).toBeNull();
    expect(screen.queryByText('Suggested disposition:')).toBeNull();
    expect(document.body.textContent).not.toMatch(/Suggested disposition/);
    // r before recording a view does nothing but say why
    await userEvent.keyboard('r');
    expect(recommendation()).toBeNull();
    expect((await screen.findAllByText(/Record your own view/)).length).toBeGreaterThan(0);
  });

  it('requires a view and a reason, then reveals both side by side', async () => {
    renderApp('/alerts/ALT-0001');
    await screen.findByRole('region', { name: 'Explain this alert' });
    await userEvent.click(screen.getByRole('radio', { name: /Recommend close/ }));
    await userEvent.keyboard('r'); // no reason yet, and focus is on the radio
    expect(recommendation()).toBeNull();
    await userEvent.type(screen.getByLabelText('Reason, one line'), 'Looks like payroll');
    await userEvent.click(screen.getByRole('button', { name: /Reveal assistant view/ }));
    const rec = await screen.findByRole('region', { name: 'Assistant recommendation' });
    expect(within(rec).getByText('AI DRAFT')).toBeInTheDocument();
    // evidence and gaps come before the disposition
    const text = rec.textContent ?? '';
    expect(text.indexOf('Gaps')).toBeLessThan(text.indexOf('Suggested disposition'));
    // the analyst's view stays visible, and the two differ so a reason is asked for
    const fb = screen.getByRole('region', { name: 'Your decision on the recommendation' });
    expect(within(fb).getByLabelText('Why do you differ?')).toBeInTheDocument();
    // the choices are locked once revealed
    expect(screen.getByLabelText('Reason, one line')).toBeDisabled();
  });

  it('asks which evidence was reviewed when the analyst agrees', async () => {
    renderApp('/alerts/ALT-0001');
    await screen.findByRole('region', { name: 'Explain this alert' });
    await userEvent.click(screen.getByRole('radio', { name: /Escalate/ }));
    await userEvent.type(screen.getByLabelText('Reason, one line'), 'Fast pass-through');
    await userEvent.click(screen.getByRole('button', { name: /Reveal assistant view/ }));
    const fb = await screen.findByRole('region', { name: 'Your decision on the recommendation' });
    expect(within(fb).getByText(/Which evidence did you review/)).toBeInTheDocument();
    expect(within(fb).getByLabelText('I reviewed independently')).toBeInTheDocument();
    expect(within(fb).queryByLabelText('Why do you differ?')).toBeNull();
  });

  it('shows both sides of the evidence and what was not checked', async () => {
    renderApp('/alerts/ALT-0001');
    expect(await screen.findByRole('heading', { name: 'Supports suspicion' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Mitigates suspicion' })).toBeInTheDocument();
    expect(await screen.findByTestId('not-checked')).toHaveTextContent('screening source failed');
  });

  it('says "none found" with the checks done when one side is empty', async () => {
    renderApp('/alerts/ALT-0002');
    await screen.findByRole('region', { name: 'Explain this alert' });
    const sup = screen.getByRole('heading', { name: 'Supports suspicion' }).parentElement as HTMLElement;
    expect(await within(sup).findByText(/None found. Checks done: alert, kyc, transactions, screening/)).toBeInTheDocument();
  });

  it('has no axe violations', async () => {
    const { container } = renderApp('/alerts/ALT-0001');
    await screen.findByRole('region', { name: 'Explain this alert' });
    await screen.findByRole('heading', { name: 'Supports suspicion' });
    await expectNoViolations(container);
  });

  it('keeps notes in human ink', async () => {
    renderApp('/alerts/ALT-0001');
    await screen.findByRole('region', { name: 'Notes' });
    await userEvent.keyboard('n');
    expect(screen.getByLabelText(/Add a note/)).toHaveFocus();
    await userEvent.type(screen.getByLabelText(/Add a note/), 'Ask about ADDR_003');
    await act(async () => userEvent.click(screen.getByRole('button', { name: 'Add note' })));
    expect(screen.getByText('Ask about ADDR_003').closest('[data-ink="human"]')).not.toBeNull();
  });
});
