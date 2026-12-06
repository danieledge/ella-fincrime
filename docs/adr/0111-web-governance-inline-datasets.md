# 0111. Governance charts read inline datasets

Status: accepted, 2026-12-06

## Context

Governance figures are not result handles and must not expire.

## Decision

The screen gives the registry a row source built from the datasets sent with the summary, keyed by pseudo handles, and everything else is the normal SpecView. Tables on the page do not depend on the charts.

## Consequences

Governance charts have no Query control, because there is no query.
