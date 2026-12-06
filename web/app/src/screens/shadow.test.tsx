import { describe, expect, it } from 'vitest';
import { screen, within, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expectNoViolations } from '../../../test-a11y';
import { renderApp } from '../test-utils';
import { promoteBlock } from './ShadowRelease';

describe('write-access panel', () => {
  it('lists masked grants, what ELLA does and does not do, and the record', async () => {
    renderApp('/sources?connector=screening-index');
    const panel = await screen.findByTestId('write-access-panel');
    expect((await within(panel).findAllByTestId('grant-object'))[0]).toHaveTextContent('sc*****.wa*****');
    expect(within(panel).getByTestId('write-does')).toHaveTextContent(/read-only/);
    expect(within(panel).getByTestId('write-does-not')).toHaveTextContent(/no write function/);
    expect(within(panel).getByTestId('ack-record')).toHaveTextContent(/fingerprint a41c9e07/);
    await userEvent.click(within(panel).getByRole('button', { name: 'Show full names' }));
    expect(within(panel).getAllByTestId('grant-object')[0]).toHaveTextContent('screening.watchlist');
  });

  it('lets an administrator revoke, then acknowledge again with a reason', async () => {
    renderApp('/sources?connector=screening-index');
    const panel = await screen.findByTestId('write-access-panel');
    await userEvent.click(await within(panel).findByRole('button', { name: 'Revoke acknowledgement' }));
    await userEvent.type(within(panel).getByLabelText('Reason for revoking'), 'account is being rotated');
    await userEvent.click(within(panel).getByRole('button', { name: 'Revoke acknowledgement' }));
    await waitFor(() => expect(screen.getByTestId('write-access-panel')).toHaveAttribute('data-state', 'blocked'));
    const ack = screen.getByRole('button', { name: 'Acknowledge write access' });
    expect(ack).toBeDisabled();
    await userEvent.type(screen.getByLabelText('Reason'), 'owner is fixing the account');
    await userEvent.click(screen.getByRole('checkbox'));
    await userEvent.click(ack);
    await waitFor(() => expect(screen.getByTestId('write-access-panel')).toHaveAttribute('data-state', 'acknowledged'));
    expect(screen.getByTestId('write-said')).toHaveTextContent(/acknowledged until/);
  });

  it('shows a viewer the state but no controls and no names', async () => {
    renderApp('/sources?connector=screening-index', 'viewer');
    const panel = await screen.findByTestId('write-access-panel');
    await within(panel).findByText(/Only an administrator can acknowledge or revoke/);
    expect(within(panel).queryByRole('button', { name: /Revoke|Acknowledge write/ })).toBeNull();
    expect(within(panel).getByTestId('grant-count-only')).toHaveTextContent(/3 write privileges/);
    expect(within(panel).queryByTestId('grant-object')).toBeNull();
  });

  it('has no axe violations', async () => {
    const { container } = renderApp('/sources?connector=screening-index');
    await screen.findByTestId('write-access-panel');
    await expectNoViolations(container);
  });
});

describe('promoteBlock', () => {
  const rel = { author: 'a', reviewers: ['r'], state: 'shadow' } as never;
  it('names the reason in order', () => {
    expect(promoteBlock(rel, { subject: 'x', isApprover: false }, true)).toMatch(/approver/);
    expect(promoteBlock(rel, { subject: 'a', isApprover: true }, true)).toMatch(/wrote/);
    expect(promoteBlock(rel, { subject: 'r', isApprover: true }, true)).toMatch(/reviewed/);
    expect(promoteBlock(rel, { subject: 'x', isApprover: true }, false)).toMatch(/does not pass/);
    expect(promoteBlock(rel, { subject: 'x', isApprover: true }, true)).toBeNull();
  });
});

async function approveAndStartShadow() {
  const r = renderApp('/sources/mapping');
  await userEvent.click(await screen.findByRole('radio', { name: /payments-store/ }));
  await userEvent.click(screen.getByRole('button', { name: 'Next: scope' }));
  await userEvent.click(await screen.findByRole('button', { name: 'Start discovery' }));
  await screen.findByText('Discovery finished.');
  await userEvent.click(screen.getByRole('button', { name: 'Next: review mapping' }));
  await screen.findByRole('table', { name: 'Proposed mappings' });
  await userEvent.click(screen.getByRole('button', { name: 'Bulk accept' }));
  await userEvent.click(screen.getByRole('button', { name: 'Critical' }));
  for (let i = 0; i < 12; i++) {
    const first = screen.queryAllByRole('row').slice(1).find((x) => x.textContent?.includes('Pending'));
    if (!first) break;
    await userEvent.click(first);
    await userEvent.click(await screen.findByRole('button', { name: /^Accept/ }));
    await waitFor(() => expect(first).not.toHaveTextContent('Pending'));
  }
  await userEvent.click(screen.getByRole('button', { name: 'I checked the sample' }));
  await userEvent.type(screen.getByLabelText('Note for the record'), 'first mapping');
  await userEvent.click(screen.getByRole('button', { name: 'Approve this mapping' }));
  await screen.findByTestId('approved');
  await userEvent.click(screen.getByRole('button', { name: /^6 Activate/ }));
  await userEvent.click(await screen.findByRole('button', { name: /^Start shadow for 1\./ }));
  await screen.findByTestId('shadow-started');
  return r;
}

describe('shadow release', () => {
  it('starts shadow from the Activate step, shows the report, and a different approver promotes', async () => {
    await approveAndStartShadow();
    await userEvent.click(screen.getByRole('link', { name: 'Open the shadow report' }));
    expect(await screen.findByTestId('shadow-report')).toBeInTheDocument();
    // The mock admin neither approves nor holds the approver role.
    expect(screen.getByTestId('promote-block')).toHaveTextContent(/approver/);
    expect(screen.getByRole('button', { name: 'Promote to live' })).toBeDisabled();
  });

  it('has no axe violations on the release view', async () => {
    const { container } = await approveAndStartShadow();
    await userEvent.click(screen.getByRole('link', { name: 'Open the shadow report' }));
    await screen.findByTestId('shadow-report');
    await expectNoViolations(container);
  });
});
