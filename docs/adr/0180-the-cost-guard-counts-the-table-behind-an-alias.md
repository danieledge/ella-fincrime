# 0180. The cost guard counts the table behind an alias

Status: proposed, 2026-12-07

## Context

The estimate is built from SQLite's query plan, which names a table by its alias. The guard looked the
alias up as a table, failed, and assumed 1,000 rows. A scan of a ten million row table written as
`FROM payments p` passed as 1,000 rows, and four joined tables of twenty rows were refused at eight
million.

## Decision

The aliases are read from the parsed statement and resolved to the tables behind them. Where one alias
stands for more than one table in different parts of the statement, the largest is used. A name that
still cannot be resolved counts as 1,000, as before.

## Consequences

Large tables are refused more often and small ones less. The estimate remains rough.
