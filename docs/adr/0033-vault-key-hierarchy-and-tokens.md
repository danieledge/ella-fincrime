# 0033. ella-vault: per-case tokens, envelope encryption, rotation

Status: accepted, 2026-12-06

## Decision

- Tokens look like `PERSON_417`. They are stable inside a case and differ across cases: the
  starting number per kind comes from an HMAC of the case lookup key, so the same person is
  `PERSON_417` in one case and `PERSON_052` in another. Bare tokens were kept over a bracketed
  form because the graphs, the prompts and the user's typed follow-ups already use them.
- Key hierarchy: a key-encryption key (KEK) from a secret reference (`id:base64(32 bytes)`) wraps
  a per-case data key (AES-256-GCM) and a per-case lookup key (HMAC-SHA256). Stored values are
  encrypted under the data key with the case id and token as associated data. Lookup of a known
  value is by HMAC, so the table holds no plaintext index.
- Rehydration is a method on the `Vault`, not on the case handle that graphs receive. It checks
  roles, requires a purpose, and audits actor, case, purpose and the count of tokens resolved.
  The API boundary is the only caller.
- Rotation: `Vault.rotate_kek(new_provider)` rewraps every case key under the new KEK in one
  transaction; stored values are untouched. Runbook in packages/ella-vault/README.md.
- Crypto-shredding: `shred_case` deletes the wrapped keys. Tokens in old records then cannot be
  resolved. Any later use of the case raises `CaseShredded`.
- Detection: field classes come from the semantic layer plus name hints that can only raise a
  class. Free text goes through known-value matching (folded text with an offset map), checksum
  and pattern detectors (IBAN mod 97, Luhn, national id, phone, postcode, IP, date of birth near a
  trigger word, address) and a name dictionary heuristic. Text that still looks like it holds
  names after redaction is withheld whole.
- Strings under dict keys a person types (`question`, `message`, `note`, `teach_text`) go through
  a stricter pair heuristic: two capitalised words that are not on the allow list are a name.
- The outbound scanner checks every message, tool definition and schema. It blocks on a known
  raw value or a detector hit, fails closed, and logs a `leak.blocked` event with kinds and
  counts, never the value.
- Presidio is not used. It is MIT, but pulls spaCy and a model download, and its recall on bare
  names in short text is not better than the dictionary for our case. Revisit if recall matters
  more than footprint.
- Amount banding and date shifting (per field class, per-case shift) are implemented in
  `generalise.py` and available to T2 payloads. No graph uses them yet.

## Consequences

- A name nobody registered and no pattern matches goes through. Numbers are in ADR 0034.
- The in-process key cache is bounded by a TTL; `Vault.evict` clears it.
