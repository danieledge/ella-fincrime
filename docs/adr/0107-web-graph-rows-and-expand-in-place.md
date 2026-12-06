# 0107. Graph rows from handles, and expanding a node in place

Status: accepted, 2026-12-06

## Context

The graph renderer read rows with `id, label, type` and `source, target, type`. Real graph handles
have other column names, and the expand buttons were disabled.

## Decision

- `toGraphRows` turns server node rows (`node_id, node_kind`) into node rows, mapping the token
  family to a node type, and takes the first two columns whose role is `id` as the ends of an edge.
  Rows already in the older form pass through unchanged.
- `GraphView` takes an optional `onExpand`. When present, the selection panel shows "Expand links".
  It calls `POST /handles/{id}/neighbours`, reads the two new handles, and merges what is new into
  the drawn graph. When absent, the old disabled buttons and their reason stay.
- Expanding only ever sends a node token already in the picture, to a read-only endpoint.

## Consequences

- Links the server returns have no evidence column, so they are all drawn. The evidence rule for
  edges still applies to data that carries one.
- Expanding adds to the picture for the life of the widget. Reloading starts again from the handle.
