import { cleanup, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it } from 'vitest';
import { createMockClient, MOCK_WHO, type ExploreEvent } from '@ella/api-client';
import { renderApp } from './test-utils';
import { applyEvent, emptyDigest, useExploration } from './state/exploration';
import { useSession } from './state/session';

afterEach(() => {
  cleanup();
  useExploration.getState().reset();
});

const events = async (useCase: string): Promise<ExploreEvent[]> => {
  const api = createMockClient({ delayMs: 0, who: () => MOCK_WHO.investigator });
  const out: ExploreEvent[] = [];
  for await (const e of api.exploreStart({ source: 'bank', use_case: useCase })) out.push(e);
  return out;
};

describe('the digest of a run', () => {
  it('collects tables, queries, refusals, views and findings from the recorded events', async () => {
    const d = (await events('explore')).reduce(applyEvent, emptyDigest());
    expect(d.status).toBe('done');
    expect(d.tables.map((t) => t.name)).toContain('payment_tx');
    expect(d.tables.find((t) => t.name === 'payment_tx')?.columns?.length).toBeGreaterThan(5);
    expect(d.log.filter((l) => l.kind === 'query')).toHaveLength(4);
    expect(d.log.filter((l) => l.kind === 'refusal')).toHaveLength(1);
    expect(d.views).toHaveLength(3);
    expect(d.findings).toHaveLength(2);
    expect(d.budget?.limits.queries).toBe(30);
    expect(d.seen.every((s) => s.text.length > 0)).toBe(true);
  });

  it('has the four disagreements of the review', async () => {
    const d = (await events('qa_review')).reduce(applyEvent, emptyDigest());
    expect(d.findings).toHaveLength(4);
  });
});

describe('the exploration screen', () => {
  it('runs, promotes, needs a second person, then hunts', async () => {
    const user = userEvent.setup();
    renderApp('/exploration', 'investigator');
    await user.click(await screen.findByRole('button', { name: 'Start' }));
    await screen.findByText(/Run done\. 4 queries, 2 findings/);
    expect(screen.getByText('Scripted stand-in, not a model')).toBeInTheDocument();
    expect(screen.getByText(/pattern_on_identifier/)).toBeInTheDocument();
    expect(screen.getAllByText('Exploratory').length).toBeGreaterThan(5);
    expect(screen.getByRole('region', { name: 'What the model saw' })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Promote to a concept: Repeated cash credits/ }));
    const concept = await screen.findByRole('listitem', { name: 'Concept near-threshold cash credit' });
    await user.click(within(concept).getByRole('button', { name: 'Run hunt' }));
    expect(await within(concept).findByRole('alert')).toHaveTextContent('approved shared concepts only');

    await user.click(within(concept).getByRole('button', { name: 'Send for approval' }));
    await user.click(await within(concept).findByRole('button', { name: 'Approve' }));
    expect(await within(concept).findByText(/approving needs the approver/)).toBeInTheDocument();

    useSession.getState().setMockRole('approver');
    await user.click(within(concept).getByRole('button', { name: 'Approve' }));
    await within(concept).findByText(/Approved by mock-approver/);
    useSession.getState().setMockRole('investigator');
    await user.click(within(concept).getByRole('button', { name: 'Run hunt' }));
    const leads = await screen.findByRole('region', { name: 'Leads' });
    expect(leads).toHaveTextContent(/8 of 30 subjects/);
    expect(within(leads).getByRole('table')).toHaveTextContent('ID_19');
  });

  it('does not let a viewer start a run', async () => {
    renderApp('/exploration', 'viewer');
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Your role does not allow this.'));
    expect(screen.queryByRole('button', { name: 'Start' })).not.toBeInTheDocument();
  });
});
