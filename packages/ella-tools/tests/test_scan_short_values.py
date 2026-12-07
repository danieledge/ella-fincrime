"""The vault scan on short values, both ways: no hit inside ordinary words and numbers, and a
hit wherever the value itself is written."""

from __future__ import annotations

from pathlib import Path

import pytest
from ella_tools.query import PersistentTokenVault, TokenLeak
from ella_vault.known import KnownMatcher


@pytest.fixture
def vault(tmp_path: Path) -> PersistentTokenVault:
    v = PersistentTokenVault(tmp_path / "t.sqlite")
    v.register("VAL", ["0", "42", "104", "XA", "Ada", "KY9", "AB12CD34"])
    v.register("NAME", ["Tamsin Norrow"])
    return v


@pytest.mark.parametrize(
    "text",
    [
        "30 customers and 21045 payments",
        "on 2104 there were 5104 items",
        "Adams and Canada",
        "KY90 is another code, so is SKY9",
        "TAXATION of EXAMPLES",
        "value['t'])\\nn = 1",  # initials on either side of brackets and a line break
    ],
)
def test_short_values_inside_other_words_and_numbers_are_not_flagged(
    vault: PersistentTokenVault, text: str
) -> None:
    vault.assert_clean(text)
    assert vault.scrub(text) == text


@pytest.mark.parametrize(
    "text",
    [
        "reference 104 was used",
        "reference 104.",
        "ID-104",
        "ids 104,105",
        "(Ada) paid",
        "code='KY9'",
        "a long value is found inside others: zzAB12CD34zz",
        "Tamsin Norrow",
        "signed T. N. today",
        "t n",
    ],
)
def test_a_registered_value_written_out_is_still_blocked(
    vault: PersistentTokenVault, text: str
) -> None:
    with pytest.raises(TokenLeak):
        vault.assert_clean(text)
    vault.assert_clean(vault.scrub(text))  # and the scrub removes what the scan finds


def test_scrub_leaves_counts_alone_and_replaces_a_standalone_two_letter_code(
    vault: PersistentTokenVault,
) -> None:
    assert vault.scrub("0 rows, 42 accounts, 30 customers") == "0 rows, 42 accounts, 30 customers"
    assert "XA" not in vault.scrub("country XA")


# Three ways an earlier version of the relaxation let a value through.


@pytest.mark.parametrize(
    "text", ["x771204x", "ref771204", "7712045", "771204.5", "0.771204", "AC-9911Zq", "qq9911qq"]
)
def test_identifier_like_values_are_matched_as_substrings(tmp_path: Path, text: str) -> None:
    v = PersistentTokenVault(tmp_path / "t.sqlite")
    v.register("ID", ["771204", "9911"])
    with pytest.raises(TokenLeak):
        v.assert_clean(text)
    v.assert_clean(v.scrub(text))


@pytest.mark.parametrize("text", ["104.5", "7.104", "score 104.50", "0.104"])
def test_a_decimal_next_to_a_numeric_id_does_not_exempt_it(
    vault: PersistentTokenVault, text: str
) -> None:
    with pytest.raises(TokenLeak):
        vault.assert_clean(text)
    vault.assert_clean(vault.scrub(text))


@pytest.mark.parametrize("text", ["104.5", "7.104", "score 104.50"])
def test_the_known_value_matcher_has_no_decimal_exemption(text: str) -> None:
    m = KnownMatcher()
    m.add("ID", "104", "ID_1")
    assert [x.token for x in m.find(text)] == ["ID_1"]


@pytest.mark.parametrize(
    "text",
    ["T/N", "T, N", "T & N", "T\nN", "t.\nn", "T (N)", "'T' N", "(T) N", "t_n", "T; N", "T | N"],
)
def test_initials_with_other_separators_are_still_blocked(
    vault: PersistentTokenVault, text: str
) -> None:
    with pytest.raises(TokenLeak):
        vault.assert_clean(text)
