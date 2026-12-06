# 0021. Masked and raw views of query text

Status: accepted, 2026-12-06

## Context

Compiled SQL, the IR, the query spec, the stored question and concept definitions can hold raw
values: a value a person typed, a concept parameter, an identifier the planner resolved from a
token. `GET /handles/{id}` and `GET /ask/{id}` returned them to any viewer. An automated review
flagged it.

## Decision

- One interface, `Scrubber` in `services/api/src/ella_api/scrub.py`, is the only place routes ask
  for masking. `VaultScrubber` backs it with the vault stand-in today. When `ella-vault` lands it
  implements the same one method and no route changes.
- `GET /handles/{id}`, `GET /ask/{id}`, the concept endpoints, `POST /ask`, `POST /ask/{id}/respond`
  and the SSE stream all pass through it. `POST /ask` and the stream are always masked.
- The raw form is `?view=raw` on the GET routes, for investigators and administrators only. It is
  audited as `handles.raw_read`, `ask.raw_read` or `concepts.raw_read`, with subject and roles. A
  viewer who asks for it gets 403 and an audit entry `handles.raw_denied`, `ask.raw_denied` or
  `concepts.raw_denied`.

## Consequences

- The "How this was answered" panel shows masked SQL. An investigator who needs the real query
  asks for the raw view and the read is on record.
- The stand-in masks only values the vault knows. A raw value nobody registered passes through.
  That limit goes away or shrinks with the tokenisation package, not with this route code.
