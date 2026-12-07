# 0172. An ORDER BY that orders nothing, and joins nobody ordered, get the keyed order

Status: proposed, 2026-12-07. Item 1 is changed by ADR 0176: ordinals and aliases are resolved before a term is judged.

## Context

ADR 0165 puts results nobody ordered in an order keyed by a secret, because GROUP BY and DISTINCT return
rows sorted by the key. Two gaps in that rule were found by the differential test.

- Any ORDER BY counted as ordering. `GROUP BY name ORDER BY (SELECT 1)` orders nothing, so the engine's own
  order, the sort order of the names, went to the model.
- SQLite runs some joins through an automatic covering index whose entries are sorted by the join column and
  then by the other columns the query needs, names included. The first rows of an unordered join, and which
  rows survive a LIMIT, follow the sort order of the names within each join key.

## Decision

1. `sqlrules.orders_rows`: an ORDER BY orders rows only if a term is an ordinal, a column, an aggregate or a
   window. Constants and uncorrelated scalar subqueries do not count. It applies to set operations too.
2. A select with a join, a subquery or a CTE, a window or DISTINCT or GROUP BY may return rows in an order that
   follows its content. With an identifying column in play and no real ORDER BY, the result is put in keyed
   order, a model-written LIMIT is refused, and a result cut short by the row cap is refused, as for GROUP BY.

## Consequences

- `SELECT name FROM a JOIN b ... LIMIT 20` is refused until it orders by a measure.
- Ties under a real ORDER BY on a measure still fall in the engine's order, and a LIMIT keeps the tied rows it
  meets first. This is the residual already listed in ADR 0168. The differential test leaves statements with
  an ORDER BY and a LIMIT out of its identifying-value check and counts them.
