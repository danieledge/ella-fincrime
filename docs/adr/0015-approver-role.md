# 0015. The approver role

Status: accepted, 2026-12-06

## Context

ADR 0011 defined three ranked roles: viewer, investigator, admin. Approving shared concepts
should not need full admin, and it should not be a rank above investigator either.

## Decision

A principal may carry `approver` as an extra flag, written `investigator+approver` in the token
or JWT role list. It is not a rank: `at_least()` ignores it, so it grants no read or triage
power. Approval requires `approver` or `admin`, and never the version's author. Denials are
audited as `concept.denied`.

## Consequences

An unknown suffix fails configuration at start. Approval rights are visible in the audit log
next to each `concept.approved` event (`by` and `author`).
