# 0185. A grouping of single records is a listing

Status: proposed, 2026-12-07

## Context

A row listing holds back rows whose category values are rare. A count per identifying key (transactions per
customer) is exempt from the small-count rule, because every group is one person's and the key holds no
content. The two together left a way round: group a table by its unique key and read each record's values
through `MIN` or `MAX`. On the demo database a listing of customers held back 18 of 30 rows and the grouped
form showed all 30. The model saw tokens, not people, but the rule did not do what it said.

The same gap has other spellings: a composite or computed key, a key that happens to be unique without being
declared so, `DISTINCT`, a derived table or CTE that groups first and lists afterwards, a join that repeats one
customer on many payments, a window partitioned by the key, a bare column beside `MAX`, and a search `terms`
aggregation on an identifier with a metric under it. A rule about column names or declared keys would miss
most of them.

## Decision

A grouped result that carries a category value is held to the listing rule, judged by the records actually
behind each row.

- A row made from five records or more is a group and is treated as before.
- A row made from one record is that record, listed. It is shown only if at least five distinct records in the
  result carry the same combination of category values.
- A row made from two to four records is held back. Which record a value came from cannot be said.

In a join the question is asked of each table a carried value comes from, counting distinct records, so a
customer repeated on a hundred payments is still one record. The count and the identity of the record are
carried outward through derived tables and CTEs. Nothing here looks at which columns were grouped by.

Where no such count can be stated, the statement is refused (`reads_a_record`): a category value carried by a
window function, picked by an aggregate with a condition (`CASE`, `IF`, `FILTER`, `NULLIF` or a comparison,
also through a derived column), or returned by a subquery in the select list or `ORDER BY`.

A category column left outside any aggregate in an aggregated select, `*` included, is taken by the engine from
one row of the group, and `MAX` or `MIN` elsewhere in the select can choose which. The row is shown only if the
whole group agrees on the value.

On a search source, a bucket of fewer than five documents with a metric other than a count under it is held
back even when its key is identifying. An aggregation may not be named `key` or `doc_count`: such a name
replaced the bucket's own count. `range` and `filters` buckets are now weighed like other buckets.

When rows are held for this reason the model is told so, and told to ask for the figures and the categories
separately.

## Consequences

- Counts, sums and other figures per account or customer are unchanged, and so are numbers and dates: a
  listing shows those too.
- The ordinary profile query, one row per account with occupation, rating and state beside the totals, now
  returns little or nothing on a small population, because that combination is close to unique. This is the
  point of the rule and its main cost. Of 133 statements that run from the recorded real-model runs, all still
  run and 13 show fewer rows, 7 of them none.
- A group of two to four records is held back even when its values are common. This is stricter than a
  listing.
- `HAVING` and `LIMIT` lower the counts, so a filtered or cut result holds more. Also stricter.
- A window function over a category is refused even where its partitions are large.
- A result that carries a category needs a row identifier in the source table; without one the statement
  fails.

## What is still possible

These are accepted, with the list in ADR 0177.

- A category that is the `MIN`, `MAX` or `GROUP_CONCAT` of five records or more, including a value pushed to
  the front by arithmetic without a condition.
- A flag (`SUM(CASE WHEN state = 'x' THEN 1 ELSE 0 END)` per key). It answers what a `WHERE` filter answers.
- Numbers and dates of one record.
- Duplicated or denormalised rows count as separate records, as they do in a listing.

## The national-ID pattern

The pattern also had an alternative, `tin`, with no word boundary, so "distinct 1524" read as a tax number
(ADR 0179). It now needs to stand alone or to be followed by `no`, `num` or `number`. The other alternatives
are unchanged.
