# 0163. Exploratory results are labelled by code and promoted only as drafts

Status: proposed, 2026-12-07

## Context

ADR 0150 sets the principle: latitude and reliance trade off. This record covers how `ella-explore`
carries it.

## Decision

1. Every handle made by `run_query` or `run_code` is created with `assumption=True` and a
   `definition_basis` of `exploratory`, by the tool, not by the model. Handles made in governed mode from
   approved concepts are `governed`. The assumption guard in ella-concepts refuses exploratory handles for
   recommendations, indicators, exports and evidence packs. `assert_governed` gives call sites one
   function for it, and refuses a handle it cannot find.
2. Findings, views and events carry the exploratory label. A finding cites handles and query ids, and its
   figures are checked against the cited results. In governed mode an unmatched figure is refused; in
   exploration it is flagged.
3. Governed mode offers `run_governed_query` only: the typed spec over concepts that are approved. A draft
   or personal concept is refused by id.
4. A finding may carry a concept draft. `promote_finding` validates it as a `ConceptDef`, adds a citation
   to the run, and creates a draft through the concept registry with `promoted_from` set. It does not
   submit, approve or activate. The registry's own rules (a different approver, tests) apply from there.
   A question is answered as governed only by running it again against the approved concept.

## Consequences

- An investigator cannot carry an exploratory number into a report by accident; the guard stops it where
  the report is built.
- Findings and notes become a feed for the concept review queue, with a trail back to the run.
- The label is text the model does not control, but a user can still copy an exploratory number out of
  the screen by hand. That is a training matter, not a control.
