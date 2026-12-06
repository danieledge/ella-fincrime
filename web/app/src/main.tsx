import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { RouterProvider } from '@tanstack/react-router';
import '@ella/ui/styles.css';
import './styles/app.css';
import { ApiProvider, useApi, useRowSource } from './api';
import { RowSourceProvider } from '@ella/view-registry';
import { router } from './router';

const queryClient = new QueryClient();

function WithRows({ children }: { children: React.ReactNode }) {
  useApi();
  return <RowSourceProvider source={useRowSource()}>{children}</RowSourceProvider>;
}

createRoot(document.getElementById('root') as HTMLElement).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <ApiProvider>
        <WithRows>
          <RouterProvider router={router} />
        </WithRows>
      </ApiProvider>
    </QueryClientProvider>
  </StrictMode>,
);
