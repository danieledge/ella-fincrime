import { expect, test } from '@playwright/test';
import { PORTS } from './ports';
import { signedIn } from './helpers';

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
