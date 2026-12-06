/** Build-time switches. Nothing secret lives here; the bearer token is typed in at run time. */
export const config = {
  mode: (import.meta.env.VITE_ELLA_API_MODE === 'real' ? 'real' : 'mock') as 'mock' | 'real',
  baseUrl: import.meta.env.VITE_ELLA_API_URL || '/api',
  /** Fixed in the mock so screens and tests are reproducible. */
  mockAsOf: '2026-03-14 10:42',
  modelTier: 'T1',
};
