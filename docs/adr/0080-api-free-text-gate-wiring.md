# 0080. Wiring the free-text gate into the API

Status: accepted, 2026-12-06

## Context

ella_vault holds a gate that decides whether free text may pass through a redactor to a model (ADRs 0040 to 0043). It is closed unless a measured Qualification says otherwise. The API built its vaults and route policy without it, so nothing in a deployment could open the gate, and a person could not tell from a response whether text had been left out.

## Decision

Settings carry the gate: ELLA_FREE_TEXT_PIPELINE, ELLA_FREE_TEXT_QUALIFICATION (a path, never a default), ELLA_FREE_TEXT_NER_MODELS, ELLA_FREE_TEXT_MIN_RECALL (0.95), ELLA_FREE_TEXT_MIN_SAMPLES (300), ELLA_FREE_TEXT_BOUND (point or wilson_lower) and ELLA_FREE_TEXT_INSTRUCTION (scrub or gate). `build_free_text` runs first in `build_services`.

- With nothing set, the gate is closed and free text is replaced by a placeholder.
- A qualification file with no pipeline name, an unknown pipeline name, or a file that cannot be read or parsed stops startup. A file that is valid but was measured on a different pipeline fingerprint leaves the gate closed and records why. Failing at start is better than quietly running closed.
- The same gate goes to the route policy and to every vault the API creates. The two stand-in vaults use FreeTextMixin, and the mixin gained `instruction_text`, so a typed question or an analyst note is scrubbed in strict mode on them as it already was on CaseVault.

Responses carry `free_text_notice`: state (none, redacted, withheld, redactor_failed, worst wins), whether the gate is qualified, the reason it is closed, the instruction mode, the pipeline name and one entry per notice with code, source, character count and occurrences. It never holds case text. The stored run output keeps its own `free_text` record and is not rewritten. POST /triage, GET /runs/{id}, replay, GET /ask/{id}, the SSE run_finished event and the triage workspace all carry it. /status carries the gate state, with detail for administrators only. Viewers never get a narrative.

Replay does not use ReplayChatModel. The API replays by running the graph again with the pinned model, so it compares the stored gate (pipeline, qualified) with the current one. If the policy changed, replay returns 409 with code free_text_policy_changed and a plain reason, because the second run would not be a replay of the first.

## Consequences

- A lowercase copy of a typed name can still pass the question scrub. The detector is case sensitive on names.
- Opening the gate is an operator act: measure, write the qualification, set two variables, restart.
- ReplayChatModel is unused by the API. If replay ever records model replies, it can take the gate status then.
