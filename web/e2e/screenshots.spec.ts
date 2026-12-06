import { test } from '@playwright/test';
import { mkdirSync } from 'node:fs';

// Writes PNGs to web/shots/ (git-ignored) for a visual check. Not an assertion test.
mkdirSync('shots', { recursive: true });

test('screens', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.message));
  page.on('console', async (m) => {
    if (m.type() !== 'error') return;
    const args = await Promise.all(m.args().map((a) => a.jsonValue().catch(() => '?')));
    errors.push(args.join(' | ').slice(0, 1500));
  });

  await page.goto('/');
  await page.screenshot({ path: 'shots/01-home-empty.png' });
  await page.getByRole('button', { name: 'Show the flows through ACCT_A' }).click();
  await page.getByText('3 steps').waitFor();
  await page.waitForTimeout(1200);
  await page.screenshot({ path: 'shots/02-home-answer.png', fullPage: false });

  await page.getByRole('button', { name: /Adaptive stage/ }).click();
  await page.waitForTimeout(1200);
  await page.screenshot({ path: 'shots/03-home-stage.png' });

  await page.goto('/alerts');
  await page.screenshot({ path: 'shots/04-alerts.png' });
  await page.goto('/alerts/ALT-0001');
  await page.getByRole('button', { name: 'Run the assistant' }).click();
  await page.waitForTimeout(1500);
  await page.screenshot({ path: 'shots/05-triage.png', fullPage: true });
  await page.goto('/explore/graph');
  await page.waitForTimeout(2500);
  await page.screenshot({ path: 'shots/06-graph.png' });
  await page.goto('/sources');
  await page.screenshot({ path: 'shots/07-sources.png' });
  console.log('console errors:', JSON.stringify(errors));
});
