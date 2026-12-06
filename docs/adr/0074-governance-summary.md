# 0074. Governance summary from ELLA's own stores

Status: accepted, 2026-12-06

## Context

A governance screen must not show a blank as a good result.

## Decision

GET /governance is read-only and audited. It returns run counts, override and abstention rates, leak-block events counted from the audit log, connector acknowledgements with days left, and models with admission as not required (scripted) or not connected. Rates with no data are null and listed in not_measured, and their tiles are left out of the charts. Chart data comes inline per chart under pseudo handles, so no handle store is involved.

## Consequences

Model admission, drift, latency and cost are not measured and are listed as such.
