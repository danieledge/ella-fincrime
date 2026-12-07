from __future__ import annotations

from ella_explore.masking import classify_column, shape, suppress_small_groups


def kind(name: str, typ: str, values: list[object]) -> str:
    return classify_column(name, typ, values)[0].kind


def test_obfuscated_name_is_masked_because_of_its_values() -> None:
    names = [
        f"{a} {b}"
        for a in ("Alma", "Bruno", "Cleo", "Dara")
        for b in ("Ashdown", "Brannigan", "Corrigan")
    ]
    cls, prof = classify_column("f07", "TEXT", names)
    assert cls.kind == "token"
    assert "value_shapes" not in prof  # the letter pattern of a name is not shown


def test_email_and_phone_columns_are_tokens_whatever_they_are_called() -> None:
    assert kind("c1", "TEXT", [f"user{i}@example.invalid" for i in range(20)]) == "token"
    assert kind("c2", "TEXT", [f"+44 7700 900{i:03d}" for i in range(20)]) == "token"


def test_name_hint_raises_the_class() -> None:
    assert kind("holder_name", "TEXT", ["a", "b", "a", "b", "a", "b", "a", "b"]) == "token"
    assert kind("password_hash", "TEXT", ["x"] * 5) == "drop"


def test_small_vocabulary_is_a_category_and_lists_values() -> None:
    cls, prof = classify_column(
        "f03", "TEXT", ["XA", "XB", "GB", "GB", "GB", "XA", "GB", "GB", "XB", "GB"]
    )
    assert cls.kind == "category"
    assert prof["values"]["GB"] == 6


def test_repeated_identifier_is_not_a_category() -> None:
    ids = [f"ACC-{i % 7:04d}" for i in range(100)]
    cls, prof = classify_column("fromacct", "TEXT", ids)
    assert cls.kind == "token"
    assert prof["value_shapes"][0]["shape"] == "AAA-9999"


def test_amounts_and_dates_are_kept() -> None:
    assert kind("f04", "REAL", [10.5, 20.25, 3.0, 99.9]) == "number"
    assert kind("f09", "INTEGER", [1234567, 22, 4096, 880]) == "number"  # varying width: a measure
    assert kind("d", "TEXT", ["2026-01-02", "2026-02-03T10:00:00", "2026-03-04"]) == "date"


def test_fixed_width_unique_integer_is_an_identifier() -> None:
    assert kind("f01", "INTEGER", list(range(10_000_001, 10_000_041))) == "token"


def test_long_text_is_free_text() -> None:
    txt = [
        "The customer rang to ask about a payment made last week and wants it reviewed " + str(i)
        for i in range(20)
    ]
    assert kind("m2", "TEXT", txt) == "text"


def test_unclassifiable_defaults_to_token() -> None:
    assert kind("zz", "TEXT", [f"q{i}x" for i in range(40)]) == "token"


def test_shape() -> None:
    assert shape("CUST-0042") == "AAAA-9999"
    assert shape("aaaaaaaaaaaa") == "aaaa+"


def test_suppression_drops_small_groups_only() -> None:
    rows = [{"k": "a", "n": 12}, {"k": "b", "n": 2}, {"k": "c", "n": 5}, {"k": "d", "n": 1}]
    kept, dropped, held = suppress_small_groups(rows, "n", 5)
    assert [r["k"] for r in kept] == ["a", "c"]
    assert (dropped, held) == (2, 3)
    assert suppress_small_groups(rows, None, 5)[0] == rows
