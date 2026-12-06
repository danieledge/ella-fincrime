import { createContext, useContext, useMemo, type ReactNode } from 'react';
import { useQueries } from '@tanstack/react-query';
import { createClient, MOCK_WHO, type ApiClient } from '@ella/api-client';
import type { HandleRows, RowSource, RowsResult } from '@ella/view-registry';
import { config } from './config';
import { useSession } from './state/session';

const ApiCtx = createContext<ApiClient | null>(null);

export function ApiProvider({ client, children }: { client?: ApiClient; children: ReactNode }) {
  const api = useMemo(
    () =>
      client ??
      createClient({
        mode: config.mode,
        baseUrl: config.baseUrl,
        getToken: () => useSession.getState().token,
        mockWho: () => MOCK_WHO[useSession.getState().mockRole],
      }),
    [client],
  );
  return <ApiCtx.Provider value={api}>{children}</ApiCtx.Provider>;
}

export function useApi(): ApiClient {
  const a = useContext(ApiCtx);
  if (!a) throw new Error('ApiProvider is missing');
  return a;
}

/** Rows by handle through react-query. Cached in memory only; nothing is persisted. */
export function useRowSource(): RowSource {
  const api = useApi();
  return useMemo<RowSource>(
    () => ({
      useRows(handles: string[]): RowsResult {
        // The handle list is fixed per spec, so the hook count is stable across renders of one widget.
        const results = useQueries({
          queries: handles.map((h) => ({
            queryKey: ['rows', api.mode, h],
            queryFn: ({ signal }: { signal: AbortSignal }) => api.rows(h, { signal }),
            staleTime: Infinity,
            gcTime: 5 * 60_000,
            retry: false,
          })),
        });
        const failed = results.find((r) => r.isError);
        if (failed) return { status: 'error', message: failed.error instanceof Error ? failed.error.message : 'unknown error' };
        if (results.some((r) => r.isPending)) return { status: 'loading' };
        const rows: Record<string, HandleRows> = {};
        results.forEach((r, i) => {
          if (r.data) rows[handles[i] as string] = r.data;
        });
        return { status: 'ok', rows };
      },
      // Runs a read-only query on the server for one node, then reads back the two new result sets.
      async expand(edgesHandle, node) {
        const r = await api.neighbours(edgesHandle, node);
        const [nodes, edges] = await Promise.all([api.rows(r.nodes), api.rows(r.edges)]);
        return { nodes, edges };
      },
    }),
    [api],
  );
}
