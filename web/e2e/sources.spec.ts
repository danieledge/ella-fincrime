import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
async function scan(page: Page, label: string) {
  const r = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(r.violations.map((v) => `${label} ${v.id}: ${v.nodes.map((n) => n.target.join(' ')).slice(0, 3).join('; ')}`)).toEqual([]);
}

test('mapping review: keyboard through the six steps, then axe', async ({ page }) => {
  await page.goto('/sources/mapping');
  await scan(page, 'mapping-connect');
  await page.getByRole('radio', { name: /payments-store/ }).check();
  await page.getByRole('button', { name: 'Next: scope' }).click();
  await page.getByRole('button', { name: 'Start discovery' }).click();
  await expect(page.getByTestId('discover-status')).toHaveText('Discovery finished.');
  await page.getByRole('button', { name: 'Next: review mapping' }).click();
  const table = page.getByRole('table', { name: 'Proposed mappings' });
  await expect(table).toBeVisible();
  await table.getByRole('row').nth(1).focus();
  await page.keyboard.press('j');
  await expect(table.getByRole('row').nth(2)).toBeFocused();
  await page.keyboard.press('a');
  await expect(table.getByRole('row').nth(2)).toContainText('Accepted');
  await scan(page, 'mapping-review');
  await page.getByRole('button', { name: 'Next: coverage' }).click();
  await expect(page.getByTestId('coverage-summary')).toBeVisible();
  await scan(page, 'mapping-coverage');
  await page.getByRole('button', { name: 'Next: activate' }).click();
  await expect(page.getByRole('heading', { name: '6 Activate' })).toBeVisible();
  await scan(page, 'mapping-activate');
});

test('knowledge review: upload, conflict shown first, axe', async ({ page }) => {
  await page.goto('/sources/knowledge');
  await scan(page, 'knowledge-empty');
  await page.getByLabel('Files or an archive').setInputFiles([{ name: 'views.sql', mimeType: 'text/plain', buffer: Buffer.from('CREATE VIEW v AS SELECT 1;') }]);
  await page.getByRole('button', { name: 'Start run' }).click();
  await expect(page.getByTestId('run-summary')).toBeVisible();
  const queue = page.getByRole('table', { name: 'Review queue' });
  await queue.locator('tr[data-conflict="true"]').first().click();
  await expect(page.getByTestId('precedence-rule')).toBeVisible();
  await scan(page, 'knowledge-conflict');
  await page.getByRole('tab', { name: 'Coverage and gaps' }).click();
  await expect(page.getByTestId('supply-next')).toBeVisible();
  await scan(page, 'knowledge-coverage');
});

test('g m and g k open the review screens', async ({ page }) => {
  await page.goto('/sources');
  await expect(page.getByRole('heading', { name: 'Sources', level: 1 })).toBeVisible();
  await page.keyboard.press('g');
  await page.keyboard.press('m');
  await expect(page.getByRole('heading', { name: 'Mapping review', level: 1 })).toBeVisible();
  await page.keyboard.press('g');
  await page.keyboard.press('k');
  await expect(page.getByRole('heading', { name: 'Knowledge review', level: 1 })).toBeVisible();
});

test('free-text notice and status strip show in the answer', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByTestId('free-text-strip')).toContainText(/Free text/);
  await page.getByLabel('Your question').fill('show the network around the flagged account');
  await page.getByRole('button', { name: 'Ask', exact: true }).click();
  await expect(page.getByTestId('free-text-notice')).toContainText(/left out of this answer/);
  await scan(page, 'free-text-notice');
});

test('write access: warning panel, revoke and acknowledge, keyboard and axe', async ({ page }) => {
  await page.goto('/sources?connector=screening-index');
  const panel = page.getByTestId('write-access-panel');
  await expect(panel).toBeVisible();
  await expect(panel.getByTestId('grant-object').first()).toHaveText('sc*****.wa*****');
  await expect(panel.getByTestId('write-does')).toContainText('read-only');
  await scan(page, 'write-panel');
  await expect(page.getByTestId('write-warning')).toContainText('Expires 2026-05-30');
  await panel.getByRole('button', { name: 'Revoke acknowledgement' }).click();
  await panel.getByLabel('Reason for revoking').fill('account is being rotated');
  await panel.getByRole('button', { name: 'Revoke acknowledgement' }).press('Enter');
  await expect(panel).toHaveAttribute('data-state', 'blocked');
  await expect(page.getByTestId('write-warning')).toHaveAttribute('data-state', 'blocked');
  await scan(page, 'write-panel-blocked');
  await panel.getByLabel('Reason', { exact: true }).fill('owner is fixing the account');
  await panel.getByRole('checkbox').check();
  await panel.getByRole('button', { name: 'Acknowledge write access' }).press('Enter');
  await expect(panel).toHaveAttribute('data-state', 'acknowledged');
});

test('write access: a viewer sees the state and no controls', async ({ page }) => {
  await page.goto('/sources?connector=screening-index&mockRole=viewer');
  const panel = page.getByTestId('write-access-panel');
  await expect(panel).toContainText('Only an administrator can acknowledge or revoke');
  await expect(panel.getByRole('button')).toHaveCount(0);
  await scan(page, 'write-panel-viewer');
});

test('releases and shadow: the list is reachable and axe clean', async ({ page }) => {
  await page.goto('/sources');
  await page.getByRole('link', { name: 'Releases and shadow' }).click();
  await expect(page.getByRole('heading', { name: 'Releases and shadow', level: 1 })).toBeVisible();
  await expect(page.getByText(/No release yet/)).toBeVisible();
  await scan(page, 'releases-empty');
});
