# 0104. npm licence check and its named exceptions

Status: accepted, 2026-12-06

## Context

`tools/licence_check.py` covers Python. The web workspace pulls in 400 or so packages.

## Decision

`tools/licence_check_npm.mjs` reads every installed package under `web/node_modules` and fails
on any licence outside an allow-list of permissive licences. Named exceptions:

- Atkinson Hyperlegible and Source Serif font packages, OFL-1.1: the licence covers the font
  files and allows bundling.
- `axe-core`, `@axe-core/playwright`, MPL-2.0: test time only, never in the build.
- `lightningcss` and its platform binaries, MPL-2.0: Vite's CSS minifier, build time only,
  unmodified.

ESLint also rejects imports of ag-grid-enterprise, highcharts, tldraw, elkjs and
`@blocknote/xl-*`, the packages docs/licence-analysis.md marks as traps.

## Consequences

- A new package with an unlisted copyleft licence fails the check until someone decides.
