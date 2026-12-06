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

test('new screens', async ({ page }) => {
  await page.goto('/alerts/ALT-0002');
  await page.getByRole('button', { name: 'Run the assistant' }).click();
  await page.getByRole('radio', { name: /Recommend close/ }).check({ force: true });
  await page.getByLabel('Reason, one line').fill('Looks like payroll');
  await page.getByRole('button', { name: /Record my view/ }).click();
  await page.getByRole('region', { name: 'Assistant recommendation' }).waitFor();
  await page.waitForTimeout(1200);
  await page.screenshot({ path: 'shots/08-triage-flows.png', fullPage: true });
  await page.getByRole('tab', { name: 'Network' }).click();
  await page.waitForTimeout(2000);
  await page.screenshot({ path: 'shots/09-triage-network.png', fullPage: true });
  await page.getByRole('button', { name: 'Promote to investigation' }).click();
  await page.getByRole('list', { name: 'Pinned items, in order' }).waitFor();
  await page.waitForTimeout(1500);
  await page.screenshot({ path: 'shots/10-investigations.png', fullPage: true });
  await page.goto('/governance');
  await page.getByRole('table', { name: 'Not measured' }).waitFor();
  await page.waitForTimeout(1200);
  await page.screenshot({ path: 'shots/11-governance.png', fullPage: true });
});

test('sources screens', async ({ page }) => {
  await page.goto('/sources/mapping');
  await page.getByRole('radio', { name: /screening-index/ }).check();
  await page.screenshot({ path: 'shots/20-mapping-connect.png', fullPage: true });
  await page.getByRole('radio', { name: /payments-store/ }).check();
  await page.getByRole('button', { name: 'Next: scope' }).click();
  await page.getByRole('button', { name: 'Start discovery' }).click();
  await page.getByRole('button', { name: 'Next: review mapping' }).click();
  await page.getByRole('table', { name: 'Proposed mappings' }).waitFor();
  await page.getByRole('button', { name: 'Bulk accept' }).click();
  await page.getByRole('button', { name: 'Needs you' }).click();
  await page.getByTestId('qa-sample').waitFor();
  await page.screenshot({ path: 'shots/21-mapping-review.png', fullPage: true });
  await page.getByRole('button', { name: 'Next: coverage' }).click();
  await page.getByTestId('coverage-summary').waitFor();
  await page.screenshot({ path: 'shots/22-mapping-coverage.png', fullPage: true });
  await page.goto('/sources/knowledge');
  await page.getByLabel('Files or an archive').setInputFiles([{ name: 'views.sql', mimeType: 'text/plain', buffer: Buffer.from('CREATE VIEW v AS SELECT 1;') }]);
  await page.getByRole('button', { name: 'Start run' }).click();
  await page.getByRole('table', { name: 'Review queue' }).locator('tr[data-conflict="true"]').first().click();
  await page.getByTestId('conflict').waitFor();
  await page.screenshot({ path: 'shots/23-knowledge-conflict.png', fullPage: true });
  await page.getByRole('tab', { name: 'Coverage and gaps' }).click();
  await page.getByTestId('supply-next').waitFor();
  await page.screenshot({ path: 'shots/24-knowledge-coverage.png', fullPage: true });
  await page.goto('/');
  await page.getByLabel('Your question').fill('show the network around the flagged account');
  await page.getByRole('button', { name: 'Ask', exact: true }).click();
  await page.getByTestId('free-text-notice').waitFor();
  await page.screenshot({ path: 'shots/25-free-text-notice.png', fullPage: true });
});
