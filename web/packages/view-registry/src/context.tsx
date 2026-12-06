import { createContext, useContext, type ReactNode } from 'react';
import type { EvidenceMeta } from '@ella/ui';
import type { HandleRows } from './types';

export type RowsResult =
  | { status: 'loading' }
  | { status: 'error'; message: string }
  | { status: 'ok'; rows: Record<string, HandleRows> };

/** Where rows come from. The app backs this with GET /handles/{id}/rows under the user's token. */
export interface RowSource {
  useRows(handles: string[]): RowsResult;
  /** Edges and nodes around one node of a graph, from a read-only query. Absent when the API has none. */
  expand?(edgesHandle: string, node: string): Promise<{ nodes: HandleRows; edges: HandleRows }>;
}

const RowsCtx = createContext<RowSource | null>(null);

export function RowSourceProvider({ source, children }: { source: RowSource; children: ReactNode }) {
  return <RowsCtx.Provider value={source}>{children}</RowsCtx.Provider>;
}

export function useRowSource(): RowSource {
  const s = useContext(RowsCtx);
  if (!s) throw new Error('RowSourceProvider is missing');
  return s;
}

export interface EvidenceApi {
  meta(id: string): EvidenceMeta;
  open(id: string): void;
}

const EvCtx = createContext<EvidenceApi>({ meta: (id) => ({ id }), open: () => {} });

export function EvidenceProvider({ api, children }: { api: EvidenceApi; children: ReactNode }) {
  return <EvCtx.Provider value={api}>{children}</EvCtx.Provider>;
}

export function useEvidence(): EvidenceApi {
  return useContext(EvCtx);
}
