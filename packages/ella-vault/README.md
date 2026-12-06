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

## What it does not do

A name that is not in the case data and matches no pattern passes through free text. See the
numbers in ADR 0034. Withholding whole documents is the control for that, not detection.
