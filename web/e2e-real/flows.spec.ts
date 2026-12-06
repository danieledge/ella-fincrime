import { expect, test } from '@playwright/test';
import { apiUrl, ask, oracle, signedIn, token } from './helpers';

test.describe('ambiguity and follow-ups, against the real API', () => {
  test.beforeEach(async ({ page }) => signedIn(page));

  test('an ambiguous term asks which meaning, and the answer carries on with the one chosen', async ({ page, request }) => {
    await page.goto('/');
    await ask(page, 'show me 5 gold customers');
    const group = page.getByRole('group', { name: /Which meaning of gold/ });
    await expect(group).toBeVisible();
    await expect(group.getByRole('button', { name: /^Use "gold member"/ })).toBeVisible();
    await expect(group.getByRole('button', { name: /^Use "gold tier"/ })).toBeVisible();
    // Nothing has run yet, so there is no table until a meaning is chosen.
    await expect(page.getByRole('table')).toHaveCount(0);

    await group.getByRole('button', { name: /^Use "gold tier"/ }).click();
    await expect(page.getByRole('table').first()).toBeVisible();
    await expect(page.getByRole('group', { name: /Which meaning of gold/ })).toHaveCount(0);
    const panel = page.getByRole('complementary', { name: 'How this was answered' });
    await expect(panel.getByTestId('concept-pins')).toContainText('gold_tier, version 1 (shared)');
    await expect(panel.getByTestId('concept-pins')).not.toContainText('gold_member');

    // The rows are the gold tier ones (segment W2), checked against the warehouse.
    const href = await page.getByRole('link', { name: 'Explorer' }).first().getAttribute('href');
    const handle = /handle=(h_[0-9a-z]+)/.exec(href ?? '')?.[1] as string;
    const raw = (await (await request.get(apiUrl(`/handles/${handle}/rows?view=raw&limit=200`), { headers: { Authorization: `Bearer ${token()}` } })).json()) as { rows: { customer_id: string }[] };
    expect(raw.rows.length).toBeGreaterThan(0);
    const ids = raw.rows.map((r) => `'${r.customer_id}'`).join(',');
    const codes = oracle(`SELECT DISTINCT segment_code FROM customers WHERE customer_id IN (${ids})`);
    expect(codes).toEqual([['W2']]);
  });

  test('a follow-up asks for those as a graph and gets one', async ({ page }) => {
    await page.goto('/');
    await ask(page, 'show me 5 wholesale customers');
    await expect(page.getByRole('table').first()).toBeVisible();
    await page.getByRole('button', { name: 'Show those as a graph' }).click();
    await expect(page.getByTestId('graph-view')).toBeVisible();
    await expect(page.getByTestId('graph-view')).toContainText(/\d+ nodes, \d+ links/);
  });
});
