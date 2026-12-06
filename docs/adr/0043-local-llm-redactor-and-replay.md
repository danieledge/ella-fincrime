# 0043. Local-LLM redactor stub, routing and replay

Status: accepted, 2026-12-06

## Decision

`LocalLlmRedactor` calls an OpenAI-compatible chat endpoint inside the perimeter and asks for
JSON naming the exact substrings that are personal data, with a kind for each. The reply is
validated against a strict schema; malformed output raises `RedactorError`, which closes the
gate for that text (0040, point 6). Strings the model returns that are not in the text are
ignored, so a hallucinated span cannot shift offsets. It is T0 only: the client refuses a host
that is not in the configured perimeter list and does not follow redirects. The text under
review is untrusted and can contain instructions; the model only labels, its output is never
executed, and a bad answer fails closed.

It is tested against a scripted fake server on localhost. It has not been measured on a real
model, so no `Qualification` exists for it and no deployment should open the gate on it until one
does. It is a stub in that sense.

## Routing and record

`RoutePolicy.free_text` (route/v2) denies the label `freetext_scrubbed` to T1 and T2 when the gate
is closed. `RunRecord.free_text` stores the gate status and notices. `ReplayChatModel` takes the
current status and raises a specific mismatch when the pipeline fingerprint or the qualified state
differs from the recorded run, since the prompts would differ.

## Needed outside this package

The API must build the vault and route policy from deployment config with the same gate, load the
`Qualification` file at start-up, store `output["free_text"]` through `RunRecorder.set_free_text`,
return it in run and ask responses, and pass the status when replaying. The web app should show
the notice codes `free_text_withheld`, `free_text_redacted` and `free_text_redactor_failed`.
