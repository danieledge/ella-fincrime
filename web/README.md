# ELLA web app

The browser front end for ELLA, the evidence-led, look-only assistant. It is read-only and
advisory: nothing here writes to a source system or closes an alert. The design is in
`docs/ui-ux.md`; this file covers how to run and change the code.

## What is in it

- **Ask and explore.** A chat on the left and a stage of widgets on the right. Each answer comes
  with cited evidence chips, follow-up questions and a "How this was answered" panel. Widgets can
  be pinned so they survive the next question. The stage layout is automatic or set by hand.
- **Alerts.** A read-only mirror of the alert queue. j and k move, Enter opens, / filters.
- **Triage.** One alert, with evidence for and against, what was not checked, and the
  assistant's recommendation. The recommendation is not in the page until the analyst has
  recorded their own view and a one-line reason (assess before reveal).
- **Explore, graph.** Link analysis with node shape per entity type and line dash per link type.
  Every graph has a table twin, and every node is reachable by keyboard.
- **Sources.** A minimal discovery and mapping review. Changes are kept for the session only,
  because the backend has no save endpoint yet.

A status strip is always on screen: read-only and advisory, data as-of time, model tier, masking
state and connector health.

## Running it

Needs Node 22 or later.

    cd web
    npm install
    npm run dev

Open http://127.0.0.1:5173. By default the app runs on fixed fixtures and needs no token.

To use the real API:

    export ELLA_API_URL=http://127.0.0.1:8000
    VITE_ELLA_API_MODE=real npm run dev

The browser calls `/api/...` and the dev server forwards it to `ELLA_API_URL`. Paste a bearer
token into the sign-in field; it is held in `sessionStorage` for the tab only. No token is
stored in code or in the build.

## Checks

    npm run lint
    npm run typecheck
    npm test            # Vitest, including jest-axe checks
    npm run e2e         # Playwright: axe in a real browser, light and dark; keyboard-only flows
    npm run screenshots # writes web/shots/, which git ignores
    npm run licences    # fails on a non-permissive npm licence

The first `npm run e2e` needs `npx playwright install chromium`.

## Layout

- `app/` routes, screens, state, the app shell.
- `packages/ui/` styles, fonts, evidence chip, disposition tags, status strip, overlays.
- `packages/view-registry/` view-spec validation (Ajv against `schemas/view-spec/`) and one
  renderer per kind: table, stat tiles, timeseries, sankey, graph, distribution, comparison.
  An unknown or invalid spec becomes a plain table with a visible notice.
- `packages/api-client/` the real client and the mock client behind one interface.
- `packages/stream-client/` the SSE parser and the reducer that turns events into screen state.
  It ignores replayed events and events from other runs.

View specs never carry data. Rows are fetched by handle with `GET /handles/{id}/rows`.

## Assumptions to check against the backend

- The shape of the rows response is not fixed. `parseRows` accepts objects, arrays with named
  columns, or a bare list.
- `run_finished` may carry `followups` and `queries`. If it does not, the panel says so.
- The real triage endpoint returns no view specs, so triage tabs show a notice in real mode and
  the assistant runs only when the analyst asks.

## Not done yet

- No evidence snapshot viewer, no feedback storage, no mapping save: no endpoints exist.
  The screens say so.
- Graph expand buttons are visible but disabled.
- The graph is SVG and suits a few hundred nodes (ADR 0101).
- No Perspective, MapLibre or evidence board.
- Real mode has been tested against a fake `fetch`, not against the running backend.

Departures from the planned stack are in `docs/adr/0100` to `0104`.
