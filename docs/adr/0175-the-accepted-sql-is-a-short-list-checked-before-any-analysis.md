# 0175. The accepted SQL is a short list, checked before any analysis

Status: proposed, 2026-12-07

## Context

Three review rounds in a row found ways to make a count describe fewer than k records. Each fix added
analysis: lineage through set operations, multiplicity flags for derived tables and CTEs, window counts per
branch, a refusal for each join shape. The third round found that the analysis was wrong in three places.
`_mult_of` said a UNION ALL of single-table selects does not repeat a record, a recursive CTE was recorded as
not multiplying rows, and a join that inflated a record inside one branch of a root UNION ALL was never looked
at. Three copies of a table under a UNION ALL turned a group of two into a group of six.

More analysis is the wrong direction. Every shape the walkers have to reason about is a place to be wrong, and
the review kept finding them. The investigators we know of write group-by counts and sums, joins across keys,
filters, top-N and date buckets. The recorded real-model runs (194 statements, 98 distinct) use no set
operation, no recursion and no window function, and join base tables.

## Decision

1. The language is defined in one place, `ella_explore/subset.py`, and enforced on what the model wrote
   before the lineage walk and before any count is added. The list is at the top of that file and in
   `docs/exploration.md`.
   - One SELECT, or a UNION ALL of plain SELECTs at the top level.
   - UNION ALL branches read one base table each, with no join, grouping, DISTINCT, aggregate, window,
     subquery or `*`, and have the same width. The union has no WITH, ORDER BY, LIMIT or OFFSET of its own.
   - UNION, INTERSECT and EXCEPT are refused. A set operation is never a row source: not in a CTE, a derived
     table, a subquery or a branch.
   - WITH on the outermost SELECT only, not recursive, each CTE one SELECT.
   - Only the outermost SELECT joins. It joins base tables with INNER or LEFT JOIN, ON a conjunction that has
     at least one `a.x = b.y` between two different tables or aliases, or USING. No CROSS, NATURAL, RIGHT or
     FULL join, no comma join, no OR in an ON, no subquery in an ON. Every other SELECT has one FROM item.
   - A LIMIT or OFFSET below the outermost SELECT needs an ORDER BY that orders the rows (ADR 0176).
   - VALUES, LATERAL, UNNEST, pivots, table-valued functions, `x IN tablename` and every node type not on the
     list in `subset.py` are refused.
2. A refusal has the code `outside_subset` and a message that names the construct and the rewrite: join base
   tables only and filter by a derived result with `IN (SELECT ...)`; use UNION ALL at the top level or run the
   queries separately; use a plain CTE or a subquery.
3. The analysis that only existed to cope with the refused shapes is removed: the per-select multiplicity flags
   and the refusals that depended on them, the recursive-CTE branches of both walks, the WITH, ORDER BY, LIMIT
   and OFFSET handling for set operations, the refusal of UNION, INTERSECT and EXCEPT that return category
   columns, and the VALUES special cases. With these shapes gone no row source repeats a record except the
   outermost join, which already takes one count of distinct rows per base table.
4. The structural invariant of ADR 0169 stays as the backstop for a walk that forgets a position. A replay
   runs text the server has already instrumented (hidden window counts), so it gets the node check only.
5. "Declared key" means a column equality the model wrote. The profile holds no foreign-key declarations, so the
   rule does not check that the two columns are keys; a bad join costs a wrong answer, not a leak, because the
   counts are taken per distinct base-table row.

## Consequences

- Statements outside the list stop at the first check with a reason. Of the 194 recorded real-model statements
  132 ran before; 126 run now. The six that no longer run are three distinct statements: a join ON several `OR`
  conditions, a derived table in a join, a CTE in a join. The first has no equivalent; the other two become
  `IN (SELECT ...)` filters.
- The scripted tasks and the 20 ordinary analytic queries in `lab.analytic_queries` all run (eval measure
  "analytic query acceptance").
- A model that wants a union of aggregates, a recursive series or an intersection now runs separate queries
  and combines the results in `run_code`, on masked rows.
- A new shape needs an entry in `subset.py`, a decision about its count, and a test; until then it is refused.
- Supersedes ADR 0171 item 1 (UNION, INTERSECT, EXCEPT are refused, not counted), items 3 and 5 as far as
  they concern derived tables, CTEs and set operations, and the recursive and set-operation handling in ADR 0169.
