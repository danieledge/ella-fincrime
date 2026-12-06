# 0034. Leakage evaluation: canaries through the graphs, and a labelled corpus

Status: accepted, 2026-12-06

## Method

Two measurements, both offline and seeded.

1. Canary run (`python -m evals.leakage_eval`, asserted in tests/test_leakage.py). Every raw
   identifier in the synthetic warehouse is a canary: customer ids and names, account ids,
   counterparty ids and names (200 values). Five more are typed in: a name and an IBAN in a
   question, a name inside concept-teaching text, a name and a phone number in note text. The ask
   graph (through the API, follow-ups and concept teaching included) and the triage graph (eight
   alerts) run with the new vault and a prompt-capturing model; a second triage test sends the
   run over the OpenAI adapter to a scripted server and searches the wire bodies. After each run
   the prompts (messages, tools, schemas), the responses and the audit log are searched for every
   canary, folded the same way the vault folds. A positive control plants the canaries in text
   (plain, double-spaced, with zero-width characters, upper case) and the search must find all of
   them, and a run with a vault that scrubs nothing must show hits. Without those a zero means
   nothing. (The control caught a bug in the first version of the search, which compared a tuple.)
2. Detector precision and recall (`python -m ella_vault.evaluation`). A generated corpus of 600
   documents from templates (payment references, KYC notes, adverse media, emails, document
   text) with labelled spans. Names come from three pools: common, held-out and invented, so the
   result does not rest on the detector's own dictionary. Distractors (organisations, places,
   product names that look like names) measure over-redaction. Scored once with no case
   knowledge, and once with the case parties registered.

## Results (seed 7)

- Canary run: 0 leaks of 200 registered canaries on prompts, responses and traces, for both
  graphs. 0 leaks of 5 typed canaries on prompts and traces. The API echoes a user's own question
  back to that user, so typed canaries are not checked on responses.
- Detector alone: structured kinds (IBAN, card, email, phone, postcode, IP, date of birth,
  address) precision and recall 1.0 on this corpus; national id precision 0.972. Names: precision
  1.0, recall 0.47.
- Full scrubber with parties registered: known values 0 of 638 left. Unknown values 237 of 1330
  left, all names: common names 6 percent, held-out and invented names 86 percent. Over-redaction
  5.8 percent of distractors, 58 documents withheld whole.
- Strict mode (pair heuristic): unknown-name leak near 0 on this corpus, name precision 0.81,
  over-redaction 0.24.

## Limits

The corpus is templated, so the structured-kind numbers are flattered and the strict-mode
number most of all. The honest figure for an unknown, uncommon name in free text is the 86
percent. The control that holds is registration: parties from the case data are known and are
removed exactly. Free text that names someone outside the case data is the residual risk, and
the mitigation is withholding whole documents, not detection. Document-style free text is
measured by the corpus; the synthetic alerts carry no document text, so no graph run feeds a
document through.
