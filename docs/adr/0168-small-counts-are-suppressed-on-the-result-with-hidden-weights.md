# 0168. Small counts are suppressed on the result, with hidden weights and a limit on near-duplicates

Status: proposed, 2026-12-07

## Context

ADR 0162 held back small groups only when the statement was a GROUP BY with a count and a group key that
was not identifying. A window count, `DISTINCT`, a subquery or CTE over a count, a self-join, a scalar
aggregate over a small filter, a conditional aggregate, and a row-level result with a rare combination of
categories all returned a figure or a row about fewer than five people. The review reproduced thirty-one
of these.

## Decision

1. Suppression is decided on the result for every statement shape. The server adds hidden columns, named
   with the reserved prefix `__ella_`, that say how many records a row stands for. The prefix is refused
   in model SQL. The columns are dropped from stored rows, the summary and the payload. Replay runs the
   executed text as it is and compares an order-independent hash of the result.
2. Where the weights come from:
   - an aggregated select: a count, of distinct driving rows when it joins; the smaller side of each
     conditional aggregate;
   - a `DISTINCT` select, and each partition of a windowed select: a window count over that partition,
     taken before `DISTINCT` and `LIMIT`;
   - a nested select: its weights, passed out, with the minimum taken at each aggregation;
   - a row-level root with category outputs: a window count over those outputs. Dates, numbers and
     identifying columns are not quasi-identifiers.
   On a search source, a bucket's `doc_count` is the weight, and `hits.total` for a metric over the whole
   query.
3. A row with any weight under `small_count_k` is held back. A weight is exempt when it has a key and every
   key is identifying, so counts per customer keep working. A scalar aggregate has no key and is not exempt.
4. Shapes whose weight cannot be stated are refused: an aggregated, windowed or `DISTINCT` subquery in the
   select list, `DISTINCT` with grouping, aggregates or windows, a set operation over grouped branches, and
   a conditional aggregate inside a window.
5. The summary reports how many rows were held back, not how many records were in them.
6. Differencing: a statement's skeleton is the statement with its constants replaced. A run may send at
   most `Budgets.max_near_duplicates` (six) with one skeleton, counted on the root ledger so subtasks
   share it. The next is refused with `near_duplicate`.

## Consequences

- The residual risk is written down and not closed. Two statements with different skeletons can still be
  subtracted. A count against an unfiltered total can still be subtracted. The three-row masked sample from
  `describe` is not suppressed. Ties under an `ORDER BY` on a measure fall in an engine-defined order.
  Search `size` on hits is not part of the grouping rule. Equality guesses remain (ADR 0165).
- A statement that groups by a category and a date can lose rows that were fine before, because the date
  is part of the key and the cell is small. The message says how many rows were held back.
- `suppress_small_groups` stays in `masking` for callers that have an explicit count column.
