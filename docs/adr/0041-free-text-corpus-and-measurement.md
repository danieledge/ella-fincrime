# 0041. Free-text corpus and how recall is measured

Status: accepted, 2026-12-06

## Decision

The corpus (`ella_vault.corpus2`, version `corpus2/1`) is generated from a seed. It has seven
sources (payment reference, case note, email, adverse media, narrative, KYC form, chat), name
pools (curated, invented, common, non-Latin script) and eleven name styles: full, surname only,
first only, initials, upper case, lower case, swapped order, misspelt, nickname, transliterated,
other script. Identifier kinds are phone, email, IBAN, card, national id, date of birth,
postcode, IP, address and account fragment. Distractors are organisations with person-like
names, ordinary words that are also names, places, codes, amounts and dates.

Every name element (given name or surname) is assigned to the dev or held-out split by a hash of
the element, so the splits share no names. Detectors were tuned on dev; the release gate reads
held-out only. Transliteration pairs are split the same way, which leaves few held-out pairs
(7 spans), so that style's figures carry little weight.

Metrics, per redactor and for the union:

- Recall per kind, "covered": every letter of the labelled span lies inside a detection.
  "Touched" (any overlap) is also reported; the gate uses covered.
- Precision: detected spans that touch labelled PII.
- Over-redaction: distractor spans touched, and the share of ordinary words redacted.
- Residual leak: through the whole path (known-value lookup, then pipeline), the share of
  words of three or more letters from names the vault did not know that survive. Split by pool.
- 95 percent Wilson intervals on every rate, plus a document bootstrap for name recall.
- Latency per document.

Numbers are in packages/ella-vault/README.md. In short: today's detectors cover 14.8 percent
of held-out names (interval 13.1 to 16.7) and leave 83 percent of uncommon-name words, which
agrees with 0034. The best union reaches 95.9 percent (94.8 to 96.8) with ORG labels included,
94.3 percent without, at 40 percent over-redaction.

## Limits

The corpus is templated, so every pipeline does better on it than on real text. The
capitalised-word and initials rules were tuned after seeing per-style recall over both splits, so
held-out is somewhat optimistic. Pattern identifiers score 1.00 because the corpus writes them in
the formats the detectors know. Lower-case names, account fragments and addresses are weak and
stay weak. A deployment qualifying a pipeline should label its own sample and pass it to
`qualify(pipeline, docs=...)`.

## Gate default

The release gate defaults to NAME recall 0.95 at the lower end of the interval with at least 300
labelled spans. No pipeline measured here meets that (the best lower end is 0.948), so nothing
qualifies out of the box and free text stays withheld. Tests in
packages/ella-vault/tests/test_release_gate.py pin this.
