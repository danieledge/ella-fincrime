import { expect, test } from '@playwright/test';
import { signedIn } from './helpers';

test('triage: the assistant view is not in the page until the analyst has recorded their own', async ({ page }) => {
  await signedIn(page);
  await page.goto('/alerts');
  // Third alert: the axe spec runs on the second, and a run is kept once made.
  await page.getByRole('link', { name: /^ALT-/ }).nth(2).click();
  const ran = page.waitForResponse((r) => r.url().includes('/run') && r.request().method() === 'POST');
  await page.getByRole('button', { name: 'Run the assistant' }).click();
  // The reply to the run has no recommendation in it: the server holds it back, not just the screen.
  const body = (await (await ran).json()) as { recommendation: unknown; revealed: boolean };
  expect(body.recommendation).toBeNull();
  expect(body.revealed).toBe(false);
  await expect(page.getByRole('tablist', { name: 'Evidence views' })).toBeVisible();

  // Hidden: not in the DOM, and not in the workspace reply either.
  const hidden = page.getByTestId('rec-hidden');
  await expect(hidden).toBeVisible();
  expect(await page.content()).not.toContain('Suggested disposition');
  await expect(page.getByRole('region', { name: 'Assistant recommendation' })).toHaveCount(0);

  // A view with no reason is not accepted.
  await page.getByRole('radio', { name: /Escalate/ }).check({ force: true });
  await expect(page.getByRole('button', { name: /Record my view/ })).toHaveAttribute('aria-disabled', 'true');
  await page.getByRole('radio', { name: /Escalate/ }).press('r');
  await expect(page.getByRole('region', { name: 'Assistant recommendation' })).toHaveCount(0);

  const reply = page.waitForResponse((r) => r.url().includes('/assessment') && r.request().method() === 'POST');
  await page.getByLabel('Reason, one line').fill('Rapid movement of funds');
  await page.getByRole('button', { name: /Record my view/ }).click();
  expect((await reply).status()).toBe(200);

  const rec = page.getByRole('region', { name: 'Assistant recommendation' });
  await expect(rec).toBeVisible();
  await expect(rec).toContainText('Suggested disposition');
  await expect(page.getByLabel('Reason, one line')).toBeDisabled();

  // Feedback: record it, then a note.
  const fb = page.getByRole('region', { name: 'Your decision on the recommendation' });
  await expect(fb).toBeVisible();
  if (await fb.getByLabel('Why do you differ?').count()) await fb.getByLabel('Why do you differ?').selectOption('policy_difference');
  else await fb.getByLabel('I reviewed independently').check();
  await fb.getByRole('button', { name: 'Record my feedback' }).click();
  await expect(page.getByTestId('feedback-recorded')).toBeVisible();

  await page.getByLabel(/Add a note/).fill('Checked the counterparties.');
  await page.getByRole('button', { name: 'Add note' }).click();
  await expect(page.getByText('Checked the counterparties.')).toBeVisible();

  // Opening an evidence item shows the stored record, masked, with its integrity check.
  await page.getByRole('tab', { name: 'Records' }).click();
  await page.getByRole('table', { name: 'Evidence items' }).getByRole('button').first().click();
  const drawer = page.getByTestId('evidence-drawer');
  await expect(drawer.getByTestId('evidence-intact')).toContainText('Yes');
});
