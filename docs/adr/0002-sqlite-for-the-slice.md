# 0002. SQLite for the warehouse, the ledger, the audit log and the run store

Status: accepted, 2026-12-06

## Context

The architecture names PostgreSQL as the one mandatory datastore, DuckDB for analysis and a
Postgres checkpointer for LangGraph. The slice has to run locally with nothing to install.

## Decision

- The synthetic warehouse, the evidence ledger, the audit log and the run store are separate
  SQLite files under `data/` (git-ignored). The standard library driver is enough, so there is
  no new dependency.
- DuckDB is not added. Nothing in the slice needs more than the profile computed in Python.
- No LangGraph checkpointer. Runs are short and complete in one call; the run store keeps the
  inputs and the output. Interrupts and resume are not used yet.
- The ledger, audit log and run store reject UPDATE and DELETE with triggers. The audit verifier
  and the ledger hash check do not rely on those triggers (tests drop them and still detect edits).

## Consequences

SQLite has no roles, so "the application identity has no UPDATE grant" cannot be shown here.
That property moves to the Postgres store in the MVP. Concurrent writers are serialised by a lock
per store, which is fine for one API process and not for more.
