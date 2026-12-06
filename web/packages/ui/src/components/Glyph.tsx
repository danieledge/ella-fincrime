import type { ReactNode } from 'react';

// Small shape glyphs. They carry meaning next to a text label, so a colour change is never the only signal.
const PATHS: Record<string, ReactNode> = {
  up: <path d="M6 1 11 10H1Z" />,
  down: <path d="M6 11 1 2h10Z" />,
  diamond: <path d="M6 0.5 11.5 6 6 11.5 0.5 6Z" />,
  ring: <circle cx="6" cy="6" r="4.2" fill="none" strokeWidth="1.8" />,
  dotted: <circle cx="6" cy="6" r="4.2" fill="none" strokeWidth="1.8" strokeDasharray="1.6 1.8" />,
  square: <rect x="1.5" y="1.5" width="9" height="9" />,
  bar: <path d="M2 1h3v10H2zM7 1h3v10H7z" />,
  check: <path d="M1.5 6.5 4.5 9.5 10.5 2.5" fill="none" strokeWidth="2" />,
  cross: <path d="M2 2l8 8M10 2 2 10" fill="none" strokeWidth="2" />,
  dash: <path d="M2 6h8" fill="none" strokeWidth="2" />,
  clock: <g fill="none" strokeWidth="1.5"><circle cx="6" cy="6" r="4.5" /><path d="M6 3v3l2 1.5" /></g>,
  lock: <g><rect x="2" y="5.5" width="8" height="5.5" /><path d="M4 5.5V4a2 2 0 0 1 4 0v1.5" fill="none" strokeWidth="1.4" /></g>,
  record: <path d="M2 1h6l2 2v8H2z" />,
  query: <g fill="none" strokeWidth="1.6"><ellipse cx="6" cy="3" rx="4" ry="1.7" /><path d="M2 3v6c0 1 1.8 1.7 4 1.7s4-.7 4-1.7V3" /></g>,
  doc: <g fill="none" strokeWidth="1.5"><path d="M2.5 1h5l2 2v8h-7z" /><path d="M4 5h4M4 7.5h4" /></g>,
  path: <g fill="none" strokeWidth="1.6"><circle cx="2.5" cy="9" r="1.4" /><circle cx="9.5" cy="3" r="1.4" /><path d="M3.5 8 8.5 4" /></g>,
  calc: <g fill="none" strokeWidth="1.6"><rect x="2" y="1" width="8" height="10" /><path d="M4 4h4M4 7h1M7 7h1M4 9h1M7 9h1" /></g>,
};

export type GlyphName = keyof typeof PATHS;

export function Glyph({ name, title }: { name: GlyphName; title?: string }) {
  return (
    <svg
      viewBox="0 0 12 12"
      width="12"
      height="12"
      fill="currentColor"
      stroke="currentColor"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden={title ? undefined : true}
      role={title ? 'img' : undefined}
      aria-label={title}
      focusable="false"
    >
      {PATHS[name]}
    </svg>
  );
}
