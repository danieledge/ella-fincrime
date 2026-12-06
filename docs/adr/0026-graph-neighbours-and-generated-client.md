# 0026. Graph neighbours and a generated client

Status: accepted, 2026-12-06

## Context

Graph expand buttons were disabled, graph node rows were masked under the wrong token family, and
the web client's types were written by hand against guesses.

## Decision

- `POST /handles/{id}/neighbours` takes a node token (ACCT, MERCHANT or PERSON) that is in the
  caller's graph. It builds an ordinary query spec and runs it through the planner, the SQL
  validator, the tool runtime, the evidence ledger and the handle store. It returns two new handles,
  nodes and edges, owned by the caller. It is audited as `graph.expanded`.
- Node rows carry `node_kind`, and the node id column has schema surrogate `by:node_kind`, so each
  node is masked as its own kind and matches the token on the edges.
- The closing `run_finished` event now carries `queries` (handle, label, language, text) and
  `followups`. Both are masked on the wire.
- The web client types come from the OpenAPI document. `scripts/export_openapi.py` writes it from
  the app object, a custom `openapi()` adds the stream event schemas, and `scripts/gen_api_client.sh`
  runs `openapi-typescript`. `--check` fails when either generated file is stale and runs in CI.

## Consequences

- A route or model change needs `make gen-api-client` and the result committed.
- The schema pages stay off in a real deployment. The document is built in process.
