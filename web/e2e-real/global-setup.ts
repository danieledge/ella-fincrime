import { spawn, spawnSync, type ChildProcess } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { chmodSync, cpSync, mkdirSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { PORTS } from './ports';

const here = dirname(fileURLToPath(import.meta.url));
const repo = resolve(here, '../..');
const web = resolve(here, '..');

function digest(token: string): string {
  const r = spawnSync('uv', ['run', 'python', '-m', 'ella_api.auth'], { cwd: repo, input: token, encoding: 'utf8' });
  if (r.status !== 0) throw new Error(`could not hash the token: ${r.stderr}`);
  return r.stdout.trim();
}

async function waitFor(url: string, label: string, headers?: Record<string, string>) {
  const end = Date.now() + 120_000;
  for (;;) {
    try {
      const res = await fetch(url, { headers });
      if (res.ok) return;
    } catch {
      /* not up yet */
    }
    if (Date.now() > end) throw new Error(`timed out waiting for ${label} at ${url}`);
    await new Promise((r) => setTimeout(r, 500));
  }
}

function start(cmd: string, args: string[], cwd: string, env: Record<string, string>): ChildProcess {
  const p = spawn(cmd, args, { cwd, env: { ...process.env, ...env }, detached: true, stdio: 'ignore' });
  p.unref();
  return p;
}

/** Starts both API instances and both web servers. Returns the teardown. */
export default async function globalSetup() {
  const root = mkdtempSync(join(tmpdir(), 'ella-e2e-'));
  const base = join(root, 'base');
  const gen = spawnSync('uv', ['run', 'python', '-m', 'ella_synth', '--seed', '7', '--out', join(base, 'synth')], { cwd: repo, encoding: 'utf8' });
  if (gen.status !== 0) throw new Error(`could not generate the synthetic world: ${gen.stderr}`);

  // The tokens are made here, for this run only. The API keeps a digest; the tests get the value.
  const token = randomBytes(24).toString('hex');
  const viewerToken = randomBytes(24).toString('hex');
  // Two more people for the four-eyes steps: the approver of a mapping cannot be the person who started the run or decided on any mapping, so one reviews and a third approves.
  const approverToken = randomBytes(24).toString('hex');
  const reviewerToken = randomBytes(24).toString('hex');
  const tokens = `e2e:admin+approver:${digest(token)},e2e-viewer:viewer:${digest(viewerToken)},e2e-reviewer:investigator:${digest(reviewerToken)},e2e-approver:investigator+approver:${digest(approverToken)}`;
  process.env.ELLA_E2E_TOKEN = token;
  process.env.ELLA_E2E_VIEWER_TOKEN = viewerToken;
  process.env.ELLA_E2E_APPROVER_TOKEN = approverToken;
  process.env.ELLA_E2E_REVIEWER_TOKEN = reviewerToken;
  process.env.ELLA_E2E_WAREHOUSE = join(root, 'a', 'synth', 'warehouse.sqlite');

  const dirA = join(root, 'a');
  const dirB = join(root, 'b');
  cpSync(base, dirA, { recursive: true });
  cpSync(base, dirB, { recursive: true });
  // The warehouse file in B can be written by group and others, which the connector reports as write access.
  chmodSync(join(dirB, 'synth', 'warehouse.sqlite'), 0o666);
  mkdirSync(join(dirA, 'store'), { recursive: true });

  const apiEnv = (dir: string) => ({ ELLA_API_TOKENS: tokens, ELLA_EXPLORE_DEMO: '1', ELLA_EXPLORE_SCRIPTED_DELAY_S: '0.2', ELLA_DATA_DIR: dir, ELLA_DEMO_CONCEPTS: '1', ELLA_SHADOW_MIN_COMPARED: '3', ELLA_SHADOW_SAMPLE_RATE: '1' });
  const procs: ChildProcess[] = [];
  const stop = () => {
    for (const p of procs) {
      try {
        if (p.pid) process.kill(-p.pid, 'SIGTERM');
      } catch {
        /* already gone */
      }
    }
    rmSync(root, { recursive: true, force: true });
  };
  try {
    const api = (port: number, dir: string) =>
      start('uv', ['run', 'uvicorn', 'ella_api.app:app_factory', '--factory', '--host', '127.0.0.1', '--port', String(port)], repo, apiEnv(dir));
    procs.push(api(PORTS.api, dirA), api(PORTS.apiWritable, dirB));
    await waitFor(`http://127.0.0.1:${PORTS.api}/healthz`, 'the API');
    await waitFor(`http://127.0.0.1:${PORTS.apiWritable}/healthz`, 'the second API');

    // Acknowledge the warning on B as an administrator, with exactly the privileges the finding lists.
    const auth = { Authorization: `Bearer ${token}` };
    const conns = (await (await fetch(`http://127.0.0.1:${PORTS.apiWritable}/connectors`, { headers: auth })).json()) as {
      id: string;
      state: string;
      privileges?: string[];
    }[];
    for (const c of conns.filter((x) => x.state === 'blocked')) {
      const res = await fetch(`http://127.0.0.1:${PORTS.apiWritable}/connectors/${c.id}/privilege-acknowledgement`, {
        method: 'POST',
        headers: { ...auth, 'Content-Type': 'application/json' },
        body: JSON.stringify({ reason: 'the e2e warehouse file is writable on purpose', privileges: c.privileges ?? [] }),
      });
      if (!res.ok) throw new Error(`could not acknowledge ${c.id}: ${res.status} ${await res.text()}`);
    }

    const vite = (port: number, apiPort: number) =>
      start('npm', ['run', 'dev', '-w', '@ella/app', '--', '--host', '127.0.0.1', '--port', String(port), '--strictPort', '--bypass-lock'], web, {
        VITE_ELLA_API_MODE: 'real',
        ELLA_API_URL: `http://127.0.0.1:${apiPort}`,
      });
    procs.push(vite(PORTS.web, PORTS.api), vite(PORTS.webWritable, PORTS.apiWritable));
    await waitFor(`http://127.0.0.1:${PORTS.web}/`, 'the web server');
    await waitFor(`http://127.0.0.1:${PORTS.webWritable}/`, 'the second web server');
  } catch (e) {
    stop();
    throw e;
  }

  return stop;
}
