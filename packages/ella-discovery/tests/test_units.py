"""Units: names, profiles, classes, codes, keys, calibration, mapping documents, coverage."""

from __future__ import annotations

import re
from collections import Counter

from ella_discovery import calibration
from ella_discovery.canonical import BY_ID, currency_exponent, is_critical
from ella_discovery.classify import classify_column
from ella_discovery.codes import enum_match
from ella_discovery.coverage import MappingView, evaluate
from ella_discovery.keys import sketch_containment
from ella_discovery.mapping import (
    FieldMap,
    MappingDoc,
    ObjectMap,
    diff_mappings,
    from_yaml,
    next_version,
    semantic_from_mapping,
    to_yaml,
)
from ella_discovery.model import Transform
from ella_discovery.profile import iban_ok, luhn_ok, profile_column, value_hash
from ella_discovery.text import mask, name_similarity, tokens


def test_names_expand_abbreviations_and_conventions() -> None:
    assert tokens("txnAmtMinor") == ["transaction", "amount", "minor"]
    assert tokens("TXN_AMT_MINOR") == ["transaction", "amount", "minor"]
    amount = BY_ID["transactions.amount"].synonyms
    assert name_similarity("txn_amt_minor", amount) >= 0.7
    assert name_similarity("risk_cd", BY_ID["customers.risk_rating"].synonyms) >= 0.7
    assert name_similarity("flg_x1", amount) < 0.3


def test_masks_never_contain_the_value() -> None:
    assert mask("CUST-0001") == "A{4}-9{4}"
    assert not any(w in mask("Cleo Orsini") for w in ("Cleo", "Orsini", "leo"))
    assert mask("Cleo Orsini") == "Aaaa Aa{5}" and re.fullmatch(
        r"[Aa9 {}\-0-9]+", mask("Cleo Orsini")
    )


def test_profile_finds_epoch_minor_units_and_dates() -> None:
    rows = [
        {
            "ts": 1_780_000_000 + i * 86_400,
            "d": f"2026-05-{i % 28 + 1:02d}",
            "n": i * 100,
            "u": f"X{i}",
        }
        for i in range(40)
    ]
    ts, _ = profile_column("ts", "INTEGER", rows)
    assert "epoch_s_like" in ts.flags
    d, _ = profile_column("d", "TEXT", rows)
    assert d.inferred == "date" and d.date_parse_rate == 1.0
    n, _ = profile_column("n", "INTEGER", rows)
    assert n.integer_only and n.inferred == "int"
    u, _ = profile_column("u", "TEXT", rows)
    assert u.uniqueness == 1.0 and u.masks[0][0].startswith("A")


def test_checksums_and_salted_hash() -> None:
    assert iban_ok("GB82WEST12345698765432") and not iban_ok("GB82WEST12345698765433")
    assert luhn_ok("4111111111111111") and not luhn_ok("4111111111111112")
    assert value_hash("a", b"s1") == value_hash("a", b"s1") != value_hash("a", b"s2")


def test_field_classes_use_the_detectors_and_default_to_sensitive() -> None:
    rows = [
        {
            "mail": f"user{i}@example.test",
            "iban": "GB82WEST12345698765432",
            "q": f"zz{i}k",
            "cat": ["a", "b"][i % 2],
        }
        for i in range(30)
    ]
    for name, want in (("mail", "contact"), ("iban", "identifier")):
        p, d = profile_column(name, "TEXT", rows)
        assert classify_column(name, p, d).data_class == want
    p, d = profile_column("q", "TEXT", rows)
    f = classify_column("q", p, d)
    assert f.data_class in {"unknown", "identifier"}
    p, d = profile_column("cat", "TEXT", rows)
    assert classify_column("cat", p, d).data_class == "category"


def test_enum_match_reports_unknown_codes() -> None:
    attr = BY_ID["transactions.direction"]
    mapping, unmapped, share = enum_match(attr, Counter({"DR": 60, "CR": 38, "ZZ": 2}))
    assert (
        mapping == {"DR": "debit", "CR": "credit"}
        and unmapped == ["ZZ"]
        and abs(share - 0.98) < 1e-9
    )


