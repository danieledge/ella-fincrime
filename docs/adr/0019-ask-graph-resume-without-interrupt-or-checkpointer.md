# 0019. Ask graph: resume by re-running, no LangGraph interrupt or checkpointer

Status: accepted, 2026-12-06

## Context

`resolve_terms` may need to ask the user. LangGraph's `interrupt` needs a checkpointer, which
means a second durable store with its own schema and no replay guarantee.

## Decision

The ask graph (the only code that imports `langgraph`) never holds state between requests. A
waiting run stores an interrupt id derived from run id, kind and term. `POST /ask/{id}/respond`
re-runs the graph from the start with the stored responses and the first reading of the
question (`carry.understood`), so it needs no checkpoint. Concept resolution is deterministic
for the same registry state, and a user's explicit definition or choice is applied before
resolution so it wins.

Runs are append-only segments (one per answer or response). Replay re-runs the last segment's
inputs under the pinned fake model with the tools in replay mode, resolving concepts at the
versions the original used and checking that every handle's evidence still hashes to its
recorded value. Taught concepts are idempotent: the same definition again reuses the existing
draft.

## Consequences

After a response the question is not re-read (the carried reading is reused), but planning
and everything after it run again. If a checkpointer is wanted later it can sit
behind the same two entry points.
