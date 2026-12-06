# 0018. View specs: server-completed, validated, degraded to a table

Status: accepted, 2026-12-06

## Context

The UI chooses widgets per answer. The model may propose them but must not be trusted for what
the browser renders.

## Decision

`schemas/view-spec/` holds JSON Schemas (draft 2020-12) for the v1 catalogue: table,
stat-tiles, timeseries, sankey, graph, distribution, comparison, under a shared envelope. The
model proposes kind, title, handle and body only. The server fills id, spec version, row count,
evidence ids, provenance and the accessibility summary (computed from the data, never taken
from the model), then validates with the schema plus semantic checks (handle exists and
belongs to the caller, fields exist in the schema, evidence belongs to the run). A failure
gets one repair call; a second failure degrades to a plain table with a visible `notice` and a
`viewspec.degraded` audit event. Specs carry handle ids, never data.

## Consequences

The web app validates the same schemas client side. Adding a view kind means a new schema file,
an entry in `VIEW_KINDS` and a test.
