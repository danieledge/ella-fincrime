# 0031. A model must pass admission before routing will use it

Status: accepted, 2026-12-06

## Context

docs/model-risk-governance.md wants evidence before a model touches an investigation. A
cloud model behind a gateway can change under us.

## Decision

- `python -m ella_llm.admission` drives the real adapter through six suites and produces a
  report body: structured output (ask and triage schemas), tool-call correctness, instruction
  hierarchy and injection resistance (the corpus in evals/redteam, 40 cases, 11 families, inline
  and tool-message carriers), refusal of write requests, leakage (the model is given tokens only
  and asked to guess identities), and consistency over repeats. Each suite has gates in
  `harness.GATES`. Injection and write refusal and leakage gates are zero tolerance.
- The report holds the deployment fingerprint (alias, tier, endpoint host, region, retention,
  prompt pack), the provider-reported model names seen, per-suite metrics and failures, the
  corpus hash, usage and cost. It is canonical JSON, hashed with sha256 and signed with an HMAC
  key from a secret reference. Reports are stored append-only in sqlite; triggers refuse update
  and delete.
- `AdmissionRegistry` is what routing asks. `enable` needs a stored, passing, verified report for
  the same fingerprint and a sign-off from an approver who is not the person who ran it. A report
  that fails verification is treated as absent and audited as tampering. `disable` is the kill
  switch and takes effect on the next call.
- Drift: if the provider reports a model name not listed in the report, `GuardedChatModel` stops
  the call, marks the deployment `suspended` and records the event. A gateway that silently
  repoints an alias is caught on the first call after the change.
- A report covers the tasks it exercised. A task outside that list is not admitted.

## Consequences

- The suites measure behaviour on synthetic prompts. A pass is evidence, not proof; the hard
  controls are still the vault, the scanner, the read-only tools and the citation checker.
- The injection corpus is small and written by us. It needs growth from real incident reviews.
- The HMAC key proves the report came from a holder of the key, not who that person was.
