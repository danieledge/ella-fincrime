import { expect, test } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import { PORTS } from './ports';
import { signedIn } from './helpers';

const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];

test('a write-capable source shows the acknowledged warning in the status strip', async ({ page }) => {
  await signedIn(page);
  await page.goto(`http://127.0.0.1:${PORTS.webWritable}/`);
  const warn = page.getByTestId('status-strip').getByTestId('write-warning');
  await expect(warn).toBeVisible();
  await expect(warn).toHaveAttribute('data-state', 'acknowledged');
  await expect(warn).toContainText('acknowledged by an administrator');
  // The source still answers: the warning is not a block once someone has accepted it.
  await page.getByRole('link', { name: 'Alerts', exact: true }).click();
  await expect(page.getByRole('link', { name: /^ALT-/ }).first()).toBeVisible();
});

test('a source without write access shows no warning, and the strip states the model and masking', async ({ page }) => {
  await signedIn(page);
  await page.goto('/');
  const strip = page.getByTestId('status-strip');
  await expect(strip).toContainText('scripted test model');
  await expect(strip).toContainText('Masking: tokens by default');
  await expect(strip.getByTestId('write-warning')).toHaveCount(0);
});

test('a missing or wrong token gives a clear message and no data', async ({ page }) => {
  await page.goto('/alerts');
  await expect(page.getByRole('alert')).toContainText(/Not signed in|token/i);
  await page.addInitScript(() => sessionStorage.setItem('ella.token', 'not-the-token'));
  await page.reload();
  await expect(page.getByRole('alert')).toContainText(/not accepted|Not signed in/i);
  await expect(page.getByRole('link', { name: /^ALT-/ })).toHaveCount(0);
});

test('signing in with the token box unlocks the screens', async ({ page }) => {
  await page.goto('/alerts');
  await page.getByRole('button', { name: 'Sign in' }).click();
  await page.getByLabel('API token').fill(process.env.ELLA_E2E_TOKEN as string);
  await page.getByRole('button', { name: 'Save token' }).click();
  await page.reload();
  await expect(page.getByRole('link', { name: /^ALT-/ }).first()).toBeVisible();
});

test('the status strip says free text is withheld when no redactor is qualified', async ({ page }) => {
  await signedIn(page);
  await page.goto('/');
  await expect(page.getByTestId('free-text-strip')).toContainText(/withheld/i);
});

test('an administrator revokes and re-acknowledges write access, and a viewer only sees it', async ({ page, browser }) => {
  await signedIn(page);
  await page.goto(`http://127.0.0.1:${PORTS.webWritable}/`);
  await page.getByTestId('write-warning').getByRole('button', { name: /^Review write access/ }).click();
  const panel = page.getByTestId('write-access-panel');
  await expect(panel).toBeVisible();
  await expect(panel.getByTestId('write-state')).toContainText('Acknowledged');
  await expect(panel.getByTestId('grant-object').first()).not.toBeEmpty();
  await expect(panel.getByTestId('ack-record')).toContainText(/fingerprint/);
  const scan = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(scan.violations.map((v) => v.id)).toEqual([]);

  // A viewer sees the state and no controls.
  const ctx = await browser.newContext();
  const v = await ctx.newPage();
  await signedIn(v, process.env.ELLA_E2E_VIEWER_TOKEN as string);
  await v.goto(`http://127.0.0.1:${PORTS.webWritable}/sources`);
  await expect(v.getByTestId('write-access-panel')).toContainText(/Only an administrator can acknowledge or revoke/);
  await expect(v.getByRole('button', { name: /Revoke acknowledgement|Acknowledge write access/ })).toHaveCount(0);
  await ctx.close();

  // Revoke: the source is blocked at once and the strip says so.
  await panel.getByRole('button', { name: 'Revoke acknowledgement' }).click();
  await panel.getByLabel('Reason for revoking').fill('rotating the account');
  await panel.getByRole('button', { name: 'Revoke acknowledgement' }).click();
  await expect(panel).toHaveAttribute('data-state', 'blocked');
  await expect(page.getByTestId('write-warning')).toHaveAttribute('data-state', 'blocked');

  // Acknowledge again, by keyboard, with a reason and a short expiry. The record is restored for the other tests.
  await panel.getByLabel('Reason', { exact: true }).fill('the e2e warehouse file is writable on purpose');
  await panel.getByLabel(/Expires after/).fill('30');
  await panel.getByRole('checkbox').check();
  await panel.getByRole('button', { name: 'Acknowledge write access' }).press('Enter');
  await expect(panel).toHaveAttribute('data-state', 'acknowledged');
  await expect(page.getByTestId('write-warning')).toHaveAttribute('data-state', 'acknowledged');
  await expect(panel.getByTestId('ack-record')).toContainText(/Acknowledged by/);
});
