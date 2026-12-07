# 0182. Exploration runs are stored event streams with their own stores

Status: proposed, 2026-12-07

## Context

The API has to start an exploration run, show it as it happens and replay it. The ask path has one
vault, one handle store and one concept registry, all built around the modelled source.

## Decision

- A run is a thread. Each event is scrubbed again, string by string, and written to SQLite as it
  happens. The stream reads that table, so a live view, a reconnect and a replay are the same thing. A
  dropped connection does not stop the run. A run still marked running at startup is marked
  interrupted.
- Exploration has its own vault, handle store, run store and concept registry. An unmodelled source
  registers whatever it tokenises, and that must not start rewriting answers about the modelled source;
  concepts written over physical table names mean nothing there either. The handle routes look in both
  stores, with the same owner rule.
- Exploration is off unless `ELLA_EXPLORE_DEMO=1` or `ELLA_EXPLORE_DB` is set. The source is opened
  with the same read-only check as any other and is not offered if the account can write.
- Runs need the investigator role and belong to whoever started them. One run per person and three in
  all at a time. The use cases served have no `run_code` and no sub-tasks.

## Consequences

One source at a time, in one process. Running several API processes would need the run table to be
claimed, and the stream would poll rather than be woken. Handle ids are unique per store by
construction (run id and ordinal), not checked across stores.
