# 0176. ORDER BY terms are resolved through the select list before they are judged

Status: proposed, 2026-12-07

## Context

ADR 0172 decided that an ORDER BY orders rows only if a term varies with the rows, and that a result nobody
ordered is put in a keyed order, because GROUP BY and DISTINCT return rows in the sort order of the key.
`orders_rows` tested the term as written: an integer literal counted as ordering and so did any column. That
decided before ordinals and aliases were read. `SELECT name, COUNT(*), 'x' AS k ... GROUP BY name ORDER BY 3`
and `... ORDER BY k` both order by a constant, and both were taken for orderings, so the engine's order, the
sort order of the names, reached the model.

## Decision

1. `sqlrules.orders_rows` first resolves each term. An ordinal is the select-list expression it points at. A
   bare name that is an alias in the select list is the aliased expression (SQLite reads an alias before a
   column of the same name). Only then is the test applied: the term counts if what it stands for contains a
   column, an aggregate or a window outside a nested SELECT. A constant, an uncorrelated scalar subquery, an
   alias of one and an ordinal that points at one order nothing.
2. A term that cannot be resolved (an ordinal past the list, or after a `*` that hides the positions) does not
   count, so the result is put in keyed order. With only `*` in the select list every ordinal is a column.
3. A LIMIT or OFFSET below the outermost SELECT needs an ORDER BY that orders the rows (rule 6 of ADR 0175).
   Before, only the outermost LIMIT was checked, so `SELECT * FROM (SELECT name, COUNT(*) FROM t GROUP BY name
   LIMIT 5)` kept the first five names in sort order.
4. The differential test checks the order directly: for an allowed statement with GROUP BY or DISTINCT and no
   real ORDER BY, no result column of identifying tokens may come back sorted.

## Consequences

- `ORDER BY 2` on a select list that starts with `*` is not taken as an ordering; name the columns.
- An ORDER BY on an expression that is formally a measure but constant in practice (`ORDER BY COUNT(*) * 0`) is
  a tie of every row. Ties are the residual of ADR 0168 and are not closed here.
