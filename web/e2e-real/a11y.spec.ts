import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { ask, signedIn } from './helpers';

// Real-browser axe on the screens in real mode, with real data in them. WCAG 2.0 to 2.2 A and AA.
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];

async function scan(page: Page, label: string) {
  const r = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  const lines = r.violations.map((v) => `${label} ${v.id} (${v.impact}): ${v.nodes.map((n) => n.target.join(' ')).slice(0, 3).join('; ')}`);
  expect(lines).toEqual([]);
}

test.beforeEach(async ({ page }) => signedIn(page));

test('axe: ask screen empty, with a table answer, with the prompt and with a graph', async ({ page }) => {
  await page.goto('/');
  await scan(page, 'ask-empty');
  await ask(page, 'show me 5 wholesale customers');
  await expect(page.getByRole('table').first()).toBeVisible();
  await scan(page, 'ask-table');
  await page.getByRole('button', { name: 'Show those as a graph' }).click();
  await expect(page.getByTestId('graph-view')).toBeVisible();
  await scan(page, 'ask-graph');
  await ask(page, 'show me 5 gold customers');
  await expect(page.getByRole('group', { name: /Which meaning of gold/ })).toBeVisible();
  await scan(page, 'ask-prompt');
});

test('axe: alerts, triage before and after the view is recorded, sources, explore', async ({ page }) => {
  await page.goto('/alerts');
  await expect(page.getByRole('link', { name: /^ALT-/ }).first()).toBeVisible();
  await scan(page, 'alerts');
  // The second alert: the triage spec uses the third, so neither finds the other's run.
  await page.getByRole('link', { name: /^ALT-/ }).nth(1).click();
  await page.getByRole('button', { name: 'Run the assistant' }).click();
  await expect(page.getByRole('tablist', { name: 'Evidence views' })).toBeVisible();
  await scan(page, 'triage-hidden');
  await page.getByRole('radio', { name: /Escalate/ }).check({ force: true });
  await page.getByLabel('Reason, one line').fill('Rapid movement of funds');
  await page.getByRole('button', { name: /Record my view/ }).click();
  await expect(page.getByTestId('rec-shown')).toBeVisible();
  await scan(page, 'triage-revealed');
  await page.getByRole('tab', { name: 'Records' }).click();
  await page.getByRole('table', { name: 'Evidence items' }).getByRole('button').first().click();
  await expect(page.getByTestId('evidence-intact')).toBeVisible();
  await scan(page, 'evidence-drawer');
  await page.keyboard.press('Escape');
  await page.goto('/sources');
  await expect(page.getByRole('table', { name: 'Connected sources' })).toBeVisible();
  await scan(page, 'sources');
  await page.goto('/explore/graph');
  await expect(page.getByTestId('graph-view')).toBeVisible();
  await scan(page, 'graph');
});

test('axe: dark theme, ask screen with a table answer', async ({ page }) => {
  await page.addInitScript(() => {
    document.addEventListener('DOMContentLoaded', () => (document.documentElement.dataset.theme = 'dark'));
  });
  await page.goto('/');
  await ask(page, 'show me 5 wholesale customers');
  await expect(page.getByRole('table').first()).toBeVisible();
  await scan(page, 'ask-table-dark');
});
