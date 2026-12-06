import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';
import { fileURLToPath } from 'node:url';

const repoRoot = fileURLToPath(new URL('../..', import.meta.url));

// Dev proxy: the browser calls /api/..., the dev server forwards to ELLA_API_URL.
// This avoids CORS in development. In production the API gateway serves the static bundle.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '');
  const target = env.ELLA_API_URL || process.env.ELLA_API_URL;
  return {
    plugins: [react()],
    server: {
      // The view-spec JSON Schemas live in <repo>/schemas and are imported by the view registry.
      fs: { allow: [repoRoot] },
      proxy: target
        ? { '/api': { target, changeOrigin: true, rewrite: (p) => p.replace(/^\/api/, '') } }
        : undefined,
    },
    build: { sourcemap: true, chunkSizeWarningLimit: 900 },
  };
});
