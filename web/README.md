# ELLA web app

The browser front end for ELLA, the evidence-led, look-only assistant. It is read-only and
advisory: nothing here writes to a source system or closes an alert. The design is in
`docs/ui-ux.md`; this file covers how to run and change the code.

## What is in it

- **Ask and explore.** A chat on the left and a stage of widgets on the right. Each answer comes
  with cited evidence chips, follow-up questions and a "How this was answered" panel that names
  the defined terms used and their versions. Widgets can
  be pinned so they survive the next question. The stage layout is automatic or set by hand.
- **Alerts.** A read-only mirror of the alert queue. j and k move, Enter opens, / filters.
- **Triage.** One alert, with evidence for and against, what was not checked, and the
  assistant's recommendation. The server holds the recommendation back until the analyst has
  recorded their own view and a one-line reason (assess before reveal). The view, feedback and
  notes are saved on the server. Evidence items open the stored record, masked, with a check that
  it has not changed since it was captured.
- **Explore, graph.** Link analysis with node shape per entity type and line dash per link type.
  Every graph has a table twin, and every node is reachable by keyboard. "Expand links" on a
  selected node runs a read-only query on the server and adds what it finds.
- **Sources.** The connected sources, and the declared fields compared with what each source
  reports. It is read only: the API does not propose or save mappings.

A status strip is always on screen: read-only and advisory, data as-of time, the model in use,
masking state and connector health. A source whose account can write keeps its warning in the
strip for as long as it is true, including after an administrator has acknowledged it.

## Running it

Needs Node 22 or later. The simplest way to see it work is the one-command demo in the root
README, which starts the API on synthetic data and this app in real mode.

To run the app alone on fixed fixtures, which needs no token:

    cd web
    npm install
    npm run dev

Open http://127.0.0.1:5173. To use a running API instead:

    export ELLA_API_URL=http://127.0.0.1:8000
    VITE_ELLA_API_MODE=real npm run dev

The browser calls `/api/...` and the dev server forwards it to `ELLA_API_URL`. Paste a bearer
token into the sign-in field; it is held in `sessionStorage` for the tab only. No token is
stored in code or in the build. Vite allows one dev server per project; add `--bypass-lock` to
start a second.

## Checks

    npm run lint
    npm run typecheck
    npm test            # Vitest, including jest-axe checks
    npm run e2e         # Playwright on the mock: axe in a real browser, keyboard-only flows
    npm run e2e:real    # Playwright on the real API, which it starts itself
    npm run gen:client  # regenerate the API types after a backend change
    npm run screenshots # writes web/shots/, which git ignores
    npm run licences    # fails on a non-permissive npm licence

The first Playwright run needs `npx playwright install chromium`. `npm run e2e:real` also needs
`uv` and the Python packages from `uv sync`.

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

## Contracts

Response types come from `packages/api-client/src/generated/schema.ts`, generated from the
FastAPI OpenAPI document by `scripts/gen_api_client.sh`. CI fails if it is out of date. Rows are
fetched by handle with `GET /handles/{id}/rows`, 200 at a time. The mock client returns the same
shapes as the real one (ADR 0105).

## Not done yet

- No network or timeline view on triage: the triage graph does not produce view specs.
- No concept editor. A `define_concept` prompt can only be cancelled from the chat.
- No mapping approval or save. The API compares and reports; it does not store decisions.
- No confidence band on the recommendation: the API does not report one.
- Investigations and Governance are placeholders.
- The graph is SVG and suits a few hundred nodes (ADR 0101).
