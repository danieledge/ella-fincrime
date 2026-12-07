# 0169. Every query node must be visited by both walks, and every node type must be on a list

Status: proposed, 2026-12-07. Item 3 (the node list) now lives in `subset.py`, and recursive CTEs and set operations in subqueries are refused before the walks (ADR 0175).

## Context

Each control over a free-form statement walks the parsed tree by hand: the lineage walk (what a column
comes from, what may be done with it, which columns are denied) and the instrumentation walk (how many
records a result row stands for). A walker that does not know a node kind or a position leaves that part
of the statement unchecked, and whatever sits there is a bypass. The review found one. A WITH hung on a
UNION, INTERSECT or EXCEPT, and a subquery in the ORDER BY, LIMIT or OFFSET of one, were never walked, so
`WITH d AS (SELECT <denied column> ...) SELECT ... UNION ALL SELECT ... FROM d` reached a column no check
had seen. A related one turned up while fixing it: SQLite accepts `x IN tablename`, which reads a table
that no FROM names, so a one-column table outside the caller's objects answered membership questions.

## Decision

1. The walks are fixed for the positions they missed: a WITH on any node, the ORDER BY, LIMIT and OFFSET of
   a set operation (read against the columns of the result), parenthesised selects, recursive CTEs (a CTE
   sees itself as columns it cannot follow), CTE column lists, VALUES, and subqueries in WHERE, HAVING, join
   conditions, window clauses and frames. In the instrumentation walk a subquery outside the FROM clause,
   the CTEs and the set-operation branches is walked without being changed, because its rows do not become
   rows of the result and a hidden column would break an IN or a scalar comparison.
2. Fixing the walkers is not the control. Each walk records the id of every Select, set operation,
   Subquery, CTE and Table it reaches (`visited`). Before a statement runs, `sqlrules.require_visited`
   checks the tree against both sets, and again against the lineage of the final text. A node either walk
   missed refuses the statement with `unvisited_node`. Replays check the lineage walk.
3. Node types are an allow-list (`sqlrules.ALLOWED_SYNTAX`). A function call is covered by the validator's
   own list of function names; any other node type that is not named is refused with `unsupported_node`.
   That removes LATERAL, UNNEST, pivots, table-valued functions, array subscripts and anything else a
   walker was never written for. `x IN tablename` is refused the same way.
4. The tests make a walker forget on purpose (the pre-fix set-operation walk, an instrument that skips WITH,
   a tree splitter that hides a position) and check that the statement is still refused.

## Consequences

- A new node type or position cannot be used until someone adds it to the list and to the walkers. Until
  then the statement is refused, which is the intended direction.
- Some statements that used to run are refused: `x IN tablename`, and shapes with nodes outside the list.
- A walker bug now shows up as an `unvisited_node` refusal in a test, not as a silent bypass.
