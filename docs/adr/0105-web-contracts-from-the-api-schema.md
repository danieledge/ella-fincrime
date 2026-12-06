# 0105. The web app takes its types from the API schema, and the shapes are settled

Status: accepted, 2026-12-06

## Context

ADR 0103 let the client guess response shapes, because the backend had not settled them. The
backend has now. The guesses that turned out wrong were:

- Rows: the client accepted objects, arrays or a bare list. The API returns
  `{handle, view, offset, limit, row_count, columns: [{name, role, type, surrogate}], rows: [object]}`
  and pages at 200 rows.
- `run_finished`: the client expected `handles` as an object and `answer` as a string. The API sends
  `handles` as a list of ids and `answer` as `{text, figures}`.
- Ambiguity: the client sent `concept_id` as the choice. The choice is the candidate's `id`, for
  example `shared:gold_member@1`, because one concept can have several versions.
- Interrupts: the client knew one kind. There are three, `choose_concept`, `confirm_concept` and
  `define_concept`.
- Graph handles: the client expected `id, label, type` and `source, target, type`. The API returns
  `node_id, node_kind, degree` for nodes and the two id columns of the query for edges.
- Follow-ups: a follow-up needs `previous_run_id`, which the client never sent.

## Decision

- `web/packages/api-client/src/generated/schema.ts` is generated from the FastAPI OpenAPI document
  by `scripts/gen_api_client.sh`. CI runs it with `--check` and fails if the file is stale.
- The client's types are aliases of the generated ones. Where the API passes a free-form object
  (claims, indicator hits, the recommendation), `types.ts` gives it the shape the triage graph writes.
- `stream-client` keeps its own event union, because the reducer needs it, and `conformance.ts`
  fails the type check if that union drifts from the documented one.
- The client pages through rows, 200 at a time, up to 1000 rows per widget. A result longer than
  that is shown as truncated, with the full count.
- A 401 always shows the same advice about the token. Other errors show the server's own text.
- The mock client returns the same shapes as the real one, so one set of screens runs on both.

## Consequences

- A backend change to a response shows up as a type error in the web build after regeneration.
- `openapi-typescript` needs `legacy-peer-deps` while it declares a TypeScript 5 peer range and the
  repo uses 6. That is in `web/.npmrc`.
