"""The vault scan on short values, both ways: no hit inside ordinary words and numbers, and a
hit wherever the value itself is written."""

from __future__ import annotations

from pathlib import Path

import pytest
from ella_tools.query import PersistentTokenVault, TokenLeak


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
        "a total of 104.50 and 7.104 on average",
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
