import { expect, test, type Page } from '@playwright/test';
import { apiUrl, ask, oracle, signedIn, token } from './helpers';

const WHOLESALE = "SELECT customer_id FROM customers WHERE segment_code IN ('W1','W2') AND status <> 'closed' ORDER BY customer_id LIMIT 5";

async function handleOf(page: Page): Promise<string> {
  const href = await page.getByRole('link', { name: 'Explorer' }).first().getAttribute('href');
  const h = /handle=(h_[0-9a-z]+)/.exec(href ?? '')?.[1];
  if (!h) throw new Error(`no handle in ${href}`);
  return h;
}

test.describe('ask, against the real API', () => {
  test.beforeEach(async ({ page }) => signedIn(page));

  test('"show me 5 wholesale customers" gives a table whose rows match the SQL oracle', async ({ page, request }) => {
    await page.goto('/');
    await ask(page, 'show me 5 wholesale customers');
    const table = page.getByRole('table').first();
    await expect(table.getByRole('row')).toHaveCount(6); // header and five rows

    const handle = await handleOf(page);
    const auth = { Authorization: `Bearer ${token()}` };
    // What the screen shows is masked. Compare it with the masked rows, and the raw rows with the oracle.
    const masked = (await (await request.get(apiUrl(`/handles/${handle}/rows?limit=200`), { headers: auth })).json()) as { rows: Record<string, string>[] };
    const raw = (await (await request.get(apiUrl(`/handles/${handle}/rows?view=raw&limit=200`), { headers: auth })).json()) as { rows: Record<string, string>[] };
    const expected = oracle(WHOLESALE).map((r) => String(r[0]));
    expect(raw.rows.map((r) => r.customer_id)).toEqual(expected);
    expect(expected).toHaveLength(5);

    const shown = await table.evaluate((t) => {
      const heads = [...t.querySelectorAll('thead th')].map((h) => (h.textContent ?? '').toLowerCase());
      const col = heads.findIndex((h) => h.includes('customer'));
      return [...t.querySelectorAll('tbody tr')].map((r) => (r.querySelectorAll('td')[col]?.textContent ?? '').trim());
    });
    expect(shown).toEqual(masked.rows.map((r) => r.customer_id));
    for (const id of expected) expect(await page.locator('main').innerText()).not.toContain(id);
  });

  test('the "How this was answered" panel names the concept and its version', async ({ page }) => {
    await page.goto('/');
    await ask(page, 'show me 5 wholesale customers');
    const panel = page.getByRole('complementary', { name: 'How this was answered' });
    await expect(panel.getByTestId('concept-pins')).toContainText('wholesale_customer, version 1 (shared)');
    await expect(panel.getByText('Read-only query')).toBeVisible();
    await expect(panel).toContainText('SELECT');
  });
});
