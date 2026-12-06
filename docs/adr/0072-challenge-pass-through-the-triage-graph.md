# 0072. Challenge this runs the triage graph and writes nothing

Status: accepted, 2026-12-06

## Context

An analyst should be able to see the other side of a recommendation from the same evidence.

## Decision

POST /triage/{id}/challenge replays the stored tool results through the triage graph with a challenge prompt and a TriageConfig.challenge_against field. With the scripted model, a responder flips the proposed disposition and rewrites the inference claim. The run uses an in-memory audit and is not stored; the ledger and the run store are unchanged, which the tests assert. Only the audit event triage.challenge_run is recorded.

## Consequences

The result sits beside the original. The scripted challenge is a test double: its content is not an argument, and the response says which model made it.
