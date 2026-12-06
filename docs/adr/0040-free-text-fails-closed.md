# 0040. Free text fails closed: withheld unless a measured redactor qualifies

Status: accepted, 2026-12-06

## Context

The vault removes values it knows (638 of 638 in the corpus of docs/adr/0034) and identifiers
that match a pattern. A name that is in neither passes through free text. With the pattern and
dictionary detectors alone, 85 percent of uncommon names left in the output on the corpus of
docs/adr/0041, the same figure as the 86 percent in 0034 on its smaller corpus. The MVP is
cloud-only through a gateway, so free text is where the privacy risk that is left sits:
narratives, adverse media, emails, analyst notes, uploaded documents, text typed to teach a
concept.

Detection cannot be called the control while its measured recall on names is this low, so the
control is exclusion, and detection is how a deployment earns the right to send text.

## Decision

1. A field is free text when its data class is `free_text` (`policy.DataClass.FREE_TEXT`), when
   the semantic layer gives the column role `text`, or when a dict key is one of a short list
   (`freetext.FREE_TEXT_KEYS`: narrative, note, notes, comment, comments, teach_text, memo,
   snippet, ...). The key list is deliberately narrow. Generic names such as `text` and `body`
   also carry text the system wrote, and an earlier draft that included them withheld the
   model's own answers.
2. By default no free text goes to a T1 or T2 model. It is replaced by a `TEXT_nnn` token (which
   an authorised reader can rehydrate) and the fixed placeholder
   `[free text withheld: no approved redactor]`. The same call returns a structured notice
   (`code`, `source`, `reason`, `chars`, `policy`) that holds no text from the case. The graphs
   return the notices of the run under `free_text.notices` and the gate's state under
   `free_text.status`. The API and the web app can show them as they are.
3. Free text may go to T1 or T2 only through a `FreeTextGate` holding a redaction pipeline and
   that pipeline's `Qualification`, which says how it did on the held-out split of the labelled
   corpus. The gate is open only when all of these hold: the pipeline's fingerprint is the one
   that was measured (so a different model, detector or setting closes it); the measurement is
   on the held-out split; there are at least `min_samples` labelled spans of each gated kind;
   and recall for each gated kind is at least the deployment's threshold, taken at the point
   estimate or at the lower end of the 95 percent interval (`bound`).
4. The threshold is per deployment: `ReleaseGate(min_recall={"NAME": 0.95}, min_samples=300,
   bound="wilson_lower")` by default. The gate is checked every time, against the stored counts, so
   tightening it closes it at once. The gate's status, including the measured recall and
   interval, the corpus hash and the pipeline fingerprint, is stored in the run record
   (`RunRecord.free_text`) next to the notices.
5. Routing enforces the same thing. A request whose prompt carries redacted free text is labelled
   `freetext_scrubbed` (the graphs set this from the vault's notices), and `Router.decide`
   refuses that label for a T1 or T2 deployment unless the deployment's `RoutePolicy.free_text`
   gate is open. The denial reason is the placeholder text plus why the gate is closed. Route
   policy version is `route/v2`.
6. A redactor that raises (model not installed, local endpoint down) closes the gate for that
   text: it is withheld with `code: free_text_redactor_failed`. A pipeline that could not run is
   not a pipeline that found nothing.
7. The outbound scanner stays the last gate and is unchanged. It still blocks any known value and
   any identifier-shaped value in the final request, whatever the gate decided.
8. Replay: the placeholder and the redacted text are part of the stored request, so replay
   under the same policy reproduces the request hash. Replay under a different gate state builds
   a different prompt; `ReplayChatModel` then says the free-text pipeline or its qualification is
   not the one the run used, instead of a general mismatch.

What a person types as the question or an utterance (`question`, `utterance`, `message`) is
instruction text, not evidence. Withholding it would stop the product, so it keeps the strict
scrub of 0033 (two capitalised words count as a name) and the scanner, plus the pipeline when the
gate is open. A deployment that wants it withheld as well sets
`ReleaseGate(instruction_text="gate")`. This is a stated gap: a typed lower-case name still goes
out. It is the user's own text in the user's own session, and the scanner and the strict scrub
bound it, but it is not zero.

## What this changes for the default deployment

Triage runs without the alert narrative; the model sees the placeholder and the structured
evidence. Ask runs without the free-text columns of tool results. Nothing in the graphs fails;
the answers have less to go on, and the notice says why. The tests in
`tests/test_free_text_policy.py` show a canary name in a narrative that never reaches a
prompt-capturing model in this state.

## What it does not do

- It does not make a qualified pipeline safe. The numbers in 0041 and 0042 are the evidence for
  what a pipeline does on generated text, not on a firm's own documents. A deployment that
  qualifies a pipeline should run its own labelled sample through `ella_vault.freetext_eval`.
- It does not cover text a tool returns under a key or column nobody marked as text. Marking
  comes from the semantic layer or the key list; an unmarked free-text column is treated as a
  category and its values are not withheld. Discovery should propose `role: text` for long
  string columns.
- Stand-in vaults (`TokenVault`, `PersistentTokenVault`) have no pipeline and always withhold.
  Production wiring uses `Vault.case(...)` with `Vault(free_text=gate)`.

## Consequences

Changes in other packages: orchestration calls `vault.free_text(...)` for the alert narrative,
labels requests, and adds `free_text` to the triage and ask outputs; `mask_rows` and `summarise`
in ella-tools gate text columns; the stand-in vaults gain the same methods through
`FreeTextMixin`. The API has to pass the gate to `Vault(free_text=...)` and
`RoutePolicy(free_text=...)`, store `out["free_text"]` with the run record, and show the notices.
