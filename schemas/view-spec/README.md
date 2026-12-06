# View specs (v1)

A view spec says how to show a result. It never carries the data. It names result handles (`h_...`) and
evidence ids (`EV-...`); the browser fetches rows with `GET /handles/{id}/rows` under the user's own role.
Design background: `docs/ui-ux.md` section 4.

## Files

| File | What |
|---|---|
| `envelope.schema.json` | Fields every spec has |
| `common.schema.json` | Shared definitions: handle, evidence id, field name, format, plain text, column |
| `<kind>.schema.json` | One per kind: `table`, `stat-tiles`, `timeseries`, `sankey`, `graph`, `distribution`, `comparison` |

Each kind schema is `envelope` plus the kind's `data` and `body`, with `unevaluatedProperties: false`.
Validate a spec against the schema named by its `kind`. The server does the same before it sends one
(`ella_orchestration.viewspec.validate_view_spec`), so the browser can treat a received spec as valid and
still check it with Ajv (draft 2020-12) as a second line.

## Envelope

```json
{
  "specVersion": "1.0",
  "id": "vs_ab12cd34",
  "kind": "table",
  "title": "Five wholesale customers",
  "caption": "plain text only",
  "notice": "optional plain text, set when the server degraded this view",
  "data": { "handle": "h_7c2e91", "rowCount": 5, "sampled": false },
  "evidence": ["EV-0123456789abcdef"],
  "provenance": { "runId": "run_...", "node": "choose_views", "engine": "sql-warehouse" },
  "a11y": { "summary": "Table of 5 customers." },
  "body": { }
}
```

Rules: `title`, `caption`, `notice`, labels and `a11y.summary` are plain text (no `<` or `>`, no markdown).
Field names refer to columns of the handle's schema. There are no expressions, URLs or HTML anywhere.
`data` shape per kind: `table`, `timeseries`, `sankey`, `distribution` use `{handle, rowCount?, sampled?}`;
`graph` uses `{nodes, edges, nodeCount?, edgeCount?, sampled?}` (two handles); `comparison` uses
`{left, right}`; `stat-tiles` has no `data`, each tile names its own handle and field.

A spec that fails validation is repaired once on the server. If that fails too, the server sends a `table`
spec for the underlying handle with a `notice`. The browser never receives an invalid spec.

## Streaming (SSE)

`POST /ask` with `Accept: text/event-stream` (or `?stream=true`) streams frames of the form
`event: <name>` / `data: <json>`. Every payload has `run_id` and `seq` (0, 1, 2, ...).
The same events are stored and returned by `GET /ask/{run_id}`.

| Event | Payload (besides `run_id`, `seq`) |
|---|---|
| `run_started` | `kind` (`ask`), `question` |
| `step_started` | `step` (node name) |
| `step_finished` | `step`, `ok` |
| `text_delta` | `text` (narrative chunk, tokens in place of names) |
| `view_spec` | `spec` (validated, as above) |
| `ambiguity` | `term`, `candidates` [{`concept_id`, `version`, `label`, `definition_text`, `count`}], `allow_assumption` |
| `interrupt` | `interrupt_id`, `kind` (`choose_concept`, `confirm_concept`, `define_concept`), `prompt`, `options`, `preview` |
| `run_finished` | `status` (`done`, `waiting`, `refused`), `answer`, `handles`, `assumptions` |
| `error` | `message` |

After `ambiguity` or `interrupt` the run stays open with `status: waiting`; answer with
`POST /ask/{run_id}/respond` and the stream (or a new `POST` with `stream`) continues.
Names and other direct identifiers appear as tokens in text and specs. Real values come only from
`/handles/{id}/rows` for roles allowed to see them.
