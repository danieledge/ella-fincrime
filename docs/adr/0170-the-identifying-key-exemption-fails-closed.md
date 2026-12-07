# 0170. The exemption for counts per identifying key fails closed

Status: proposed, 2026-12-07

## Context

ADR 0168 switches a small-count weight off when every key of the grouping is an identifying column, so a
count of transactions per customer keeps working. The check treated a key it could not resolve
(`("?", "?")`) and a column that was never profiled for the caller as identifying, because the strictest
class is also the identifying class. A GROUP BY on a select-list alias (`SELECT tier AS zz, COUNT(*) ...
GROUP BY zz`) was unresolved, so the weight was switched off and a group of two was shown. An ordinal
(`GROUP BY 1`) resolved to no column at all and so happened to stay on.

## Decision

1. A key is identifying only if every column in it resolved to a base column, was profiled for this caller
   (`SchemaCache.profiled`), and is classed as identifying. Anything else keeps the weight on. A key with no
   column in it, an empty field name (search) and a key mixing an identifying and a non-identifying column
   keep it on too.
2. GROUP BY, PARTITION BY and DISTINCT keys are resolved through the select list before the decision. An
   ordinal is replaced by the expression it points at (a `*` or an ordinal past the list is unresolved). A
   bare name is read as the alias and as a column of the FROM items, and the sources of both are kept,
   because the engine decides which wins when they differ.

## Consequences

- `GROUP BY 1` over an identifying column now keeps its counts per person, which it did not before.
- Grouping by an alias of a category is suppressed like grouping by the category.
- A count per key that cannot be traced is suppressed when small. That can hide a harmless row; it cannot
  show a harmful one.
