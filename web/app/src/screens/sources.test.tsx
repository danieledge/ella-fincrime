import { describe, expect, it } from 'vitest';
import { screen, within, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expectNoViolations } from '../../../test-a11y';
import { renderApp } from '../test-utils';

async function toReview() {
  const r = renderApp('/sources/mapping');
  await userEvent.click(await screen.findByRole('radio', { name: /payments-store/ }));
  await userEvent.click(screen.getByRole('button', { name: 'Next: scope' }));
  await userEvent.click(await screen.findByRole('button', { name: 'Start discovery' }));
  await screen.findByText('Discovery finished.');
  await userEvent.click(screen.getByRole('button', { name: 'Next: review mapping' }));
  await screen.findByRole('table', { name: 'Proposed mappings' });
  return r;
}

describe('Mapping review', () => {
  it('shows the read-only check, including an acknowledged write-access warning', async () => {
    renderApp('/sources/mapping');
    await userEvent.click(await screen.findByRole('radio', { name: /screening-index/ }));
    const box = await screen.findByTestId('privilege-result');
    expect(within(box).getByText(/Write access acknowledged/)).toBeInTheDocument();
    expect(within(box).getByText(/ELLA still only reads/)).toBeInTheDocument();
  });

  it('lists proposals with masked samples and flags the rows that need you', async () => {
    await toReview();
    const table = screen.getByRole('table', { name: 'Proposed mappings' });
    expect(within(table).getAllByText('Needs you').length).toBeGreaterThan(0);
    expect(within(table).getAllByText(/AAA-9\{4\}/).length).toBeGreaterThan(0);
    await userEvent.click(screen.getByRole('button', { name: 'Needs you' }));
    const rows = within(table).getAllByRole('row').slice(1);
    expect(rows.every((r) => r.getAttribute('data-needs-you') === 'true')).toBe(true);
  });

  it('keeps approval closed until critical rows are decided and the QA sample is confirmed', async () => {
    await toReview();
    await userEvent.click(screen.getByRole('button', { name: 'Bulk accept' }));
    const qa = await screen.findByTestId('qa-sample');
    expect(qa).toHaveTextContent(/Approval stays closed/);
    await userEvent.click(screen.getByRole('button', { name: 'Approve this mapping' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/critical mappings have no decision/);
    await userEvent.click(screen.getByRole('button', { name: 'Critical' }));
    for (let i = 0; i < 12; i++) {
      const pending = screen.queryAllByRole('row').slice(1).filter((r) => r.textContent?.includes('Pending'));
      const first = pending[0];
      if (!first) break;
      await userEvent.click(first);
      await userEvent.click(await screen.findByRole('button', { name: /^Accept/ }));
      await waitFor(() => expect(first).not.toHaveTextContent('Pending'));
    }
    await userEvent.click(screen.getByRole('button', { name: 'I checked the sample' }));
    await userEvent.type(screen.getByLabelText('Note for the record'), 'first mapping');
    await userEvent.click(screen.getByRole('button', { name: 'Approve this mapping' }));
    expect(await screen.findByTestId('approved')).toHaveTextContent(/version 1\.0\.0/);
  });

  it('reaches coverage and offers both downloads', async () => {
    await toReview();
    await userEvent.click(screen.getByRole('button', { name: 'Next: coverage' }));
    expect(await screen.findByTestId('coverage-summary')).toHaveTextContent(/not supported/);
    expect(screen.getByRole('button', { name: /data dictionary/ })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /data-quality/ })).toBeInTheDocument();
  });

  it('has no axe violations on the review step', async () => {
    const { container } = await toReview();
    await expectNoViolations(container);
  });
});

describe('Knowledge review', () => {
  async function start() {
    renderApp('/sources/knowledge');
    const file = new File(['CREATE VIEW v AS SELECT 1;'], 'views.sql', { type: 'text/plain' });
    await userEvent.upload(await screen.findByLabelText('Files or an archive'), file);
    await userEvent.click(screen.getByRole('button', { name: 'Start run' }));
    await screen.findByTestId('run-summary');
  }

  it('starts a run from an upload and labels machine drafts', async () => {
    await start();
    expect(screen.getByTestId('run-summary')).toHaveTextContent(/machine-drafted/);
    expect(await screen.findByRole('table', { name: 'Review queue' })).toBeInTheDocument();
  });

  it('raises the conflict with its precedence rule', async () => {
    await start();
    const table = await screen.findByRole('table', { name: 'Review queue' });
    await userEvent.click(within(table).getByText(/^wholesale customer$/));
    const box = await screen.findByTestId('conflict');
    expect(within(box).getByTestId('precedence-rule')).toHaveTextContent(/Precedence rule/);
  });

  it('accepts a batch only after its QA sample passes', async () => {
    await start();
    await userEvent.click(screen.getByRole('tab', { name: 'Bulk accept' }));
    const batches = await screen.findAllByTestId('batch');
    const b = batches[0] as HTMLElement;
    await userEvent.click(within(b).getByRole('button', { name: 'Draw the QA sample' }));
    const ok = await within(b).findAllByRole('radio', { name: 'Correct' });
    for (const r of ok) await userEvent.click(r);
    await userEvent.click(within(b).getByRole('button', { name: 'Record the check' }));
    await userEvent.click(await within(b).findByRole('button', { name: /^Accept all/ }));
    expect(await within(b).findByText(/accepted\./)).toBeInTheDocument();
  });

  it('shows what to supply next and the diff note for a first run', async () => {
    await start();
    await userEvent.click(screen.getByRole('tab', { name: 'Coverage and gaps' }));
    expect(await screen.findByTestId('supply-next')).toHaveTextContent(/Supply the code table/);
    await userEvent.click(screen.getByRole('tab', { name: 'Changes since the last run' }));
    expect(await screen.findByTestId('diff-none')).toBeInTheDocument();
  });

  it('has no axe violations', async () => {
    const { container } = renderApp('/sources/knowledge');
    await screen.findByLabelText('Files or an archive');
    await expectNoViolations(container);
  });
});
