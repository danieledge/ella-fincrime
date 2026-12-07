# 0171. Set operations and joins in small-count weights

Status: proposed, 2026-12-07. Changed by ADR 0175: UNION, INTERSECT and EXCEPT are refused, joins are accepted only in the outermost SELECT over base tables, and item 1 applies to a top-level UNION ALL of plain selects only.

## Context

Building the differential test (ADR 0174) showed four more ways a result row could stand for fewer than k
records without a weight saying so.

- A UNION, INTERSECT or EXCEPT at the root returned rare category values with no weight at all, because
  weights were only added to a Select.
- A row-level select with a column alias (`tier AS c0`) was never given its window count: the quasi
  columns were looked up by the name inside the alias.
- A window or DISTINCT count over a join counts a record once per match, so a group of three joined to three
  counted nine. The same went for a count over a derived table or CTE that contained a join.
- A grouped select over a join counted distinct rows of the first table only, so a group that was small in
  the second table was counted by the first.

## Decision

1. A UNION ALL at the root whose result has category columns gets a window count in every branch, over the
   same columns, and the result carries the first branch's. A branch count is at most the count over the
   union, so a row is held back at least as often as it should be. UNION, INTERSECT and EXCEPT remove
   duplicates and have no such count; with category columns they are refused.
2. Quasi columns are found by the name the result column has (the alias if there is one).
3. A select that joins, or reads a derived table or CTE that joins, cannot carry a window, DISTINCT or
   row-level category count: it is refused with a message that says why. An aggregate over such a select is
   refused unless every item in the join is a base table or a subquery that brings its own count.
4. An aggregated join carries one count of distinct rows per base table in it, and the cell is as big as the
   smallest.
5. A subquery whose value flows into the select list or an ordering, and is grouped, windowed, DISTINCT or a
   set operation, is refused. In a WHERE, HAVING or join condition it is walked and allowed.

## Consequences

- A row-level query over a join with a category column is refused. The model can group, or select from one
  table. This is the largest loss of function in this change.
- Aggregates over joins of three tables or more are more often suppressed, because each table's count applies.
- A filtered aggregate used as a predicate (`WHERE x > (SELECT AVG(y) ... WHERE tier = 'W1')`) still runs.
  What it says about the small population is one comparison per outer row. This is differencing, listed with
  the other residuals in ADR 0168.
