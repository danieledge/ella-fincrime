import { createRootRoute, createRoute, createRouter, lazyRouteComponent, type RouterHistory } from '@tanstack/react-router';
import { AppShell } from './components/AppShell';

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
const exploration = createRoute({ getParentRoute: () => root, path: '/exploration', component: lazyRouteComponent(() => import('./screens/Exploration'), 'Exploration') });
const exploreGraph = createRoute({ getParentRoute: () => root, path: '/explore/graph', component: lazyRouteComponent(() => import('./screens/Explore'), 'ExploreGraph') });
const sources = createRoute({
  getParentRoute: () => root,
  path: '/sources',
  component: lazyRouteComponent(() => import('./screens/Sources'), 'Sources'),
  validateSearch: (s: Record<string, unknown>): { connector?: string } => ({ connector: typeof s.connector === 'string' ? s.connector : undefined }),
});
const shadowRelease = createRoute({
  getParentRoute: () => root,
  path: '/sources/shadow',
  component: lazyRouteComponent(() => import('./screens/ShadowRelease'), 'ShadowRelease'),
  validateSearch: (s: Record<string, unknown>): { release?: string } => ({ release: typeof s.release === 'string' ? s.release : undefined }),
});
const mappingReview = createRoute({
  getParentRoute: () => root,
  path: '/sources/mapping',
  component: lazyRouteComponent(() => import('./screens/MappingReview'), 'MappingReview'),
  validateSearch: (s: Record<string, unknown>): { run?: string; connector?: string } => ({
    run: typeof s.run === 'string' ? s.run : undefined,
    connector: typeof s.connector === 'string' ? s.connector : undefined,
  }),
});
const knowledgeReview = createRoute({
  getParentRoute: () => root,
  path: '/sources/knowledge',
  component: lazyRouteComponent(() => import('./screens/KnowledgeReview'), 'KnowledgeReview'),
  validateSearch: (s: Record<string, unknown>): { run?: string } => ({ run: typeof s.run === 'string' ? s.run : undefined }),
});
const investigations = createRoute({
  getParentRoute: () => root,
  path: '/investigations',
  component: lazyRouteComponent(() => import('./screens/Investigations'), 'Investigations'),
  validateSearch: (s: Record<string, unknown>): { id?: string } => ({ id: typeof s.id === 'string' ? s.id : undefined }),
});
const governance = createRoute({ getParentRoute: () => root, path: '/governance', component: lazyRouteComponent(() => import('./screens/Governance'), 'Governance') });

const routeTree = root.addChildren([home, alerts, triage, explore, exploreGraph, exploration, sources, mappingReview, shadowRelease, knowledgeReview, investigations, governance]);

export function createAppRouter(history?: RouterHistory) {
  return createRouter({ routeTree, defaultPreload: false, history });
}

export const router = createAppRouter();

declare module '@tanstack/react-router' {
  interface Register {
    router: typeof router;
  }
}
