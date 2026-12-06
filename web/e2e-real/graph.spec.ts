import { expect, test } from '@playwright/test';
import { signedIn } from './helpers';

test('link analysis draws the server graph and expands a node with a read-only query', async ({ page }) => {
  await signedIn(page);
  const posts: string[] = [];
  page.on('request', (r) => {
    if (r.method() !== 'GET' && r.method() !== 'POST') throw new Error(`unexpected ${r.method()} ${r.url()}`);
    if (r.method() === 'POST' && r.url().includes('/neighbours')) posts.push(r.url());
  });
  await page.goto('/explore/graph');
  const graph = page.getByTestId('graph-view');
  await expect(graph).toBeVisible();
  const counts = async () => {
    const m = /(\d+) nodes, (\d+) links/.exec(await graph.innerText());
    return { nodes: Number(m?.[1]), links: Number(m?.[2]) };
  };
  const before = await counts();
  expect(before.nodes).toBeGreaterThan(0);

  // Select an account node and expand it.
  await graph.getByRole('button', { name: /^Account / }).first().click();
  await page.getByRole('button', { name: 'Expand links' }).click();
  await expect(page.getByText(/has \d+ links? in the data/)).toBeVisible();
  expect(posts).toHaveLength(1);
  const after = await counts();
  expect(after.nodes).toBeGreaterThanOrEqual(before.nodes);
  expect(after.links).toBeGreaterThanOrEqual(before.links);
  expect(after.nodes + after.links).toBeGreaterThan(before.nodes + before.links);
});
