import { expect, test, type Page } from '@playwright/test';
import { approverToken, reviewerToken, signedIn } from './helpers';

// The demo against the real API, with the scripted stand-in model: two people in two tabs, since
// the person who promotes a finding cannot approve it.

async function open(page: Page, token: string) {
  await signedIn(page, token);
  await page.goto('/exploration');
}

test('explore, promote, second-person approval, hunt, then review decided alerts', async ({ browser }) => {
  test.setTimeout(120_000);
  const analyst = await (await browser.newContext()).newPage();
  const approver = await (await browser.newContext()).newPage();
  await open(analyst, reviewerToken());

  await expect(analyst.getByText(/5 tables, not modelled/)).toBeVisible();
  await analyst.getByRole('button', { name: 'Start' }).click();
  await expect(analyst.getByText(/^Run running\./)).toBeVisible();
  await expect(analyst.getByText(/^Run done\. 4 queries, 2 findings\./)).toBeVisible({ timeout: 60_000 });
  await expect(analyst.getByText('Scripted stand-in, not a model')).toBeVisible();
  await expect(analyst.getByRole('region', { name: 'Payments per month' }).locator('canvas, svg').first()).toBeVisible();

  await analyst.getByRole('button', { name: /Promote to a concept: Repeated cash credits/ }).click();
  const concept = analyst.getByRole('listitem', { name: 'Concept near-threshold cash credit' });
  await concept.getByRole('button', { name: 'Send for approval' }).click();
  await concept.getByRole('button', { name: 'Approve' }).click();
  await expect(concept.getByRole('alert')).toContainText('approv');

  await open(approver, approverToken());
  const theirs = approver.getByRole('listitem', { name: 'Concept near-threshold cash credit' });
  await theirs.getByRole('button', { name: 'Approve' }).click();
  await expect(theirs).toContainText('Approved by e2e-approver');

  await analyst.reload();
  await concept.getByRole('button', { name: 'Run hunt' }).click();
  const leads = analyst.getByRole('region', { name: 'Leads' });
  await expect(leads).toContainText('8 of 30 subjects');
  await expect(leads.getByRole('table', { name: 'Ranked leads' }).locator('tbody tr')).toHaveCount(8);

  // replay of the earlier run after the reload
  const runs = analyst.getByLabel('Earlier runs');
  await runs.selectOption({ index: 1 });
  await expect(analyst.getByText(/^Run done\. 4 queries, 2 findings\./)).toBeVisible();

  await analyst.getByLabel('What to do').selectOption('qa_review');
  await analyst.getByRole('button', { name: 'Start' }).click();
  await expect(analyst.getByText(/^Run done\. .* 4 findings\./)).toBeVisible({ timeout: 60_000 });
});
