# 0004. Replay is byte-exact only because the model is the deterministic fake

Status: accepted, 2026-12-06

## Context

The E0.3 criterion says replay reproduces the stored output byte for byte. docs/agent-graphs.md
section 14.3 says that is not guaranteed with a real model, even at temperature 0, and splits
replay into reconstruct, re-verify and re-generate.

## Decision

- `GET /runs/{id}/replay` re-runs the whole graph over the stored evidence snapshots (the
  connectors are not called), with the pinned model id and prompt version, and compares canonical
  JSON with the stored output. A different model id or prompt version returns 409. A byte
  difference returns 409 and writes `run.replayed` with `match: false` to the audit log.
- With `FakeChatModel` this is exact, and the test suite relies on that.
- With a real provider the endpoint would be re-generate in the design's terms and would not be
  expected to match. When a real adapter lands, the endpoint is split: re-verify (deterministic
  nodes plus the checker over the stored model output) stays exact, re-generate reports agreement.
- Evidence ids include the run id, so a replay must reuse the original run id. That is why
  the run id is part of the stored inputs.

## Consequences

A tampered snapshot changes the citation check result and so the output, which the replay test
uses to show divergence is caught.
