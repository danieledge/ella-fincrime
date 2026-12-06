# ella-vault

Per-investigation tokens, envelope encryption, an outbound scanner and a free-text scrubber.
Design and decisions: docs/adr/0033. Measured behaviour: docs/adr/0034.

    from ella_vault import Vault, LocalKeyProvider
    vault = Vault("vault.sqlite", LocalKeyProvider.from_ref("env://ELLA_VAULT_KEK"), audit=audit)
    case = vault.case("case-123")           # what the graphs get; it cannot rehydrate
    case.token("PERSON", "Jane Doe")        # PERSON_417, stable in this case only
    case.scrub({"note": "Jane Doe paid"})   # known values and detected identifiers replaced
    vault.rehydrate("case-123", text, actor, purpose="evidence view")   # audited, role-gated

Evaluation: `python -m ella_vault.evaluation` (seeded, about two seconds).

## Keys

The key-encryption key is a secret reference, never a value: `env://NAME` or `file:///path`. Its
value is `id:base64(32 random bytes)`; generate one with `ella_vault.crypto.new_kek_secret()`.
Each case has its own data key and lookup key, stored wrapped under the KEK.

## Rotating the KEK

1. Generate a new secret with a new id and store it in the secret manager next to the old one.
2. Start the service with both available: `Vault.rotate_kek(new_provider)` rewraps every case key
   under the new KEK in one transaction. Stored values are not re-encrypted.
3. `Vault.kek_ids_in_use()` must return only the new id. Switch the configured reference to the
   new secret and restart.
4. Delete the old secret after a backup taken before step 2 has aged out of retention. A backup
   holds wrapped keys, so the old KEK still opens it.

## Shredding a case

`Vault.shred_case(case_id)` deletes that case's wrapped keys. Tokens in stored runs stay but
cannot be resolved, and the case cannot be used again. It is not reversible.

## Free text

Free text is withheld from T1 and T2 models unless a configured redaction pipeline has been
measured on the held-out split and clears the deployment's gate. Out of the box no pipeline has
a measurement attached, so every free-text field goes out as `TEXT_n [free text withheld: no
approved redactor]` and the call returns a notice. Design: docs/adr/0040. Corpus and method:
docs/adr/0041. NER and licences: docs/adr/0042. Local-LLM redactor: docs/adr/0043.

    from ella_vault import FreeTextGate, ReleaseGate, Vault
    from ella_vault.freetext_eval import build_pipelines, qualify
    pipe = build_pipelines(ner_models=["en_core_web_md"])["patterns+script+caps+ner-spacy-en_core_web_md"]
    q = qualify(pipe)                       # measures on the held-out split, about a minute
    q.save("qualification.json")
    gate = FreeTextGate(pipe, q, ReleaseGate(min_recall={"NAME": 0.95}))
    vault = Vault("vault.sqlite", kek, audit=audit, free_text=gate)

Redactors, all local: `PatternRedactor` (the existing detectors), `ScriptRedactor` (non-Latin
runs), `CapsWordRedactor` (capitalised words not on the allow list), `NerRedactor` (spaCy or
Presidio, optional extra), `LocalLlmRedactor` (an OpenAI-compatible endpoint inside the perimeter,
untested against a real model). `RedactionPipeline` takes the union of their spans. The outbound
scanner still runs on the final request.

### Measured recall

Held-out split, 800 documents per split, seed 20261206, synthetic data. NAME recall is the share of
labelled name spans fully covered. Intervals are 95 percent Wilson. Residual leak is the share of
words of uncommon names that survive the whole path. Over-redaction is the share of distractor
spans (organisations with person-like names, places, codes) that were touched.

