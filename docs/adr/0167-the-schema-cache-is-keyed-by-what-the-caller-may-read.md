# 0167. The schema cache is keyed by what the caller may read

Status: proposed, 2026-12-07

## Context

`SchemaCache` held one profile per (source, object) and was shared by every user of a `Shared`. The first
caller to touch an object decided what was in it. A caller with no denied columns would put the classes,
sample values and join values of every column into the entry, and a second caller with a denied column
would read them back through `describe`, the likely-join suggestions, or a query's column classes. The
reverse order failed differently: the narrow caller's profile left the denied column out, and the wide
caller then saw it classed as strictest.

## Decision

1. The key is (source, object, the set of columns denied to the caller on that object). An entry is built
   from the caller's visible columns only: classes, profiles, the raw sample and the identifier values for
   join inference. Nothing is filtered on the way out, so there is no read path that can forget to filter.
2. Every read takes the caller's scope: `profile`, `cls`, `known` and `likely_joins`. `likely_joins` looks
   only at entries made under the caller's own restrictions, for objects the caller can see.
3. A column that was never profiled for a caller's key gets the strictest class.

## Consequences

- Two users with different restrictions each pay for a profile of the same object. Users with the same
  restrictions share one.
- A join suggestion that needs a column one of the callers cannot see is not offered to either.
- The tests run both orders, with different object scopes as well as different denied sets.
