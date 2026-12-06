# 0016. Two-layer query IR and the planner

Status: accepted, 2026-12-06

## Context

The model has to ask for data without writing SQL, and it must not be able to claim that a
concept is approved or name a version.

## Decision

The model produces a `QuerySpec`: entity, filters (field, window, related, in_handle, concept
by id, any, not), group_by, aggregates, order_by, limit. It has no SQL field and rejects
unknown keys. The planner turns it into a `QueryIR`: concept ids become predicates from the
versions pinned for the run, relative windows become dates from the `as_of` date, token
literals are detokenised on the trusted side, join paths come from the semantic model, and the
limit is checked against `HARD_CAP` (500). The IR compiles to dialect SQL for sql-warehouse and
to the search DSL for search-index, always through the existing validators.

Anything the IR cannot say is rejected with a message the model gets back once for a repair
round, then the run is refused. Raw identifiers typed by a user are not accepted as filter
values: only tokens, which the planner resolves.

## Consequences

The evasion battery in `tests/test_ask.py` covers smuggled SQL, write verbs, unbounded limits,
unknown tables and a concept presented as approved. Each is refused before anything reaches a
connector.
