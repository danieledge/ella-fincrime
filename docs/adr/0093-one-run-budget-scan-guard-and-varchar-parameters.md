# 0093. One budget for the whole run, a scan guard and varchar parameters

Status: accepted, 2026-12-06

## Context

Measuring load on a 1.5 million row SQL Server table showed three problems.

1. Validation ran on its own sampler, so the throttle, the query cap and the row cap did not cover it.
2. "Newest first" on a time column with no index sorted the whole table: about 47,000 page reads and 960 ms for one statement.
3. python-tds sends a Python string as nvarchar. Compared with a varchar column that converts the column and turns an index seek into a scan; the same lookup took 146 ms instead of 2 ms.

## Decision

- Validation shares the run's sampler state (queries, rows, failures, clock, throttle). If the budget runs out during validation, the mapping carries no validation result and an open item says so. An object sampled only in part also gets an open item.
- The connector reports which columns lead an index. When the time column is not one and the table has at least `scan_guard_rows` (100,000) estimated rows, the sample is "recent by key" instead, and the stratum says why.
- ASCII strings are sent as varchar parameters. Other text stays nvarchar.

## Consequences

Measured, same data and limits (300 rows per object, 30 queries, 3,000 rows, 0.1 s throttle): unindexed table 12,500 page reads and 1.3 s CPU; indexed table 9,000 and 1.0 s. Before the guard the unindexed run read 47,000 pages. A sample by key is not a sample by time, so the dates in it may be old; the report says so. A view that never finishes is cut at the connector timeout and the request is gone from the server a second later (checked in sys.dm_exec_requests).
