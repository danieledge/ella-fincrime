import { expect, test } from '@playwright/test';

// The whole triage flow without a mouse: queue, open, record a view, reveal, evidence, note, copy.
test('triage by keyboard only', async ({ page, context }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write']);
  await page.goto('/alerts');
  await expect(page.getByRole('link', { name: 'ALT-0001' })).toBeVisible();

  // j, k move the active row; Enter opens it.
  await page.keyboard.press('j');
  await page.keyboard.press('k');
  await expect(page.getByRole('row', { name: /ALT-0001/ })).toHaveAttribute('aria-current', 'true');
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/\/alerts\/ALT-0001$/);
  await expect(page.getByRole('heading', { name: 'Supports suspicion' })).toBeVisible();

  // The recommendation is not in the page yet.
  await expect(page.getByRole('region', { name: 'Assistant recommendation' })).toHaveCount(0);
  await page.keyboard.press('r');
  await expect(page.getByRole('region', { name: 'Assistant recommendation' })).toHaveCount(0);

  // Tabs by shortcut.
  await page.keyboard.press('g');
  await expect(page.getByRole('tab', { name: 'Network' })).toHaveAttribute('aria-selected', 'true');
  await page.keyboard.press('t');
  await expect(page.getByRole('tab', { name: 'Timeline' })).toHaveAttribute('aria-selected', 'true');

  // Record a view with the arrow keys on the radio group, then a reason.
  await page.getByRole('radio', { name: /Escalate/ }).focus();
  await page.keyboard.press('ArrowDown'); // Recommend close
  await expect(page.getByRole('radio', { name: /Recommend close/ })).toBeChecked();
  await page.keyboard.press('Tab'); // out of the radio group
  await page.getByLabel('Reason, one line').focus();
  await page.keyboard.type('Pattern looks like payroll');
  // Single keys are off while typing: no tab switch happened for the letters t and g.
  await expect(page.getByRole('tab', { name: 'Timeline' })).toHaveAttribute('aria-selected', 'true');
  await page.getByRole('heading', { name: '3 Assessment' }).focus(); // leave the text field
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());

  await page.keyboard.press('r');
  const rec = page.getByRole('region', { name: 'Assistant recommendation' });
  await expect(rec).toBeVisible();
  await expect(rec).toContainText('Suggested disposition');
  await expect(page.getByRole('region', { name: 'Your decision on the recommendation' })).toContainText('Why do you differ?');

  // Evidence list opens with e and closes with Escape.
  await page.keyboard.press('e');
  const dlg = page.getByRole('dialog', { name: 'Evidence for this alert' });
  await expect(dlg).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(dlg).toBeHidden();

  // Note with n.
  await page.keyboard.press('n');
  await expect(page.getByLabel(/Add a note/)).toBeFocused();
  await page.keyboard.type('Check ADDR_003 with the branch');
  await page.getByRole('button', { name: 'Add note' }).focus();
  await page.keyboard.press('Enter');
  await expect(page.locator('[data-ink="human"]')).toContainText('Check ADDR_003 with the branch');

  // Copy rationale with c.
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
  await page.keyboard.press('c');
  const clip = await page.evaluate(() => navigator.clipboard.readText());
  expect(clip).toContain('Alert ALT-0001. Advisory draft, not a decision.');
  expect(clip).toContain('Assistant suggestion: Escalate.');

  // Chord navigation back to the queue.
  await page.keyboard.press('g');
  await page.keyboard.press('a');
  await expect(page).toHaveURL(/\/alerts$/);
});

test('ask by keyboard: slash focuses the box and Ctrl+Enter sends', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('button', { name: 'Show the flows through ACCT_A' })).toBeVisible();
  await page.keyboard.press('/');
  await expect(page.getByLabel('Your question')).toBeFocused();
  await page.keyboard.type('Show the flows through ACCT_A');
  await page.keyboard.press('Control+Enter');
  await expect(page.getByRole('region', { name: /Flow of funds/ })).toBeVisible();
  await page.getByLabel('Your question').blur();
  await page.keyboard.press('?');
  await expect(page.getByRole('dialog', { name: 'Keyboard shortcuts' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toHaveCount(0);
});

test('graph by keyboard: arrows move between nodes, t toggles the list', async ({ page }) => {
  await page.goto('/explore/graph');
  await expect(page.getByTestId('graph-view')).toBeVisible();
  const first = page.getByRole('button', { name: /PERSON_001, 2 links/ });
  await first.focus();
  await page.keyboard.press('ArrowRight');
  const second = await page.evaluate(() => document.activeElement?.getAttribute('aria-label'));
  expect(second).not.toContain('PERSON_001');
  await page.keyboard.press('Enter');
  await expect(page.locator('[aria-pressed="true"][data-node]')).toHaveCount(1);
  await page.keyboard.press('t');
  await expect(page.getByRole('table', { name: 'Links' })).toBeVisible();
});
