import { defineConfig } from 'vitest/config';

export default defineConfig({
    test: {
    environment: 'jsdom',
    setupFiles: ['./test-setup.ts'],
    include: ['app/src/**/*.test.{ts,tsx}', 'packages/*/src/**/*.test.{ts,tsx}'],
    css: false,
  },
});
