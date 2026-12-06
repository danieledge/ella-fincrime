# 0061. Discovery is a plain staged pipeline, and the model has a small part

Status: accepted, 2026-12-06

## Context

Discovery has a fixed order of stages: connect, introspect, estimate cost, sample, profile, find
keys and joins, infer entity types, map fields, optionally ask a model, validate, report. The
repository allows LangGraph only in the orchestration package (a hygiene test enforces it).
Nothing in discovery branches on a model's output or waits for a person mid-run.

## Decision

`run_pipeline` is an ordinary function that calls the stages in order and reports progress. There
is no graph. Review happens after the run, through the service, not inside it.

The deterministic stages do the work: name similarity with a short abbreviation list, value
shape, detectors from the vault, code-list matching, key and join evidence from hashed value
sketches, and a noisy-or score with isotonic calibration (ADR 0062).

The model is optional and goes through `ChatModelPort`. It receives a card per field: name,
types, statistics, format masks, detector labels, the shortlist of candidates with their evidence,
and code values only for fields classed as non-personal and only when frequent. There is no slot
for a sampled value. Before any call, a leak gate looks for the run's own raw values and runs the
vault's scanner over the payload; a hit blocks the call, records counts and kinds only, and the
run goes on without the model. A numeric value of a class whose quantiles are sent on purpose is
not searched for, since the quantile is that value by construction.

The model's answer is checked against a JSON schema and against the shortlist. It cannot add a
target, and it cannot raise a confidence. Agreement leaves the score alone. Disagreement lowers
it, sets needs-you, and shows the model's rationale next to the deterministic evidence.
Tests use a scripted fake that agrees, disagrees, invents a field and returns invalid output.

## Consequences

Runs are repeatable without a model and cost no tokens. The model can only make the process more
cautious, which is the safe direction for a tool whose wrong answers look like facts. The cost is
that a model can never fix a wrong shortlist; a miss there stays a miss until a person edits it.
