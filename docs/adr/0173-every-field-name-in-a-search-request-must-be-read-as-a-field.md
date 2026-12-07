# 0173. Every field name in a search request must be read as a field

Status: proposed, 2026-12-07

## Context

The search path has the same shape of risk as the SQL one: a walker (`_walk_fields`) looks for field names
in the positions it knows, and a field name in a position it does not know is unchecked. The connector's
validator is a closed grammar that refuses unknown keys and query and aggregation types, so no request
reaches the engine that way today. The test attacks (filters, filter, sub-aggregations three deep, range and
histogram aggregations, ordering by a sub-aggregation, `constant_score`, `must_not`, `exists`, wildcard
`multi_match`, `_source` and `fields` as objects) were all refused already. The check should not rest on the
validator alone.

## Decision

1. `_walk_fields` records the path of every string it reads as a field name. `_unread_names` then scans
   every key and value in the body. A string that names a known or denied field and was not read as a field
   is stray. A stray denied name is refused with `denied_column`. Any other stray known field is added to the
   restricted uses, so an identifying field there is refused with `pattern_on_identifier`.
2. The names an author chooses for aggregations and filter buckets are consumed, so an aggregation called
   after a field is not a reference to it.
3. The small-count exemption (ADR 0170) applies to buckets as well: a bucket key with an empty field name
   keeps its weight on.

## Consequences

- A request that uses a field name as a literal (`"missing": "occupation"` when that field is denied) is
  refused. That is a rare and harmless refusal.
- The check runs in `prepare`, before the connector's validator, so it also covers a validator that is later
  loosened.
- The test engine does not run `filters` or `filter` aggregations, so small buckets from them are not
  exercised end to end. The weight for them is the same bucket `doc_count`.
