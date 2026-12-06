import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { signedIn } from './helpers';

const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
async function scan(page: Page, label: string) {
  const r = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(r.violations.map((v) => `${label} ${v.id}: ${v.nodes.map((n) => n.target.join(' ')).slice(0, 3).join('; ')}`)).toEqual([]);
}

test.beforeEach(async ({ page, context }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write']);
  await signedIn(page);
});

test('real API: tabs, panel, challenge, rationale, promote, board, export, governance', async ({ page }) => {
  await page.goto('/alerts');
  // The fourth alert: earlier specs use the second and third.
  await page.getByRole('link', { name: /^ALT-/ }).nth(3).click();
  await page.getByRole('button', { name: 'Run the assistant' }).click();
  await expect(page.getByRole('tablist', { name: 'Evidence views' })).toBeVisible();

  // Views come from the server as specs over handles; each tab draws and has a table twin.
  for (const [key, name] of [['t', 'Timeline'], ['g', 'Network'], ['f', 'Flows']] as const) {
    await page.keyboard.press(key);
    await expect(page.getByRole('tab', { name })).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByTestId('evidence-tabs').getByRole('tabpanel')).toBeVisible();
  }
  await page.getByRole('tab', { name: 'Documents' }).click();
  await expect(page.getByText(/Not connected/)).toBeVisible();
  await page.getByRole('tab', { name: 'Flows' }).click();
  await expect(page.getByTestId('evidence-tabs').getByRole('button', { name: 'Show as table' })).toBeVisible({ timeout: 15_000 });
  await scan(page, 'triage-tabs');

  // The panel is refused until a view is recorded.
  const early = await page.request.get(`/api/triage/${page.url().split('/').pop()}/panel`).catch(() => null);
  if (early) expect([401, 403, 404, 409]).toContain(early.status());

  await page.getByRole('radio', { name: /Escalate/ }).check({ force: true });
  await page.getByLabel('Reason, one line').fill('Rapid movement of funds');
  await page.getByRole('button', { name: /Record my view/ }).click();
  const rec = page.getByRole('region', { name: 'Assistant recommendation' });
  await expect(rec).toBeVisible();
  await expect(rec.getByTestId('run-line')).toContainText('indicator pack');
  await rec.getByRole('button', { name: /Why\?/ }).click();
  await expect(page.getByRole('table', { name: 'Citation checker result per claim' })).toBeVisible();
  await page.keyboard.press('Escape');
  await rec.getByRole('button', { name: 'Challenge this' }).click();
  await expect(page.getByTestId('challenge-result')).toBeVisible();
  await scan(page, 'challenge');
  await page.keyboard.press('Escape');
  await rec.getByRole('button', { name: 'Replay' }).click();
  await expect(rec.getByTestId('replay-result')).toContainText('matches');
  await scan(page, 'triage-panel');

  await page.getByRole('button', { name: /^Copy rationale/ }).click();
  await expect(page.getByRole('status').filter({ hasText: /Rationale copied/ })).toBeAttached();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toContain('ALT-');

  await page.getByRole('button', { name: 'Promote to investigation' }).click();
  await expect(page.getByRole('list', { name: 'Pinned items, in order' })).toBeVisible();
  await page.getByRole('tab', { name: 'Notebook' }).click();
  await page.getByLabel('Add a note to the notebook').fill('Call the branch');
  await page.getByRole('button', { name: 'Add note' }).click();
  await expect(page.locator('[data-ink="human"]').first()).toContainText('Call the branch');
  await page.getByRole('button', { name: /Prepare the draft/ }).click();
  await expect(page.getByTestId('draft-header')).toContainText('Draft, advisory');
  await expect(page.getByTestId('draft-text')).toContainText('DRAFT, ADVISORY');
  await scan(page, 'investigations');

  await page.goto('/governance');
  await expect(page.getByRole('table', { name: 'Not measured' })).toBeVisible();
  await expect(page.getByTestId('g-runs')).not.toHaveText('0');
  await scan(page, 'governance');
});
