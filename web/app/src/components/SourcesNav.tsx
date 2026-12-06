import { Link } from '@tanstack/react-router';

const TABS = [
  { to: '/sources', label: 'Connected sources', exact: true },
  { to: '/sources/mapping', label: 'Mapping review', exact: false },
  { to: '/sources/shadow', label: 'Releases and shadow', exact: false },
  { to: '/sources/knowledge', label: 'Knowledge review', exact: false },
] as const;

/** The screens under Sources. A second level of navigation, kept on the page so the top bar stays short. */
export function SourcesNav() {
  return (
    <nav aria-label="Sources" className="subnav">
      {TABS.map((t) => (
        <Link key={t.to} to={t.to} activeOptions={{ exact: t.exact }} activeProps={{ 'aria-current': 'page' }}>
          {t.label}
        </Link>
      ))}
    </nav>
  );
}