| Pipeline | NAME recall | Interval | Over-redaction | Uncommon-name leak | Median ms |
|---|---|---|---|---|---|
| patterns (today's detectors) | 0.148 | 0.131 to 0.167 | 0.08 | 0.83 | 0.2 |
| patterns + script + caps (base install) | 0.799 | 0.777 to 0.819 | 0.35 | 0.23 | 0.4 |
| spaCy en_core_web_sm alone | 0.572 | 0.547 to 0.597 | 0.08 | 0.38 | 6 |
| spaCy en_core_web_md alone | 0.705 | 0.681 to 0.728 | 0.09 | 0.24 | 7 |
| Presidio over en_core_web_sm | 0.572 | 0.547 to 0.597 | 0.08 | 0.37 | 7 |
| union with sm | 0.902 | 0.885 to 0.916 | 0.38 | 0.11 | 6 |
| union with md | 0.943 | 0.930 to 0.954 | 0.39 | 0.06 | 7 |
| union with md, ORG labels also redacted | 0.959 | 0.948 to 0.968 | 0.41 | 0.05 | 7 |

What this says and does not say:

- The best pipeline's point estimate (0.959) is above the default 0.95, but the lower end of its
  interval (0.948) is not, and the default gate tests the lower end. At the default it does not
  qualify. A deployment that sets `bound="point"` would qualify it. That is a choice to make
  knowing that the corpus is generated from templates and that the same data guided the
  detector tuning (the capitalised-word and initials rules were tuned looking at per-style
  recall over both splits, so the held-out figures are somewhat optimistic).
- Over-redaction is high for the union, about 40 percent of person-like distractors, because
  places and organisations that look like names are redacted too. That costs answer quality and,
  because redacted text can trip the scanner, can block a run. It does not cost privacy.
- Weak spots: lower-case names (0.67 at best), ACCOUNT_FRAGMENT (no detector, 0.01), ADDRESS
  (0.40). Pattern identifiers (phone, email, IBAN, card, national id, DOB, IP) are 1.00 on this
  corpus, which says the corpus matches the detectors' formats, not that real data would.
- Real documents are messier than this corpus. Treat the numbers as an upper bound on what the
  pipeline does for a firm's own text, and measure on a labelled sample of that text before
  opening the gate.
- Free text stays withheld by default until a deployment qualifies a pipeline.

Reproduce: `python -m ella_vault.freetext_eval --n 800 --ner en_core_web_sm --ner en_core_web_md
--presidio en_core_web_sm --json` (base-install rows need no extra). `--qualify OUT --pipeline NAME`
writes a `Qualification` file.

### Local NER (optional)

    uv sync --extra ner     # or: pip install 'ella-vault[ner]'
    pip install <en_core_web_md-3.8.0 wheel from the spaCy models release page>

spaCy 3.8, Presidio analyzer 2.2, models en_core_web_sm and en_core_web_md 3.8.0, all MIT.
The model metadata says MIT; training data is OntoNotes 5 (Explosion states commercial use is
licensed). `NerRedactor` refuses a model whose metadata licence is not on an allow list, so a
non-commercial model cannot be loaded by mistake. Size on disk: sm 15 MB, md 55 MB; the spaCy
stack is about 450 MB of site-packages. Offline, CPU only. Measured: import and load 2 to 3 s,
resident memory about 160 MB (sm) and 370 MB (md), 6 to 7 ms per document median, about 10 ms
p95. Presidio adds 1 s start-up and gives the same spans as spaCy for PERSON. Tests are marked
`ner` and skip when the extra is not installed.

## What it does not do

A name that is in no list and matches no pattern passes through free text if a deployment opens
the gate on a pipeline that misses it. At the best measured recall about 4 to 5 percent of
uncommon-name words still leave. Instruction text typed by a person (the question) is scrubbed
but not withheld by default. Names the person typed (question, teach text) are registered before anything is replaced and matched in every written form by `KnownMatcher`: case, spacing, accents, hyphens, possessives, first name, last name, initials. The scanner uses the same matcher and fails closed (docs/adr/0121). `python -m ella_vault.typed_eval` measures it. Tool results under keys nobody marked as free text are not gated.
