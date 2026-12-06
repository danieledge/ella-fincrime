# 0109. End-to-end tests run against the real API

Status: accepted, 2026-12-06

## Context

The mock end-to-end suite could not catch a mismatch between the web app and the API, which is how
the shape guesses in ADR 0105 survived.

## Decision

- `npm run e2e:real` uses `playwright.real.config.ts`. Its global setup generates a synthetic world,
  starts two API instances with the scripted fake model and two web dev servers in real mode, and
  stops them afterwards. Vite is started with `--bypass-lock`, because it allows one dev server per
  project by default.
- The bearer tokens are made fresh for each run from random bytes. The API gets only their digests.
  Nothing is stored or hard-coded.
- One API instance has a warehouse file that is writable by group and others, with the warning
  acknowledged by an administrator through the real endpoint, so the status strip's acknowledged
  state is the real one.
- The row check compares the table with the raw rows from the API, and those with a direct SQL query
  on the warehouse file (read-only, through Python's sqlite3).
- The axe scans cover the screens with real data in them, in light and dark themes.

## Consequences

- The suite needs `uv`, Node 22 and a Chromium. It takes about a minute and a half.
- Runs are kept apart from each other by using different alerts, because a triage run is kept once made.
