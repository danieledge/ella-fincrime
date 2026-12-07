import { useEffect, useState } from 'react';
import { Link, Outlet, useNavigate } from '@tanstack/react-router';
import { useQuery } from '@tanstack/react-query';
import { EVIDENCE_TOOLS } from '@ella/api-client';
import { EvidenceProvider } from '@ella/view-registry';
import { Overlay, StatusStrip } from '@ella/ui';
import { useApi } from '../api';
import { config } from '../config';
import { useKeys } from '../lib/keys';
import { useEvidenceStore } from '../state/evidence';
import { useSession } from '../state/session';
import { stripText } from './FreeTextNotice';
import { EvidenceDrawer } from './EvidenceDrawer';
import { ShortcutHelp } from './ShortcutHelp';
import { SignIn } from './SignIn';

const NAV = [
  { to: '/', label: 'Ask' },
  { to: '/alerts', label: 'Alerts' },
  { to: '/investigations', label: 'Investigations' },
  { to: '/explore', label: 'Explore' },
  { to: '/exploration', label: 'New source' },
  { to: '/sources', label: 'Sources' },
  { to: '/governance', label: 'Governance' },
] as const;

export function AppShell() {
  const api = useApi();
  const navigate = useNavigate();
  const { token, theme, toggleTheme, density, toggleDensity, mockRole } = useSession();
  const [help, setHelp] = useState(false);
  const [signIn, setSignIn] = useState(false);
  const [connOpen, setConnOpen] = useState(false);
  const evidence = useEvidenceStore();

  useEffect(() => {
    if (api.mode === 'mock') {
      evidence.register(
        Object.entries(EVIDENCE_TOOLS).map(([id, t]) => ({
          id,
          kind: t.tool.includes('aggregate') ? 'computation' : t.tool.includes('graph') ? 'path' : 'query',
          tool: t.tool,
          connector: t.connector,
          rowCount: t.rows,
          hash: id.slice(3).padEnd(64, '0'),
          retrievedAt: config.mockAsOf,
        })),
      );
    }
    // Registered once per client.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api]);

  const statusQ = useQuery({
    queryKey: ['status', api.mode, token],
    queryFn: () => api.status(),
    retry: false,
    staleTime: 30_000,
  });

  useKeys({
    'g a': () => void navigate({ to: '/alerts' }),
    'g h': () => void navigate({ to: '/' }),
    'g i': () => void navigate({ to: '/investigations' }),
    'g d': () => void navigate({ to: '/governance' }),
    'g e': () => void navigate({ to: '/explore' }),
    'g n': () => void navigate({ to: '/exploration' }),
    'g s': () => void navigate({ to: '/sources' }),
    'g m': () => void navigate({ to: '/sources/mapping' }),
    'g k': () => void navigate({ to: '/sources/knowledge' }),
    '?': () => setHelp(true),
    'shift+?': () => setHelp(true),
    'ctrl+shift+l': () => toggleTheme(),
  });

  const st = statusQ.data;
  const list = st?.connectors;
  // A source with an acknowledged write-access warning still works, so it counts as reachable here
  // and is called out separately in the strip.
  const health = list ? { healthy: list.filter((c) => c.state !== 'blocked').length, total: list.length } : null;
  const writeWarnings = (list ?? []).filter((c) => c.write_access).map((c) => ({ id: c.id, state: c.state, banner: c.banner ?? '', until: c.expires_at ? c.expires_at.slice(0, 10) : null }));
  const asOf = st?.as_of ?? (config.mode === 'mock' ? config.mockAsOf : 'not reported');

  return (
    <EvidenceProvider
      api={{
        meta: (id) => evidence.items[id] ?? { id },
        open: (id) => evidence.open(id),
      }}
    >
      <div className="shell">
        <a className="skip-link" href="#main">
          Skip to main content
        </a>
        <header className="topbar">
          <Link to="/" className="wordmark" aria-label="ELLA, home">
            ELLA
          </Link>
          <nav aria-label="Main">
            <ul>
              {NAV.map((n) => (
                <li key={n.to}>
                  <Link to={n.to} activeProps={{ 'aria-current': 'page' }} activeOptions={{ exact: n.to === '/' }}>
                    {n.label}
                  </Link>
                </li>
              ))}
            </ul>
          </nav>
          <div className="topbar-right no-print">
            <button type="button" className="btn btn-quiet" onClick={toggleDensity} aria-pressed={density === 'compact'}>
              Compact
            </button>
            <button type="button" className="btn btn-quiet" onClick={toggleTheme} aria-pressed={theme === 'dark'}>
              Dark
            </button>
            <button type="button" className="btn btn-quiet" onClick={() => setHelp(true)}>
              Keys <kbd>?</kbd>
            </button>
            <button type="button" className="btn" onClick={() => setSignIn(true)}>
              {config.mode === 'mock' ? `Mock user: ${mockRole}` : token ? 'Signed in' : 'Sign in'}
            </button>
          </div>
        </header>
        <main id="main" tabIndex={-1}>
          <Outlet />
        </main>
        <StatusStrip
          asOf={asOf}
          modelTier={st ? (st.model.tier === 'scripted' ? 'scripted test model' : 'hosted model') : 'not reported'}
          masking={st ? (st.masking.raw_allowed ? 'tokens by default, raw view allowed for your role' : 'on, tokens only') : 'not reported'}
          freeText={st ? stripText(st.free_text) : 'not reported'}
          writeWarnings={writeWarnings}
          connectors={health}
          mode={config.mode}
          onConnectorsClick={() => setConnOpen(true)}
          onWarningClick={(id) => void navigate({ to: '/sources', search: { connector: id } })}
        />
        <Overlay title="Keyboard shortcuts" isOpen={help} onClose={() => setHelp(false)}>
          <ShortcutHelp />
        </Overlay>
        <Overlay title="Sign in" isOpen={signIn} onClose={() => setSignIn(false)}>
          <SignIn onDone={() => setSignIn(false)} />
        </Overlay>
        <Overlay title="Connector health" isOpen={connOpen} onClose={() => setConnOpen(false)}>
          {list ? (
            <table className="data" aria-label="Connector health">
              <thead>
                <tr>
                  <th scope="col">Connector</th>
                  <th scope="col">State</th>
                  <th scope="col">Write access</th>
                  <th scope="col">Note</th>
                </tr>
              </thead>
              <tbody>
                {list.map((c) => (
                  <tr key={c.id}>
                    <td className="mono">{c.id}</td>
                    <td>{c.state}</td>
                    <td>{c.write_access ? (c.state === 'blocked' ? 'detected, blocked' : 'detected, acknowledged') : 'none'}</td>
                    <td>{c.banner ?? ''}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <p>Connector health is not available. {statusQ.error instanceof Error ? statusQ.error.message : ''}</p>
          )}
        </Overlay>
        <EvidenceDrawer />
      </div>
    </EvidenceProvider>
  );
}
