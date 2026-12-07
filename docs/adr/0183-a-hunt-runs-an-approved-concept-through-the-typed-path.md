# 0183. A hunt runs an approved concept through the typed path

Status: proposed, 2026-12-07

## Context

A finding from exploration is a guess backed by queries. To act on it over everyone it has to become
a definition a person can read, someone else can approve, and code can run.

## Decision

- The source's tables and columns become a semantic model as they are, with the column classes the
  explorer worked out. Nothing is renamed to canonical names.
- A draft concept is the model's proposal if it validates against that model. Otherwise it is the
  filter of a single-table query the finding cites. A filter with any part a concept cannot hold is not
  taken at all, since a rule with a condition missing is a different rule. A person may write the
  definition instead. The origin is stored and shown.
- Approval follows the existing registry rules: an author cannot approve their own concept.
- A hunt accepts an approved shared concept only. It runs through the ask path's planner, tool runtime
  and evidence ledger: matching rows grouped by an identifying column, counted, totalled and ranked,
  with the size of the table beside them. The result handle is not marked as an assumption, so the
  normal export rules apply to it.

## Consequences

The concept language has no aggregates, so "five or more in the window" is not part of the concept. It
is a parameter of the hunt, suggested from the cited query's HAVING clause, shown to the person and
recorded in the audit event, but not approved by the second person. Ranking is by count, then total.
Leads and subjects are capped at 500 and the screen says when the cap was reached.
