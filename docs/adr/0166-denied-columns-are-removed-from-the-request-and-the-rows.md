# 0166. Denied columns are refused by resolved name and removed from the request and the rows

Status: proposed, 2026-12-07

## Context

Search results came back as whole `_source` documents flattened into rows, so a field the user may not read
could be returned by an ordinary query. The check on the request looked for field names in a few query
positions only. The SQL side compared column names case-sensitively, so `SELECT OCCUPATION` passed a rule
written for `occupation`, treated `COUNT(*)` as `SELECT *`, and did not look at `USING` or `NATURAL` joins.
`sample()` ignored both the requested columns and the denied set.

## Decision

1. SQL: every column reference is resolved through CTEs, derived tables and subqueries to its base column
   and compared with the denied set without regard to case. `SELECT *` (and `t.*`) is refused when the user
   has any denied column. `COUNT(*)` is not a star projection. A `USING` column with a denied name, and a
   `NATURAL` join over a table with a denied column, are refused.
2. Search: the request always carries an explicit `_source` include list built from the fields the user may
   read. A `_source` the model supplies can only narrow it. A body that names a denied field, a field under
   a denied object, or a wildcard that matches a denied field, in a query, an aggregation, `fields`, a sort
   or `_source`, is refused. The connector's validator already refuses `script_fields`, `runtime_mappings`,
   `docvalue_fields`, `stored_fields`, `highlight`, `inner_hits` and `collapse`.
3. Search rows are filtered a second time, after the engine answers, dropping any flattened key that is a
   denied field or sits under one. This holds even if the engine ignores `_source`.
4. A denied object hides every field under it, in `_scope` and in what `describe` lists.
5. `sample()` takes the include list and applies the same filter.

## Consequences

- Denying `a.b` and asking for `a` is refused rather than returned minus `b`. That keeps the rule simple.
- A deployment whose engine returns `fields` or `docvalue_fields` outside `_source` is not affected: those
  keys are never read into rows.
- The test fixture engine honours `_source` only as a list of top-level keys. The include list names a whole
  top-level field when nothing under it is denied and individual paths otherwise, which works on both.
