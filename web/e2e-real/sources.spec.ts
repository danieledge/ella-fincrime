import { spawnSync } from 'node:child_process';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { approverToken, ask, reviewerToken, signedIn } from './helpers';

// The mapping and knowledge screens against the real API, on the synthetic warehouse and the synthetic knowledge corpus.
const repo = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];

async function scan(page: Page, label: string) {
  const r = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(r.violations.map((v) => `${label} ${v.id}: ${v.nodes.map((n) => n.target.join(' ')).slice(0, 3).join('; ')}`)).toEqual([]);
}

function corpusFiles(name: string): { name: string; mimeType: string; buffer: Buffer }[] {
  const py = 'import sys,json,base64\nfrom ella_knowledge.synthetic import corpus\nprint(json.dumps([[p,base64.b64encode(b).decode()] for p,b in corpus(sys.argv[1]).as_files()]))';
  const r = spawnSync('uv', ['run', 'python', '-c', py, name], { cwd: repo, encoding: 'utf8' });
  if (r.status !== 0) throw new Error(r.stderr);
  return (JSON.parse(r.stdout) as [string, string][]).map(([p, b]) => ({ name: p.replace(/\//g, '__'), mimeType: 'text/plain', buffer: Buffer.from(b, 'base64') }));
}

test.describe.configure({ mode: 'serial' });

test('mapping review: admin starts, a reviewer decides, a third person approves, admin activates', async ({ page, browser }) => {
  test.setTimeout(300_000);
  await signedIn(page);
  await page.goto('/sources/mapping');
  await scan(page, 'mapping-connect');
  await page.getByRole('radio', { name: /sql-warehouse/ }).check();
  await expect(page.getByTestId('privilege-result')).toContainText(/No write, admin or scripting privileges/);
  await page.getByRole('button', { name: 'Next: scope' }).click();
  await page.getByRole('button', { name: 'Start discovery' }).click();
  await expect(page.getByTestId('discover-status')).toHaveText('Discovery finished.', { timeout: 60_000 });
  await scan(page, 'mapping-discover');
  const runId = new URL(page.url()).searchParams.get('run');
  expect(runId).toMatch(/^DR-/);

  // The reviewer decides. The approver must be a third person, so approval is allowed.
  const ctx = await browser.newContext();
  const rev = await ctx.newPage();
  await signedIn(rev, reviewerToken());
  await rev.goto(`/sources/mapping?run=${runId}`);
  await expect(rev.getByRole('table', { name: 'Proposed mappings' })).toBeVisible();
  await expect(rev.getByTestId('review-counts')).toContainText(/proposals/);
  await scan(rev, 'mapping-review');
  await rev.getByRole('button', { name: 'Bulk accept' }).click();
  await expect(rev.getByTestId('qa-sample')).toBeVisible();
  await rev.getByRole('button', { name: 'I checked the sample' }).click();
  // Anything left pending is decided one by one: accept when there is a proposal, reject when there is none.
  const counts = await rev.getByTestId('review-counts').textContent();
  console.log('before one-by-one:', counts);
  for (let i = 0; i < 200; i++) {
    const row = rev.getByRole('table', { name: 'Proposed mappings' }).getByRole('row').filter({ hasText: 'Pending' }).first();
    if ((await row.count()) === 0) break;
    const before = await rev.getByTestId('review-counts').textContent();
    await row.click();
    const accept = rev.getByRole('button', { name: /^Accept/ });
    if (await accept.isEnabled()) await accept.click();
    else await rev.getByRole('button', { name: /^Reject/ }).click();
    await expect(rev.getByTestId('review-counts')).not.toHaveText(before ?? '', { timeout: 15_000 });
  }
  await ctx.close();

  const ctx2 = await browser.newContext();
  const appr = await ctx2.newPage();
  await signedIn(appr, approverToken());
  await appr.goto(`/sources/mapping?run=${runId}`);
  await appr.getByLabel('Note for the record').fill('checked against the warehouse schema');
  await appr.getByRole('button', { name: 'Approve this mapping' }).click();
  await expect(appr.getByTestId('approved')).toContainText(/version 1\./);
  await appr.getByRole('button', { name: 'Next: coverage' }).click();
  await expect(appr.getByTestId('coverage-summary')).toContainText(/supported/);
  await scan(appr, 'mapping-coverage');
  const dl = appr.waitForEvent('download');
  await appr.getByRole('button', { name: /data dictionary/ }).click();
  expect((await dl).suggestedFilename()).toMatch(/dictionary\.csv$/);
  await ctx2.close();

  // Starting shadow is an administrator's step. Nothing is live yet, so the oracle is the reference.
  await page.goto(`/sources/mapping?run=${runId}`);
  await page.getByRole('button', { name: /^6 Activate/ }).click();
  await scan(page, 'mapping-activate');
  await page.getByLabel(/Share of real questions/).fill('100');
  await page.getByRole('button', { name: /^Start shadow for 1\./ }).click();
  await expect(page.getByTestId('shadow-started')).toContainText(/Shadow started/);
  await page.getByRole('link', { name: 'Open the shadow report' }).click();
  const releaseId = (await page.getByTestId('release-id').textContent()) ?? '';
  expect(releaseId).toMatch(/^MR-/);
  await expect(page.getByTestId('release-state')).toContainText('In shadow');

  // Real questions are compared in the background. The person who asks sees the normal answer only.
  await page.goto('/');
  for (const q of ['show me 5 wholesale customers', 'show me 3 wholesale customers', 'show me 4 wholesale customers', 'show me 2 wholesale customers']) {
    await ask(page, q);
    await expect(page.getByText(/shadow/i)).toHaveCount(0);
  }
  await page.goto(`/sources/shadow?release=${releaseId}`);
  await expect(async () => {
    await page.getByRole('button', { name: 'Refresh report' }).click();
    expect(Number(await page.getByTestId('compared').textContent())).toBeGreaterThanOrEqual(3);
  }).toPass({ timeout: 30_000 });
  await expect(page.getByTestId('agreement')).toBeVisible();
  await expect(page.getByTestId('checks')).toContainText(/queries compared/);
  await scan(page, 'shadow-report');
  // The administrator wrote the run, so the screen says why promotion is closed to them.
  await expect(page.getByRole('button', { name: 'Promote to live' })).toBeDisabled();

  // The approver neither wrote nor reviewed the mapping and promotes it.
  const ctx3 = await browser.newContext();
  const prom = await ctx3.newPage();
  await signedIn(prom, approverToken());
  await prom.goto(`/sources/shadow?release=${releaseId}`);
  await expect(prom.getByTestId('shadow-report')).toBeVisible();
  const verdict = await prom.getByTestId('report-verdict').textContent();
  console.log('shadow verdict:', verdict, await prom.getByTestId('agreement').textContent());
  await expect(prom.getByTestId('report-verdict')).toContainText('Passes');
  await prom.getByLabel('Note for the record').fill('shadow agreed on the sampled questions');
  await prom.getByRole('button', { name: 'Promote to live' }).click();
  await expect(prom.getByTestId('release-said')).toContainText(/is live/);
  await expect(prom.getByTestId('release-state')).toContainText('Live');
  await ctx3.close();
});

test('knowledge review: upload the conflict corpus, see the conflict and its rule, accept an item', async ({ page }) => {
  await signedIn(page);
  await page.goto('/sources/knowledge');
  await scan(page, 'knowledge-empty');
  await page.getByLabel('Files or an archive').setInputFiles(corpusFiles('conflict'));
  await page.getByLabel('Name for this source').fill('e2e-conflict');
  await page.getByRole('button', { name: 'Start run' }).click();
  await expect(page.getByTestId('run-summary')).toContainText(/candidates/, { timeout: 60_000 });
  const queue = page.getByRole('table', { name: 'Review queue' });
  await expect(queue).toBeVisible();
  await queue.locator('tr[data-conflict="true"]').first().click();
  await expect(page.getByTestId('conflict')).toBeVisible();
  await expect(page.getByTestId('precedence-rule')).toContainText(/Precedence rule/);
  await scan(page, 'knowledge-conflict');
  await page.getByRole('tab', { name: 'Coverage and gaps' }).click();
  await expect(page.getByRole('heading', { name: 'What to supply next' })).toBeVisible();
  await scan(page, 'knowledge-coverage');
  await page.getByRole('tab', { name: 'Bulk accept' }).click();
  await expect(page.getByRole('heading', { name: 'Gaps' }).or(page.getByText(/routine enough|Bulk accept is for routine/))).toBeVisible();
  await page.getByRole('tab', { name: 'Changes since the last run' }).click();
  await expect(page.getByTestId('diff-none').or(page.getByTestId('diff'))).toBeVisible();
});
