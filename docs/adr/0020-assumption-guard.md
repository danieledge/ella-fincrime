# 0020. Assumption answers are refused as input to triage or export

Status: accepted, 2026-12-06

## Context

An answer built on a personal, draft or assumed definition is fine for exploring. It must not
feed a decision record or leave the system as if it were governed.

## Decision

A handle carries `assumption=true` when any concept behind it is not approved shared (personal,
draft, assumed by the user's choice, or inherited from an earlier handle through `in_handle`).
The flag is set by code, never by the model, and an `ASSUMPTION` banner is prepended to the
narrative. `run_triage(inputs_from=...)`, `POST /triage/{alert}?from_handle=` and
`GET /handles/{id}/export` refuse such handles with 409 and audit `triage.refused_assumption`
or `export.refused_assumption`. Teaching a term in chat only ever creates a personal draft after
the user confirms the preview; sharing needs `promote`, `submit` and an approver.

## Consequences

Follow-ups inherit the flag. Promoting a concept to approved does not change old handles: rerun
the question to get an ungated answer.
