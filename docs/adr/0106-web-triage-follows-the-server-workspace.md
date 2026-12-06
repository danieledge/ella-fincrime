# 0106. Triage follows the server workspace

Status: accepted, 2026-12-06

## Context

The first triage screen kept the analyst's view, feedback and notes in the browser and hid the
recommendation with a flag. A reload lost everything, and the recommendation was in the page's data
all along.

## Decision

- The screen loads `GET /triage/{id}/workspace` and writes with `POST` to `/run`, `/assessment`,
  `/feedback` and `/notes`. The server holds the recommendation back until an assessment exists, so
  the reply that runs the assistant has `recommendation: null`. The end-to-end test checks the
  network reply, not only the page.
- The screen has no evidence tabs in real mode. The API returns evidence entries, not view specs. An
  evidence table lists them and each row opens the stored record, masked, with its hash check.
- What the analyst has typed but not sent stays in a small store. Once sent, the server's copy is shown.
- The mock keeps the same rules, so the unit tests exercise the same flow.

## Consequences

- Reveal is a rule of this screen and of the workspace route, not of the older `POST /triage/{id}`
  route, which still returns the whole record (ADR 0024).
- There is no network or timeline view for an alert yet. That needs a view-spec step in the triage graph.
