import { defineConfig } from '@playwright/test';

// Uses the Playwright Chromium in ~/.cache/ms-playwright. Set ELLA_E2E_CHANNEL=chrome to use the system Chrome instead.
const channel = process.env.ELLA_E2E_CHANNEL ?? '';

export default defineConfig({
  testDir: 'e2e',
  outputDir: 'test-results',
  reporter: [['list']],
  use: {
    baseURL: 'http://127.0.0.1:5173',
    ...(channel ? { channel } : {}),
    viewport: { width: 1440, height: 900 },
    launchOptions: { args: ['--no-proxy-server'] },
  },
  webServer: {
    command: 'npm run dev -w @ella/app -- --host 127.0.0.1 --port 5173 --strictPort',
    url: 'http://127.0.0.1:5173',
    reuseExistingServer: true,
    timeout: 60_000,
    env: { VITE_ELLA_API_MODE: 'mock' },
  },
});