def test_sketch_containment_and_calibration() -> None:
    a = sorted(value_hash(i, b"s") for i in range(50))
    b = sorted(value_hash(i, b"s") for i in range(25, 75))
    assert abs(sketch_containment(a, b) - 0.5) < 1e-9
    knots = calibration.fit_knots([(x / 100, x > 50) for x in range(100)])
    ys = [y for _, y in knots]
    assert ys == sorted(ys) and calibration.calibrate(0.9, tuple(knots)) > calibration.calibrate(
        0.2, tuple(knots)
    )
    assert 0 <= calibration.calibrate(0.5) <= 1


def test_critical_set_includes_personal_and_risk_fields() -> None:
    assert is_critical(BY_ID["transactions.amount"]) and is_critical(BY_ID["customers.risk_rating"])
    assert not is_critical(BY_ID["customers.segment_code"])
    assert (
        currency_exponent("JPY") == 0
        and currency_exponent("KWD") == 3
        and currency_exponent("GBP") == 2
    )


def _doc(**kw: object) -> MappingDoc:
    return MappingDoc(
        connector="src",
        objects=[
            ObjectMap(
                object="cust",
                entity="customers",
                key="cid",
                fields=[
                    FieldMap(target="customer_id", source="cid", status="accepted", critical=True),
                    FieldMap(target="country", source="ctry", status="accepted"),
                    FieldMap(target="status", source="st", status="pending"),
                ],
            )
        ],
        **kw,
    )  # type: ignore[arg-type]


def test_yaml_round_trip_and_hash() -> None:
    d = _doc()
    text = to_yaml(d, {"approved_by": "carol"})
    assert "apiVersion: ella/v1" in text and "approval:" in text
    back = from_yaml(text)
    assert back.content_hash == d.content_hash and back.objects[0].fields[2].status == "pending"
    assert "\u2014" not in text


def test_diff_classes_and_versions() -> None:
    a = _doc()
    assert diff_mappings(None, a).change_class == "initial"
    assert diff_mappings(a, a).change_class == "none"
    b = a.model_copy(deep=True)
    b.objects[0].fields.append(FieldMap(target="occupation", source="occ", status="accepted"))
    assert diff_mappings(a, b).change_class == "minor"
    c = a.model_copy(deep=True)
    c.objects[0].fields[0].source = "cid2"  # the key moved: critical
    d = diff_mappings(a, c)
    assert d.change_class == "major" and d.changes[0].critical
    assert (
        next_version("1.2.3", "major") == "2.0.0"
        and next_version("1.2.3", "minor") == "1.3.0"
        and next_version(None, "initial") == "1.0.0"
    )


def test_semantic_model_has_only_mapped_fields() -> None:
    sem = semantic_from_mapping(_doc())
    assert set(sem.datasets) == {"customers"} and set(sem.datasets["customers"].columns) == {
        "customer_id",
        "country",
    }


def test_coverage_tells_absent_from_not_visible() -> None:
    state = {
        k: "mapped"
        for k in (
            "transactions.account_id",
            "transactions.ts",
            "transactions.amount",
            "transactions.direction",
        )
    }
    rep = evaluate(MappingView(state=state))
    by = {i.id: i for i in rep.items}
    assert by["TYP-RAPID"].status == "supported"
    assert by["TYP-STRUCT"].status == "not_supported" and any(
        "absent" in r for r in by["TYP-STRUCT"].reasons
    )
    hidden = evaluate(MappingView(state=state, not_visible={"transactions"}))
    assert any("not visible" in r for i in hidden.items if i.id == "TYP-STRUCT" for r in i.reasons)
    weak = evaluate(MappingView(state={**state, "transactions.channel": "review"}))
    assert {i.id: i for i in weak.items}["TYP-STRUCT"].status == "degraded"
    assert {i.id: i for i in rep.items}["TYP-SANCTIONS"].status == "not_supported"


def test_transform_model_is_a_closed_set() -> None:
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Transform(kind="python")  # type: ignore[arg-type]


def test_catalogue_stays_inside_the_planners_semantic_model() -> None:
    from ella_discovery.canonical import CATALOGUE, PLANNER_ENTITIES
    from ella_tools.query import synthetic_model

    sem = synthetic_model()
    for a in CATALOGUE:
        if a.entity in PLANNER_ENTITIES:
            assert a.name in (sem.fields(a.entity) or set()), a.id
