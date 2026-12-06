# 0120. Discovery reads entity scope, keeps one field per attribute and caps name-only evidence

Status: accepted, 2026-12-06. Supersedes the "known false auto-accept" in docs/adr/0094.

## Context

On a real OpenSearch the evaluation of docs/adr/0094 counted 4 false auto-accepts in 37
bulk-eligible fields (10.8 percent), top-1 82 percent, ECE 0.112. All four came from one shape:
a transaction document that carries a denormalised copy of its customer, as a nested group or as
prefixed fields. The copy's `ctry_cd` was mapped onto the transaction's counterparty country at
0.99, with no review flag in some cases. Nothing in the mapper knew which entity a field belonged
to, nothing stopped two fields from claiming one attribute, and a good name match alone could
reach the bulk-accept floor of 0.9.

## Decision

1. Entity scope (`scope.py`). Columns are grouped by a nested path prefix or, for flat fields, a
   shared leading word (at least three columns). A group is judged a copy of another entity when
   it has at least one entity-specific signal (its name says so, it joins to the other entity's
   best key, its fields fit that entity exclusively) and two points in all, a repeat of
   attributes the object already has counting as one. A copy is not a candidate for the
   object's own attributes. It is read in a second pass as its own entity, and the object is
   marked denormalised and needs-you. A group with some evidence but not enough is flagged
   "scope unclear", not mapped silently.
2. One field per attribute. A second column that fits an attribute almost as well as the chosen
   one is a rival and both are flagged ("competes with"). Two columns holding the same values
   row for row are an alias and are not flagged. A key chosen on uniqueness alone (name evidence
   below 0.5) is compared against rivals at the candidate floor.
3. Name-only cap. When a mapping's only support is the name (no value, structure or sibling
   evidence at 0.6 or more), confidence is capped at 0.84, below the bulk floor, and the field
   says so.
4. Disagreement forces review. A name that fits one attribute while the values fit another, a
   name that fits but values that do not, a name sitting inside a copy: each flags the field and
   sets needs-you. A field named like an attribute whose values do not fit it is left unmapped
   and flagged, not dropped quietly. If the object's own entity is uncertain, none of its fields
   is settled.
5. Calibration refitted on the dev union (standard, denormalised, adversarial sets) with the new
   flags in place (`evals/discovery_eval.py --fit`).

## Measured

Synthetic data; the name pools were written beside the synonyms, so the held-out numbers show
how the checks behave, not how an unknown estate will go. Held-out names share nothing with dev.

| set | top-1 | top-3 | false auto-accept | ECE | flagged |
|---|---|---|---|---|---|
| real OpenSearch, before (ADR 0094) | 82.0% | 98.0% | 4 of 37 | 0.112 | 43% |
| real OpenSearch, now, same 12 variants | 91.3% | 98.0% | 0 of 26 | 0.041 | 58% |
| real SQL Server, before | 92.0% | 98.0% | 0 of 39 | 0.025 | 31% |
| real SQL Server, now | 92.0% | 98.0% | 0 of 29 | 0.038 | 49% |
| in-process standard held-out | 92.0% | 97.3% | 0 of 121 | 0.043 | 46% |
| in-process denormalised search, held-out | 91.3% | 97.3% | 0 of 51 | 0.038 | 57% |
| in-process adversarial, held-out | 80.7% | 87.3% | 0 of 118 | 0.049 | 55% |
| real OpenSearch, copy shapes and traps, held-out | 77.3% | 85.3% | 0 of 26 | 0.077 | 62% |
| real SQL Server, traps, held-out | 78.7% | 85.3% | 0 of 30 | 0.076 | 55% |

The adversarial set holds look-alike names (customer_id beside counterparty_id, amount beside
fee_amount, created beside created_by), constant columns, mixed-format columns and decoy columns
named like a canonical field holding unrelated data. Every wrong mapping on it was flagged
(62 of 62 in-process held-out); the cost is accuracy on those fields, which fall to review.

## Consequences

- The target of zero false auto-accepts holds on every held-out set measured, with the denominators
  above. A zero over 26 to 121 eligible fields is a bound, not a guarantee: with 26 trials the
  95 percent upper limit on the rate is about 11 percent.
- Review burden rose by 15 points on the standard held-out set (31 to 46 percent) and more on
  copy shapes. Most of the extra flags are name-only caps and key rivals. This is the price of
  the guarantee and an owner may want to tune the cap.
- Group names such as `party` and `kyc` appear in `ENTITY_NAME_WORDS`, so some held-out copy
  groups are recognised by name. A group with no name hint is flagged as unclear rather than
  recognised.
- Mixed-format columns cannot hold a typed mapping on a real server. The loaders map them to
  keyword (OpenSearch) and nvarchar (SQL Server), as a careless estate would.
