from __future__ import annotations

from pathlib import Path

import pytest
from ella_domain import MemoryAudit
from ella_vault import CaseShredded, LocalKeyProvider, RehydrationDenied, Vault
from ella_vault.crypto import new_kek_secret, parse_kek
from ella_vault.errors import KeyError_
from ella_vault.testing import ADMIN, INVESTIGATOR, VIEWER
from ella_vault.testing import throwaway_provider as provider

NAME = "Zyxwen Quorthal"
IBAN = "GB82WEST12345698765432"


def test_same_value_same_token_within_a_case(vault: Vault) -> None:
    c = vault.case("c1")
    assert c.token("PERSON", NAME) == c.token("PERSON", NAME)
    assert c.token("PERSON", "  zyxwen   QUORTHAL ") == c.token("PERSON", NAME)  # folded
    assert c.token("PERSON", NAME) != c.token("PERSON", "Other Person")
    assert c.lookup(c.token("ACCT", IBAN)) == IBAN


def test_tokens_look_like_PERSON_417_and_differ_across_cases(vault: Vault) -> None:
    a, b = vault.case("c1"), vault.case("c2")
    kinds = ["PERSON", "ACCT", "ORG", "ADDR", "CONTACT", "DOC"]
    ta = [a.token(k, "same value") for k in kinds]
    tb = [b.token(k, "same value") for k in kinds]
    assert all(t.split("_")[1].isdigit() and len(t.split("_")[1]) >= 3 for t in ta)
    assert ta != tb  # unlinkable: numbering starts at a per-case offset
    assert b.lookup(ta[0]) in (None, "same value") or ta[0] != tb[0]


def test_numbering_is_stable_across_reopen(tmp_path: Path) -> None:
    p = provider()
    v1 = Vault(tmp_path / "v.sqlite", p, durable=False)
    t1 = v1.case("c").token("PERSON", NAME)
    t2 = v1.case("c").token("PERSON", "Second Person")
    v2 = Vault(tmp_path / "v.sqlite", p, durable=False)
    c = v2.case("c")
    assert c.token("PERSON", NAME) == t1 and c.token("PERSON", "Second Person") == t2
    assert c.lookup(t1) == NAME


def test_the_file_holds_no_plaintext_and_no_plaintext_keys(tmp_path: Path) -> None:
    kid, key = parse_kek(_s(new_kek_secret("k1")))
    v = Vault(tmp_path / "v.sqlite", LocalKeyProvider.from_keys({kid: key}, kid), durable=False)
    c = v.case("c")
    c.token("PERSON", NAME)
    c.token("ACCT", IBAN)
    blob = (tmp_path / "v.sqlite").read_bytes()
    for needle in (NAME.encode(), IBAN.encode(), key, key.hex().encode()):
        assert needle not in blob
    assert oct((tmp_path / "v.sqlite").stat().st_mode & 0o777) == "0o600"


def _s(v: str):  # type: ignore[no-untyped-def]
    from ella_connector_sdk.secretrefs import Secret

    return Secret(v)


def test_a_row_cannot_be_moved_between_cases(vault: Vault) -> None:
    a = vault.case("a")
    tok = a.token("PERSON", NAME)
    vault.case("b")
    vault._db.execute("DROP TRIGGER tokens_no_update")
    vault._db.execute("UPDATE tokens SET case_id='b' WHERE case_id='a'")
    vault.evict()
    with pytest.raises(KeyError_):
        vault.case("b")  # unwrapping b's data key then decrypting a's row fails authentication
    assert tok


def test_rehydration_needs_a_role_and_a_purpose_and_is_audited(
    vault: Vault, audit: MemoryAudit
) -> None:
    c = vault.case("c")
    tok = c.token("PERSON", NAME)
    text = f"{tok} sent money"
    with pytest.raises(RehydrationDenied):
        vault.rehydrate("c", text, VIEWER, "curiosity")
    with pytest.raises(RehydrationDenied):
        vault.rehydrate("c", text, INVESTIGATOR, "  ")
    assert vault.rehydrate("c", text, INVESTIGATOR, "case review") == f"{NAME} sent money"
    kinds = audit.kinds()
    assert kinds.count("vault.rehydrate_denied") == 2 and "vault.rehydrate" in kinds
    assert NAME not in str(audit.events)


def test_the_case_vault_has_no_unauthorised_rehydrate(vault: Vault) -> None:
    assert not hasattr(vault.case("c"), "rehydrate")


def test_shred_destroys_the_case(vault: Vault, audit: MemoryAudit) -> None:
    c = vault.case("c")
    tok = c.token("PERSON", NAME)
    with pytest.raises(RehydrationDenied):
        vault.shred_case("c", INVESTIGATOR, "x")
    vault.shred_case("c", ADMIN, "erasure request")
    with pytest.raises(CaseShredded):
        vault.case("c")
    with pytest.raises(CaseShredded):
        vault.rehydrate("c", tok, INVESTIGATOR, "x")
    assert vault.raw_ciphertexts("c") == [] and "vault.case_shredded" in audit.kinds()


def test_kek_rotation_rewraps_keys_and_data_stays_readable(tmp_path: Path) -> None:
    from ella_vault.crypto import LocalKeyProvider

    k1, key1 = parse_kek(_s(new_kek_secret("old")))
    k2, key2 = parse_kek(_s(new_kek_secret("new")))
    v = Vault(tmp_path / "v.sqlite", LocalKeyProvider.from_keys({k1: key1}, k1), durable=False)
    tok = v.case("c").token("PERSON", NAME)
    assert v.kek_ids_in_use() == {"old": 1}
    both = LocalKeyProvider.from_keys({k1: key1, k2: key2}, k2)
    v2 = Vault(tmp_path / "v.sqlite", both, durable=False)
    assert v2.rotate_kek() == {"old": 1} and v2.kek_ids_in_use() == {"new": 1}
    only_new = LocalKeyProvider.from_keys({k2: key2}, k2)
    v3 = Vault(tmp_path / "v.sqlite", only_new, durable=False)
    assert v3.case("c").lookup(tok) == NAME
    with pytest.raises(KeyError_):  # the old key alone no longer opens anything
        Vault(
            tmp_path / "v.sqlite", LocalKeyProvider.from_keys({k1: key1}, k1), durable=False
        ).case("c")


def test_cache_expires_and_reloads(tmp_path: Path) -> None:
    now = [0.0]
    v = Vault(
        tmp_path / "v.sqlite", provider(), cache_ttl_s=10, clock=lambda: now[0], durable=False
    )
    c = v.case("c")
    tok = c.token("PERSON", NAME)
    now[0] = 11.0
    assert c.lookup(tok) == NAME and v._states["c"].loaded_at == 11.0


def test_secret_key_comes_from_a_secret_reference(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ELLA_TEST_KEK", new_kek_secret("env1"))
    p = LocalKeyProvider.from_refs("env://ELLA_TEST_KEK")
    assert p.current_id == "env1"
    monkeypatch.delenv("ELLA_TEST_KEK")
    with pytest.raises(Exception, match="ELLA_TEST_KEK") as e:
        LocalKeyProvider.from_refs("env://ELLA_TEST_KEK")
    assert "env1" not in str(e.value)


def test_audit_events_never_carry_values(vault: Vault, audit: MemoryAudit) -> None:
    c = vault.case("c")
    c.token("PERSON", NAME)
    vault.rehydrate("c", "x", INVESTIGATOR, "review")
    assert NAME not in repr(audit.events)
