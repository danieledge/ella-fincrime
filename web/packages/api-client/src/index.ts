export * from './types';
export * from './sources';
export * from './explore';
export { createRealClient, type RealOptions } from './real';
export { createMockClient, type MockOptions } from './mock/client';
export { MOCK_ROLES, MOCK_WHO, type MockRole, type MockWho } from './mock/who';
export { parsePage, toHandleRows } from './rows';
import type { ApiClient } from './types';
import { createMockClient } from './mock/client';
import type { MockWho } from './mock/who';
import { createRealClient } from './real';

export interface ClientConfig {
  mode: 'mock' | 'real';
  baseUrl: string;
  getToken: () => string | null;
  /** Mock mode only: who is acting, asked at each call. */
  mockWho?: () => MockWho;
}

/** One switch: mock fixtures (offline) or the real API. */
export function createClient(cfg: ClientConfig): ApiClient {
  return cfg.mode === 'real' ? createRealClient({ baseUrl: cfg.baseUrl, getToken: cfg.getToken }) : createMockClient({ who: cfg.mockWho });
}
export { EVIDENCE_TOOLS } from './mock/data';
