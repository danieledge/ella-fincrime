# 0035. Replay under real models: store the calls, replay from the record

Status: accepted, 2026-12-06. Supersedes the limit stated in ADR 0004.

## Decision

- Every model call is recorded in a `RunRecord`: the exact tokenised request (messages, tools,
  schema), the model alias, the provider-reported model, parameters (temperature, max tokens),
  the route decision, the raw output, tool calls, usage, cost, latency and flags
  (`output_leak`, `model_drift`). Tool results are added with their evidence id and hash.
- `RunRecordStore` keeps versions, append-only, with a body hash checked on read. Records hold
  only tokenised text and no credentials.
- Replay serves each stored output to a re-run of the graph through `ReplayChatModel`, which
  hashes every request and raises `ReplayMismatch` if the request differs, if the graph makes
  more or fewer calls, or if there is no record. The model is not called. Replay is therefore
  exact for a real model, which re-generation never is.
- A re-run with a live model is explicit (`RunRecordStore.rerun`). It writes version n+1 with the
  parent version and a note, and leaves earlier versions replayable.
- The GET /runs/{id}/replay endpoint split foreseen in ADR 0004 becomes: replay (from the
  record, exact) and re-run (new version, reported as agreement with the previous version).

## Gap

Nothing calls the recorder from the API yet: that is an API change (see the hand-off). Tool
results are recorded by an explicit call, not hooked into `ToolRuntime`.
