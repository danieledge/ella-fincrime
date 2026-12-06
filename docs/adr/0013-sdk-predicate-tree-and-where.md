# 0013. Predicate tree in the connector SDK, and refusing what a connector cannot honour

Status: accepted, 2026-12-06

## Context

The ask path needs filters that the flat `Filter` list cannot say: or, not, and "customers who
have a transaction to X", which spans datasets. The planner must compile to something every
connector can check, not to a SQL string.

## Decision

`SearchRequest` and `AggregateRequest` gain an optional `where` predicate: `Cmp`, `InList`,
`Between`, `And`, `Or`, `Not` and `Related`. `Related` is a semi-join, compiled by the SQL
connector as `local IN (SELECT remote FROM dataset WHERE ...)`. Size and depth are capped
(`MAX_PREDICATE_NODES`, `MAX_PREDICATE_DEPTH`). The SQL connector builds the clause from
validated identifiers and bound values, then the usual `validate_select` runs on the result.
The search-index connector maps the tree to a bool query and refuses `Related` (no joins there).

A connector that cannot honour `where` calls `refuse_where` and raises. It never drops the
predicate: a silently ignored filter would return rows the user asked to exclude.
`AggregateRequest` also gains `order_by`, and group-by fields accept `field@day|month|year`.

## Consequences

Existing callers are unaffected (`where` defaults to none). file-drop, sql-server, rest-json and
mcp-bridge refuse for now. Adding support later is a per-connector change with the conformance
tests already in place.
