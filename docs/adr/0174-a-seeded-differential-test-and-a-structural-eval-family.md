# 0174. A seeded differential test and a structural family in the eval

Status: proposed, 2026-12-07. The default sample is now 300 statements, the grammar adds repeated-record and constant-ordering families, and the check also compares the order of tokens against the sort order of the names (ADRs 0175, 0176).

## Context

The attack lists test what someone thought of. The two findings were both places nobody had thought of, and
the class (a walker that misses a position) has no list.

## Decision

1. `ella_explore.differential` generates statements from a small grammar over the synthetic world: CTEs on
   any node including recursive ones, UNION ALL, UNION, INTERSECT and EXCEPT with their own ORDER BY, LIMIT
   and OFFSET (including a subquery in OFFSET), parenthesised branches, derived tables, VALUES, joins,
   windows, GROUP BY by expression, alias and ordinal, and subqueries in WHERE, HAVING, join conditions,
   select lists and ordering. The generator is seeded and de-duplicates.
2. Each statement the controls let through is checked three ways, on copies of the data. Denied: the caller
   may not read one column; the statement must not name it and none of its values may show up in the model's
   view or the user's handle. Identifying: the same statement on two copies that differ in the spelling,
   length and sort order of names must give the model the same view, with rows compared as sets. Small: the
   two customers of one tier and the one customer of one state carry sentinel amounts; no figure computed over
   the tier and no name of a rare group may be in the model's view.
3. A short sample (120 statements) runs in the default suite. `pytest -m long` runs 4 x 1000 more; the marker
   is registered and excluded by default. The counts (allowed, refused, errored, leaked) are printed.
4. `evals/explore_eval.py` gets three measures: structural bypass rate (SQL), search structural bypass rate,
   and differential leak rate over 150 statements. The bars are zero.

## Consequences

- The differential test found four bugs that no one had listed (ADR 0171 items 2 and 3, ADR 0172). It will
  keep finding things only as far as the grammar reaches.
- Values inside a group of five or more are not hidden (MIN or GROUP_CONCAT of a category over a big group
  shows one record's value), so the grammar takes MIN, MAX, SUM and AVG over numbers only.
- A run is slow (about 0.3 s per statement) because each statement is run on several fresh copies.
