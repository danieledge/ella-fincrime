import { createRootRoute, createRoute, createRouter, lazyRouteComponent, type RouterHistory } from '@tanstack/react-router';
import { AppShell } from './components/AppShell';
import { Placeholder } from './screens/Placeholder';

// Each screen is its own chunk, so the first page does not carry the code of screens that may never
// be opened. The shell and the placeholders stay in the entry chunk.

const root = createRootRoute({ component: AppShell });

const home = createRoute({ getParentRoute: () => root, path: '/', component: lazyRouteComponent(() => import('./screens/Home'), 'Home') });
const alerts = createRoute({ getParentRoute: () => root, path: '/alerts', component: lazyRouteComponent(() => import('./screens/Alerts'), 'Alerts') });
const triage = createRoute({ getParentRoute: () => root, path: '/alerts/$alertId', component: lazyRouteComponent(() => import('./screens/Triage'), 'Triage') });
const explore = createRoute({
  getParentRoute: () => root,
  path: '/explore',
  component: lazyRouteComponent(() => import('./screens/Explore'), 'ExploreData'),
  validateSearch: (s: Record<string, unknown>): { handle?: string } => ({
    handle: typeof s.handle === 'string' ? s.handle : undefined,
  }),
});
const exploreGraph = createRoute({ getParentRoute: () => root, path: '/explore/graph', component: lazyRouteComponent(() => import('./screens/Explore'), 'ExploreGraph') });
const sources = createRoute({ getParentRoute: () => root, path: '/sources', component: lazyRouteComponent(() => import('./screens/Sources'), 'Sources') });
const investigations = createRoute({
  getParentRoute: () => root,
  path: '/investigations',
  component: () => (
    <Placeholder title="Investigations">
      Investigation workbenches are not built yet. Pin widgets on the Ask screen to keep evidence in view while you work.
    </Placeholder>
  ),
});
const governance = createRoute({
  getParentRoute: () => root,
  path: '/governance',
  component: () => (
    <Placeholder title="Governance">
      Governance dashboards are not built yet. They need validation and feedback endpoints, which the API does not have.
    </Placeholder>
  ),
});

const routeTree = root.addChildren([home, alerts, triage, explore, exploreGraph, sources, investigations, governance]);

export function createAppRouter(history?: RouterHistory) {
  return createRouter({ routeTree, defaultPreload: false, history });
}

export const router = createAppRouter();

declare module '@tanstack/react-router' {
  interface Register {
    router: typeof router;
  }
}
