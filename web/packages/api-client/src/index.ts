export * from './types';
export * from './sources';
export { createRealClient, type RealOptions } from './real';
export { createMockClient, type MockOptions } from './mock/client';
export { parsePage, toHandleRows } from './rows';
import type { ApiClient } from './types';
import { createMockClient } from './mock/client';
import { createRealClient } from './real';

export interface ClientConfig {
  mode: 'mock' | 'real';
  baseUrl: string;
  getToken: () => string | null;
}

/** One switch: mock fixtures (offline) or the real API. */
export function createClient(cfg: ClientConfig): ApiClient {
  return cfg.mode === 'real' ? createRealClient({ baseUrl: cfg.baseUrl, getToken: cfg.getToken }) : createMockClient();
}
export { EVIDENCE_TOOLS } from './mock/data';
