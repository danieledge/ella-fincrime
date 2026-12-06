# 0014. Business-concept registry, and where it differs from docs/business-concepts.md

Status: accepted, 2026-12-06

## Context

Defined terms ("wholesale customer", "recent") must compile to a query predicate by code, with
no model-written SQL, and must be governed. `docs/business-concepts.md` describes the design
from the product side. Building it showed a few places to change.

## Decision

`ella-concepts` holds YAML concepts in a versioned SQLite store. A definition is a typed
expression tree (`all`, `any`, `not`, `eq`, `in`, `gt`, `lt`, `between`, `within_last` with
parameters, `related`) that a deterministic compiler turns into the SDK predicate. Versions are
immutable (triggers). Approving a new version retires the previous approved one.

Where the built registry departs from the note (see the note for its own wording), all
deliberate:

- The definition is an expression tree validated against the dataset field lists, not a
  free-text `where` string. A string would put a SQL parser in the trust path.
- Entities use the dataset names of the semantic model (`customers`, `transactions`).
- Scope is `personal | shared` only. A narrower team scope has no owner we can check today.
- Test cases use a `count_range` (min, max over the synthetic or live count), which is what a
  data owner can state without knowing row ids.
- An admin may approve, as may an `approver`, but never the author, admin or not.
- A superseded approved version keeps the label `approved` for old runs and replays; it is never
  selected for new questions.
- An author's own in-review draft never displaces the approved version for anyone, including
  the author.

Resolution is lexical (normalised exact and synonym match, listed near-misses) behind a
`Matcher` interface so embeddings can replace it. Anything short of one exact match returns an
`Ambiguity` with candidates and live counts, or an assumption when the caller allows it.

## Consequences

Seed concepts (`wholesale_customer`, `recent`, `high_risk_country`) ship as approved sample
data and are seeded with an audit event. Concepts are code-reviewed YAML, not model output.
