# 0042. Local NER redactor: spaCy and Presidio, and which models are allowed

Status: accepted, 2026-12-06

## Decision

`NerRedactor` (ella_vault.redact_ner) runs a spaCy model, directly or through Presidio's analyzer,
on CPU with no network. It is an optional extra (`ella-vault[ner]`); the base install and the
default tests do not import it, and its tests carry the `ner` marker and skip when it is absent.
It was installed in a separate environment and measured; results are in the README.

Models: en_core_web_sm and en_core_web_md 3.8.0. Both carry MIT in their metadata. Their
training data is OntoNotes 5, which Explosion lists as licensed for commercial use, and the
lemmatiser tables use WordNet 3.0 (permissive). The loader reads the model's licence from its
metadata and refuses anything not on `ALLOWED_MODEL_LICENCES`, so a CC BY-NC model fails at load.

## Findings

- Presidio gives the same PERSON spans as spaCy on its own: identical recall (0.572 for sm).
  Its value here is the recogniser framework, not better names. It adds about a second to start-up.
- md is better than sm: 0.705 against 0.572 on held-out names; both leave uncommon invented names
  to be caught by the capitalised-word rule. Small models often label a rare name as ORG; adding
  ORG labels raises union recall (0.943 to 0.959 with md) and over-redaction (0.39 to 0.41).
- Alone, NER does not reach the gate. The union with the pattern, script and capitalised-word
  redactors does most of the work, and NER mainly adds names in running prose.
- Cost: 6 to 7 ms per document median, 10 to 16 ms p95, 160 to 370 MB resident, 2 to 3 s to load.

## Not adopted

GLiNER multi and PII models (Apache-2.0) and dslim/bert-base-NER (MIT) have permissive model
cards but need PyTorch and a much larger download; they were not installed or measured.
dslim's training data (CoNLL-2003) has its own terms that need clearing first. Both are the next
things to try for other scripts. Licences are in THIRD_PARTY.md.
