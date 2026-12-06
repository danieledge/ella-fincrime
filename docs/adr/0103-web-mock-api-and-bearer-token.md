# 0103. Mock API by default, real API through a dev proxy, token in sessionStorage

Status: accepted, 2026-12-06. Superseded in part by 0105 (the guessed shapes were replaced by the real ones).

## Context

The backend does not yet define the row handle response shape, the evidence snapshot endpoint,
feedback storage or mapping save. The front end still has to be built and tested.

## Decision

- `VITE_ELLA_API_MODE=mock` (the default) uses deterministic fixtures in `api-client/src/mock/`. No
  token is needed. `VITE_ELLA_API_MODE=real` sends requests to `/api`, which the Vite dev server
  proxies to `ELLA_API_URL`.
- The bearer token is typed into a dev login field and kept in `sessionStorage`. It is never
  in source, in the build, or in `localStorage`.
- The client only issues GET and POST. A lint rule rejects PUT, PATCH and DELETE.
- Row parsing accepts several plausible shapes; `run_finished` may carry optional `followups`
  and `queries`. Where the server sends neither, the UI says so.
- Triage views are not returned by the real API yet, so real mode shows a notice and runs the
  assistant only when the analyst presses "Run the assistant".

## Consequences

- These assumptions must be checked against the backend when it settles. The places to change
  are `api-client/src/rows.ts` and `real.ts`.
