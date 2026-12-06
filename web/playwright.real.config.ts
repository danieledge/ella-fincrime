import { defineConfig } from '@playwright/test';
import { PORTS } from './e2e-real/ports';

// End to end against the real API. The servers are started by global-setup.ts: a synthetic world, the
// API with the scripted fake model, and the web dev server in real mode. Nothing here is a secret:
// the bearer token is made fresh for each run and handed to the tests through the environment.
const channel = process.env.ELLA_E2E_CHANNEL ?? '';

export default defineConfig({
  testDir: 'e2e-real',
  outputDir: 'test-results-real',
  reporter: [['list']],
  workers: 1,
  timeout: 60_000,
  expect: { timeout: 15_000 },
  globalSetup: './e2e-real/global-setup.ts',
  use: {
    baseURL: `http://127.0.0.1:${PORTS.web}`,
    ...(channel ? { channel } : {}),
    viewport: { width: 1440, height: 900 },
    launchOptions: { args: ['--no-proxy-server'] },
  },
});
