# 0024. Triage workspace and assess before reveal

Status: accepted, 2026-12-06

## Context

The web triage screen guessed at its data and kept the analyst's view in memory. The assistant's
recommendation came back in the same response as the evidence, so hiding it was only cosmetic.

## Decision

- `GET /triage/{id}/workspace` returns alert facts, an explanation, evidence entries, claims,
  indicator hits and coverage for the caller's latest run. `POST /triage/{id}/run` runs the
  assistant and returns the same shape.
- `recommendation` is null until the analyst has recorded a provisional view for that run with
  `POST /triage/{id}/assessment`. After that the workspace includes it. A view needs a reason
  unless it is "not sure". One view per run per analyst.
- `POST /triage/{id}/feedback` records the outcome. Agreeing with the assistant needs at least
  one reviewed evidence item or an independent review. Differing needs a reason. `POST .../notes` stores notes.
- `WorkStore` (`work.sqlite`, append-only triggers) holds assessments, feedback, notes and the
  token map of each triage run, so an evidence snapshot uses the same tokens as the claims.
  Nothing is written to a source system or the case system. Each step is audited.

## Consequences

- `POST /triage/{id}` and `GET /runs/{id}` still return the full record, for investigators only.
  Reveal is therefore a discipline of the workspace path, not an access control.
- The token map holds raw values, so `work.sqlite` is as sensitive as the evidence ledger.
