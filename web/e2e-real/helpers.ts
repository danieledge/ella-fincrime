import { spawnSync } from 'node:child_process';
import { expect, type Page } from '@playwright/test';
import { PORTS } from './ports';

export const token = () => {
  const t = process.env.ELLA_E2E_TOKEN;
  if (!t) throw new Error('ELLA_E2E_TOKEN is not set; global-setup did not run');
  return t;
};

export const approverToken = () => {
  const t = process.env.ELLA_E2E_APPROVER_TOKEN;
  if (!t) throw new Error('ELLA_E2E_APPROVER_TOKEN is not set; global-setup did not run');
  return t;
};

export const reviewerToken = () => {
  const t = process.env.ELLA_E2E_REVIEWER_TOKEN;
  if (!t) throw new Error('ELLA_E2E_REVIEWER_TOKEN is not set; global-setup did not run');
  return t;
};

/** Puts a token in the tab's session storage before the app loads, the way the sign-in box does. */
export async function signedIn(page: Page, tok = token()) {
  await page.addInitScript((t) => sessionStorage.setItem('ella.token', t), tok);
}

export const apiUrl = (path: string, port = PORTS.api) => `http://127.0.0.1:${port}${path}`;

/** Runs a read-only SQL query on the synthetic warehouse, as an independent check on what the API returned. */
export function oracle(sql: string): unknown[][] {
  const file = process.env.ELLA_E2E_WAREHOUSE;
  if (!file) throw new Error('ELLA_E2E_WAREHOUSE is not set');
  const py = 'import sqlite3,sys,json\ndb=sqlite3.connect("file:"+sys.argv[1]+"?mode=ro",uri=True)\nprint(json.dumps(db.execute(sys.argv[2]).fetchall()))';
  const r = spawnSync('python3', ['-I', '-c', py, file, sql], { encoding: 'utf8' });
  if (r.status !== 0) throw new Error(r.stderr);
  return JSON.parse(r.stdout) as unknown[][];
}

/** Asks a question on the home screen and waits for the answer to finish. */
export async function ask(page: Page, q: string) {
  await page.getByLabel('Your question').fill(q);
  await page.getByRole('button', { name: 'Ask', exact: true }).click();
  await expect(page.getByRole('article', { name: `Question: ${q}` })).toBeVisible();
}
