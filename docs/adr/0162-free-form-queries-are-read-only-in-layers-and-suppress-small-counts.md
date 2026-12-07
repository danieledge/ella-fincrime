# 0162. Free-form queries are read-only in layers, with limits on what a query may ask

Status: proposed, 2026-12-07

## Context

Letting a model write SQL removes the closed IR as a safety net. Two different things can go wrong. A
statement may change or touch something (a write, a file read, a long-running scan). Or a harmless-looking
read may reveal what masking hides: a model can test `name LIKE 'A%'` a letter at a time.

## Decision

1. Writes and side effects are stopped in layers: the existing `validate_select` with an allow-list of
   functions; the statement that runs is regenerated from the parsed tree; the SQLite file is opened
   read-only with `query_only` and an authoriser; a cost estimate from the query plan refuses runaway
   scans before they start; a timeout, row and byte caps apply to every query. Search bodies go through the
   search connector's rules.
2. Range, pattern and function predicates on columns classed as identifying or free text are refused.
   Equality and IN are allowed. Outputs that derive from such columns, found by lineage through
   expressions, subqueries and CTEs, are tokenised whole.
3. Grouped results with a non-identifying group key have groups of fewer than five rows held back from
   what the model sees. The hidden count is added by the server and removed from the result.
4. Errors that reach the model are generic classes. A source's error text can echo a value.

## Consequences

- Some legitimate queries are refused (`LIKE` on a name). The refusal message says what to use instead.
- Count suppression does not stop differencing across queries. The query and row budgets limit the
  number of probes; the limit is documented as a limit.
- The lineage check is conservative. A predicate on a CTE alias is refused when the statement touches an
  identifying column anywhere, which can refuse a query that was fine.
- The statement text stored in the run record is what the model wrote, scrubbed of known values.
