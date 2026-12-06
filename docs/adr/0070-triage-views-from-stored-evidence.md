# 0070. Triage views are composed from stored evidence

Status: accepted, 2026-12-06

## Context

The triage screen needs flow, timeline, network and record views. A view that ran its own source query would give figures that are not in the evidence ledger.

## Decision

GET /triage/{id}/views builds four view specs (sankey, timeseries, graph, table) from the snapshot of the run's transactions evidence. Rows are cut by plain code, stored as handles for the caller, and read back through GET /handles/{id}/rows, which masks them. Specs are completed and validated against the run's evidence ids, and fall back to a table when validation fails. A slot with nothing to show says why. The Documents tab has no backend; the response carries a note that no document source is connected.

## Consequences

No new source query is made. Handles expire, so a spec is recomposed on each request and gets fresh handles. Pinned widgets can outlive their handles; the board says so.
