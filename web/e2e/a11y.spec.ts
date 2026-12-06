import { expect, test, type Page } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

// Real-browser axe run, including colour contrast, which jsdom cannot check. WCAG 2.0 to 2.2 A and AA rules.
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];

async function scan(page: Page, label: string) {
  const r = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  const lines = r.violations.map((v) => `${label} ${v.id} (${v.impact}): ${v.nodes.map((n) => n.target.join(' ')).slice(0, 3).join('; ')}`);
  expect(lines).toEqual([]);
}

for (const theme of ['light', 'dark'] as const) {
  test.describe(`axe, ${theme} theme`, () => {
    test.beforeEach(async ({ page }) => {
      await page.addInitScript((t) => {
        document.addEventListener('DOMContentLoaded', () => (document.documentElement.dataset.theme = t));
      }, theme);
    });

    test('home with an answer and charts', async ({ page }) => {
      await page.goto('/');
      await scan(page, 'home-empty');
      await page.getByRole('button', { name: 'Show the flows through ACCT_A' }).click();
      await expect(page.getByRole('region', { name: /Transactions, ACCT_A/ })).toBeVisible();
      await page.waitForTimeout(800); // let the charts finish drawing
      await scan(page, 'home-answer');
    });

    test('adaptive stage', async ({ page }) => {
      await page.goto('/');
      await page.getByRole('button', { name: /Adaptive stage/ }).click();
      await page.getByRole('button', { name: 'Compare ACCT_A with its peer group' }).click();
      await expect(page.getByRole('region', { name: /Monthly credits/ })).toBeVisible();
      await page.waitForTimeout(800);
      await scan(page, 'stage');
    });

    test('alerts, triage, graph and sources', async ({ page }) => {
      await page.goto('/alerts');
      await expect(page.getByRole('link', { name: 'ALT-0001' })).toBeVisible();
      await scan(page, 'alerts');
      await page.goto('/alerts/ALT-0001');
      await page.getByRole('button', { name: 'Run the assistant' }).click();
      await expect(page.getByRole('heading', { name: 'Supports suspicion' })).toBeVisible();
      await page.waitForTimeout(500);
      await scan(page, 'triage');
      await page.goto('/explore/graph');
      await expect(page.getByTestId('graph-view')).toBeVisible();
      await scan(page, 'graph');
      await page.getByRole('button', { name: 'List' }).click();
      await scan(page, 'graph-list');
      await page.goto('/sources');
      await expect(page.getByRole('table', { name: 'Connected sources' })).toBeVisible();
      await scan(page, 'sources');
    });
  });
}
