"""The labelled corpus the release gate is measured on."""

from __future__ import annotations

from collections import Counter

from ella_vault.corpus2 import LDoc, build_corpus, build_split_check
from ella_vault.freetext_eval import corpus_sha256


def test_corpus_is_deterministic_and_seed_dependent() -> None:
    a, b, c = build_corpus(5, 60), build_corpus(5, 60), build_corpus(6, 60)
    assert [d.text for d in a] == [d.text for d in b]
    assert [d.text for d in a] != [d.text for d in c]
    assert corpus_sha256(a) == corpus_sha256(b) != corpus_sha256(c)


def test_every_span_points_at_its_value() -> None:
    for split in ("dev", "heldout"):
        for d in build_corpus(3, 200, split):  # type: ignore[arg-type]
            for s in d.spans:
                assert d.text[s.start : s.end] == s.value


def test_dev_and_heldout_share_no_name_element() -> None:
    assert build_split_check() == {"disjoint": True}
    assert corpus_sha256(build_corpus(1, 50, "dev")) != corpus_sha256(
        build_corpus(1, 50, "heldout")
    )


def test_the_corpus_covers_the_requested_difficulty() -> None:
    docs = build_corpus(7, 800, "heldout")
    kinds = Counter(s.kind for d in docs for s in d.spans)
    for k in ("NAME", "ADDRESS", "PHONE", "EMAIL", "IBAN", "CARD", "NATIONAL_ID", "DOB",
              "POSTCODE", "IP", "ACCOUNT_FRAGMENT", "DISTRACTOR"):  # fmt: skip
        assert kinds[k] > 0, k
    styles = Counter(s.style for d in docs for s in d.spans if s.kind == "NAME")
    for st in ("full", "surname", "first", "initials", "upper", "lower", "swapped", "misspelt",
               "nickname", "translit", "script"):  # fmt: skip
        assert styles[st] > 0, st
    pools = Counter(s.pool for d in docs for s in d.spans if s.kind == "NAME")
    assert set(pools) == {"curated", "invented", "common", "script"}
    subtypes = Counter(s.style for d in docs for s in d.spans if s.kind == "DISTRACTOR")
    for st in ("org_person_like", "name_word", "place", "code", "amount", "date"):
        assert subtypes[st] > 0, st
    assert {d.source for d in docs} == {
        "payment_reference", "case_note", "email", "adverse_media", "narrative", "kyc_form", "chat"
    }  # fmt: skip


def test_non_latin_names_are_in_other_scripts() -> None:
    docs: list[LDoc] = build_corpus(7, 800, "heldout")
    scripted = [s.value for d in docs for s in d.spans if s.style == "script"]
    assert scripted and all(any(ord(ch) > 0x370 for ch in v) for v in scripted)
