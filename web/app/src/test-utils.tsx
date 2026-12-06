import { render } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { RouterProvider, createMemoryHistory } from '@tanstack/react-router';
import { createMockClient, MOCK_WHO } from '@ella/api-client';
import type { MockRole } from './config';
import { useSession } from './state/session';
import { RowSourceProvider } from '@ella/view-registry';
import { ApiProvider, useRowSource } from './api';
import { createAppRouter } from './router';
import { resetAskForTests } from './state/ask';
import { useTriage } from './state/triage';

function Rows({ children }: { children: React.ReactNode }) {
  return <RowSourceProvider source={useRowSource()}>{children}</RowSourceProvider>;
}

/** Whole app on the mock client with no delays, starting at `path`. */
export function renderApp(path = '/', role: MockRole = 'admin') {
  useSession.getState().setMockRole(role);
  resetAskForTests();
  useTriage.setState({ drafts: {}, opened: [] });
  const client = createMockClient({ delayMs: 0, who: () => MOCK_WHO[useSession.getState().mockRole] });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createAppRouter(createMemoryHistory({ initialEntries: [path] }));
  const utils = render(
    <QueryClientProvider client={qc}>
      <ApiProvider client={client}>
        <Rows>
          <RouterProvider router={router} />
        </Rows>
      </ApiProvider>
    </QueryClientProvider>,
  );
  return { ...utils, router };
}
