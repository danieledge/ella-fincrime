import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
async function scan(page: Page, label: string) {
  const r = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  const lines = r.violations.map((v) => `${label} ${v.id} (${v.impact}): ${v.nodes.map((n) => n.target.join(' ')).slice(0, 3).join('; ')}`);
  expect(lines).toEqual([]);
}

async function revealed(page: Page, path = '/alerts/ALT-0001') {
  await page.goto(path);
  await page.getByRole('button', { name: 'Run the assistant' }).click();
  await expect(page.getByRole('tablist', { name: 'Evidence views' })).toBeVisible();
  await page.getByRole('radio', { name: /Recommend close/ }).check({ force: true });
  await page.getByLabel('Reason, one line').fill('Looks like payroll');
  await page.getByRole('button', { name: /Record my view/ }).click();
  const rec = page.getByRole('region', { name: 'Assistant recommendation' });
  await expect(rec).toBeVisible();
  return rec;
}

test('triage tabs by keyboard, with a table twin on every chart', async ({ page }) => {
  await page.goto('/alerts/ALT-0001');
  await page.getByRole('button', { name: 'Run the assistant' }).click();
  await expect(page.getByRole('tablist', { name: 'Evidence views' })).toBeVisible();
  for (const [key, name] of [['t', 'Timeline'], ['g', 'Network'], ['f', 'Flows']] as const) {
    await page.keyboard.press(key);
    await expect(page.getByRole('tab', { name })).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByTestId('evidence-tabs').getByRole('tabpanel')).toBeVisible();
  }
  // The table twin for the visible chart.
  await expect(page.getByTestId('evidence-tabs').getByRole('button', { name: 'Show as table' })).toBeVisible();
  await page.keyboard.press('v');
  await expect(page.getByTestId('evidence-tabs').getByRole('button', { name: 'Show chart' })).toBeVisible();
  await expect(page.getByTestId('evidence-tabs').getByRole('table').first()).toBeVisible();
  await page.getByRole('tab', { name: 'Documents' }).click();
  await expect(page.getByText(/Not connected/)).toBeVisible();
});

test('panel: trace, challenge, replay, then promote and annotate and export', async ({ page, context }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write']);
  const rec = await revealed(page);
  await expect(rec.getByTestId('run-line')).toContainText('indicator pack');
  await rec.getByRole('button', { name: /Why\?/ }).click();
  await expect(page.getByRole('table', { name: 'Citation checker result per claim' })).toBeVisible();
  await page.keyboard.press('Escape');
  await rec.getByRole('button', { name: 'Challenge this' }).click();
  await expect(page.getByTestId('challenge-result')).toBeVisible();
  await page.keyboard.press('Escape');
  await rec.getByRole('button', { name: 'Replay' }).click();
  await expect(rec.getByTestId('replay-result')).toContainText('matches');

  await page.getByRole('button', { name: /^Copy rationale/ }).click();
  await expect(page.getByRole('status').filter({ hasText: /Rationale copied/ })).toBeAttached();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toContain('ALT-0001');

  await page.getByRole('button', { name: 'Promote to investigation' }).click();
  await expect(page.getByRole('heading', { name: 'Investigations' })).toBeVisible();
  await expect(page.getByRole('list', { name: 'Pinned items, in order' })).toBeVisible();
  await page.getByRole('tab', { name: 'Notebook' }).click();
  await page.getByLabel('Add a note to the notebook').fill('Call the branch');
  await page.getByRole('button', { name: 'Add note' }).click();
  await expect(page.locator('[data-ink="human"]').first()).toContainText('Call the branch');
  await page.getByRole('button', { name: /Prepare the draft/ }).click();
  await expect(page.getByTestId('draft-header')).toContainText('Draft, advisory');
  const dl = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Download .txt' }).click();
  expect((await dl).suggestedFilename()).toMatch(/\.txt$/);
});

for (const theme of ['light', 'dark'] as const) {
  test(`axe on triage panel, investigations and governance, ${theme}`, async ({ page }) => {
    await page.addInitScript((t) => document.addEventListener('DOMContentLoaded', () => (document.documentElement.dataset.theme = t)), theme);
    await revealed(page, '/alerts/ALT-0002');
    await page.waitForTimeout(600);
    await scan(page, 'triage-panel');
    await page.getByRole('tab', { name: 'Network' }).click();
    await page.waitForTimeout(800);
    await scan(page, 'triage-network');
    await page.getByRole('button', { name: 'Promote to investigation' }).click();
    await expect(page.getByRole('list', { name: 'Pinned items, in order' })).toBeVisible();
    await page.waitForTimeout(600);
    await scan(page, 'investigations');
    await page.goto('/governance');
    await expect(page.getByRole('table', { name: 'Not measured' })).toBeVisible();
    await page.waitForTimeout(600);
    await scan(page, 'governance');
  });
}

test('define a term in the chat, then carry on', async ({ page }) => {
  await page.goto('/');
  await page.getByLabel('Your question').fill('Show wholesale customers');
  await page.getByRole('button', { name: 'Ask', exact: true }).click();
  const form = page.getByRole('form', { name: /Definition of wholesale/ });
  await form.getByLabel('Field').fill('segment_code');
  await form.getByLabel(/Values/).fill('W1');
  await form.getByRole('button', { name: 'Preview the count' }).click();
  await expect(form.getByTestId('concept-preview')).toBeVisible();
  await scan(page, 'define-concept');
  await form.getByRole('button', { name: /Use this definition/ }).click();
  await expect(page.getByText(/personal draft definition/)).toBeVisible();
});
