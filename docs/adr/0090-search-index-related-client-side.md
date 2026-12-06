# 0090. Related predicates on search indices are joined in the connector

Status: accepted, 2026-12-06

## Context

A search engine has no join. The planner's `Related` predicate ("customers whose accounts have transactions to X") worked on SQL sources only, so the ask "5 customers with recent transactions to MERCHANT_204" could not run on an OpenSearch source.

## Decision

The search-index connector resolves `Related` itself, before it builds the outer query. It runs the inner query on the related index, collects the distinct `remote` values, and puts them in a `terms` filter on the outer query. An empty set becomes `match_none`.

Limits, all fixed in code and not configurable by the caller:

- at most 6 inner searches per request, counted across nested `Related` nodes;
- at most 2,000 inner rows read and 1,000 distinct values carried into the outer query;
- the inner query goes through the same scope, field and egress checks as any search.

Going over a limit raises an invalid-request error that says which limit and what to narrow. It never truncates silently, because a truncated value set gives a wrong answer that looks right.

## Consequences

The oracle ask matches the SQL result on OpenSearch (integration test). A merchant with more than 1,000 distinct customers cannot be asked about in one step; the error says so. Aggregates over a `Related` filter work because the filter is resolved first. Two other limits are unchanged: no join output columns, no aggregate on nested fields.
