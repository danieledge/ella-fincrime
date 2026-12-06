# 0108. Screens and charts load on demand

Status: accepted, 2026-12-06

## Context

The single bundle was 1.3 MB. About 1.8 MB of the unminified source was the chart library, which
only three of the seven views use.

## Decision

- Each screen is a lazy route, so a page does not carry the code of screens that may never open.
- The timeseries, sankey and distribution views load when the first one is drawn. The plain table
  twin lives in its own file so the graph and the table do not pull the chart library in.
- `chunkSizeWarningLimit` stays at 900 kB so a regression shows in the build output.

## Consequences

- The entry chunk is about 720 kB. The chart chunk loads on the first chart, with a short loading note.
- Tests that draw a chart wait for it with `findBy`.
