import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Locator, type Page } from '@playwright/test';

// The demo, by keyboard: start a run, watch it fill, promote a finding, have a second person
// approve it, hunt with it, then run the review of decided alerts. See docs/poc-demo.md.

async function press(target: Locator) {
  await expect(target).toBeEnabled();
  await target.focus();
  await target.press('Enter');
}

async function actAs(page: Page, role: string) {
  await press(page.getByRole('button', { name: /^Mock user:/ }));
  await page.getByRole('radio', { name: new RegExp(`^${role} `) }).check();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('button', { name: `Mock user: ${role}` })).toBeVisible();
}

async function axe(page: Page, label: string) {
  const r = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze();
  expect(r.violations.map((v) => `${label} ${v.id}: ${v.nodes.map((n) => n.target.join(' ')).slice(0, 3).join('; ')}`)).toEqual([]);
}

test('the whole demo, keyboard only', async ({ page }) => {
  test.setTimeout(90_000);
  await page.goto('/?mockRole=investigator');
  await press(page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'New source' }));
  await expect(page.getByRole('heading', { name: 'Explore a new source' })).toBeVisible();
  await press(page.getByRole('button', { name: 'Start' }));

  // it fills in while the run is still going
  await expect(page.getByRole('region', { name: 'Schema map' })).toContainText('payment_tx');
  await expect(page.getByText(/^Run running\./)).toBeVisible();
  await expect(page.getByText(/^Run done\. 4 queries, 2 findings\./)).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole('region', { name: 'Queries and refusals' })).toContainText('pattern_on_identifier');
  await expect(page.getByRole('region', { name: 'Payments per month' })).toBeVisible();
  await expect(page.getByRole('region', { name: 'What the model saw' })).toContainText('ELLA-DATA');
  await expect(page.getByRole('region', { name: 'Findings' }).getByText('Exploratory').first()).toBeVisible();
  await page.waitForTimeout(800); // let the charts finish drawing
  await axe(page, 'run');

  await press(page.getByRole('button', { name: /Promote to a concept: Repeated cash credits/ }));
  const concept = page.getByRole('listitem', { name: 'Concept near-threshold cash credit' });
  await press(concept.getByRole('button', { name: 'Run hunt' }));
  await expect(concept.getByRole('alert')).toContainText('approved shared concepts only');
  await press(concept.getByRole('button', { name: 'Send for approval' }));
  await press(concept.getByRole('button', { name: 'Approve' }));
  await expect(concept.getByRole('alert')).toContainText('approving needs the approver');

  await actAs(page, 'approver');
  await press(concept.getByRole('button', { name: 'Approve' }));
  await expect(concept).toContainText('Approved by mock-approver');
  await actAs(page, 'investigator');
  await press(concept.getByRole('button', { name: 'Run hunt' }));
  const leads = page.getByRole('region', { name: 'Leads' });
  await expect(leads).toContainText('8 of 30 subjects');
  await expect(leads.getByRole('table', { name: 'Ranked leads' })).toContainText('ID_19');
  await axe(page, 'hunt');

  // second act: review decisions people have already made
  await page.getByLabel('What to do').selectOption('qa_review');
  await press(page.getByRole('button', { name: 'Start' }));
  await expect(page.getByText(/^Run done\. .* 4 findings\./)).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole('region', { name: 'Findings' })).toContainText('Disagreement with the decision');
});
