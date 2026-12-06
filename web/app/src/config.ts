/** Build-time switches. Nothing secret lives here; the bearer token is typed in at run time. */
export const config = {
  mode: (import.meta.env.VITE_ELLA_API_MODE === 'real' ? 'real' : 'mock') as 'mock' | 'real',
  baseUrl: import.meta.env.VITE_ELLA_API_URL || '/api',
  /** Fixed in the mock so screens and tests are reproducible. */
  mockAsOf: '2026-03-14 10:42',
  modelTier: 'T1',
};

const ROLES = ['viewer', 'investigator', 'approver', 'admin'] as const;
export type MockRole = (typeof ROLES)[number];

/** The role the offline mock starts as. `?mockRole=viewer` in the address picks one; the sign-in box changes it later. */
export function initialMockRole(): MockRole {
  try {
    const r = new URLSearchParams(window.location.search).get('mockRole');
    return (ROLES as readonly string[]).includes(r ?? '') ? (r as MockRole) : 'admin';
  } catch {
    return 'admin';
  }
}
