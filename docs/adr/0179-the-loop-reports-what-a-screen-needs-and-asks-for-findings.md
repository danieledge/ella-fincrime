# 0179. The loop reports what a screen needs, and asks once for findings

Status: proposed, 2026-12-07

## Context

The proof of concept shows a run as it happens. In recorded runs with a real model, no run called
`record_finding` or `emit_view`: the model put everything in its closing text, where nothing can be
cited, reviewed or promoted.

## Decision

- The loop adds `schema`, `schema_object`, `refusal` and `budget` events, and `tool_result` carries the
  exact text the model was sent. Every one is built from what the model is already allowed to see:
  names and classes of readable columns, scrubbed statements, a refusal code and its fixed message.
- The system prompt and the descriptions of `record_finding` and `emit_view` say plainly that findings
  and views are how work reaches the user, with the shapes to use.
- A use case may set `require_findings`. An answer with queries behind it and no finding is then sent
  back once with that request. The model may still answer that there is nothing.
- Replies and tool results not yet sent are scrubbed again just before sending, because a tool in the
  same turn can register a value that an earlier message already holds. The outbound scan runs after
  and still blocks.

## Consequences

The rescrub means a value the model wrote itself can come back to it as a token once a column holding
it has been read. That says the value is present, which the equality test accepted in ADR 0177 already
says.

## Added after a real-model run

The national-ID pattern has an alternative, `tin`, with no word boundary, so a model writing
"distinct 1524 rows" or "routine 9000" reads as a tax number. A real run ended on this after five
findings. The scan is not changed here. A tool whose text it stops is now refused with advice to
reword, and where that pattern is the only reason, the model's blocked text is dropped from the history
so the next request can be sent. Any other reason ends the run as before, and so does a fifth case of
this one. Whether to give the pattern a word boundary is a decision for the owner of the vault. It was given one in
ADR 0185.
