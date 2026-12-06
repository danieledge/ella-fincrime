# 0101. Link analysis drawn as SVG, not Sigma.js

Status: accepted, 2026-12-06

## Context

docs/ui-ux.md and PLAN.md row 8 pick Sigma.js 4 with graphology. Sigma draws to WebGL. Every
node must be reachable by keyboard and named for a screen reader, and node shape and edge dash
must carry meaning, not just colour. A canvas gives none of that for free.

## Decision

The first version draws the graph as SVG from a deterministic graphology layout
(`graphology-layout-forceatlas2`, fixed seed and iteration count). Each node is a focusable
button with a spoken name, arrow keys move between neighbours, and a table twin lists the same
nodes, links and highlighted paths.

## Consequences

- Fine up to a few hundred nodes. Past that the view should hand over to Sigma, which is why the
  shaping code (`shape/graph.ts`) is separate from the drawing.
- Graphology stays, so the switch later is a renderer change only.
