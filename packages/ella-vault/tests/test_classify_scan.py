from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

import pytest
from ella_domain import MemoryAudit
from ella_vault import (
    Action,
    AmountBands,
    DataClass,
    FieldClassifier,
    FieldPolicy,
    LeakBlocked,
    OutboundScanner,
    RowTransformer,
    Vault,
    detect,
)

NAME = "Zyxwen Quorthal"
IBAN = "GB82WEST12345698765432"


@dataclass(frozen=True)
class Col:
    role: str
    surrogate: str = ""
    data_class: str = ""


@dataclass(frozen=True)
class DS:
    columns: dict[str, Col]


@dataclass(frozen=True)
class Sem:
    datasets: dict[str, DS]


SEM = Sem(
    {
        "customers": DS(
            {
                "customer_id": Col("id", "PERSON"),
                "name": Col("name", "NAME"),
                "date_of_birth": Col("dimension"),
                "email": Col("dimension"),
                "home_address": Col("text"),
                "country": Col("dimension"),
                "balance": Col("measure"),
                "joined": Col("time"),
                "occupation": Col("dimension", data_class="quasi"),
                "mystery": Col("weird"),
                "notes": Col("dimension"),
            }
        )
    }
)
ROW = {
    "customer_id": "CUST-0001", "name": NAME, "date_of_birth": "1984-03-12",
    "email": "z@example.org", "home_address": "3 Alder Road", "country": "GB",
    "balance": 12345.6, "joined": "2026-02-01", "occupation": "baker", "mystery": "x",
    "notes": "met Zyxwen Quorthal",
}  # fmt: skip


def test_classification_comes_from_the_semantic_layer_and_hints_only_raise() -> None:
    cl = FieldClassifier.from_semantic(SEM)
    got = {f: cl.classify("customers", f).cls for f in ROW}
    assert got["customer_id"] is DataClass.IDENTIFIER and got["name"] is DataClass.NAME
    assert got["date_of_birth"] is DataClass.DATE_OF_BIRTH  # a dimension, raised by its name
    assert got["email"] is DataClass.CONTACT and got["home_address"] is DataClass.ADDRESS
    assert got["country"] is DataClass.CATEGORY and got["balance"] is DataClass.AMOUNT
    assert got["occupation"] is DataClass.QUASI and got["mystery"] is DataClass.UNKNOWN
    assert got["notes"] is DataClass.FREE_TEXT  # a dimension, raised by its name
    assert cl.classify("customers", "not_declared").cls is DataClass.UNKNOWN  # default deny


def _tr(vault: Vault, policy: FieldPolicy | None = None) -> RowTransformer:
    return RowTransformer(
        vault.case("c"), FieldClassifier.from_semantic(SEM), policy, as_of=date(2026, 12, 6)
    )


def test_t1_tokenises_identifiers_bands_nothing_and_withholds_quasi(vault: Vault) -> None:
    (row,), rep = _tr(vault).apply("customers", [ROW], "T1")
    assert row["customer_id"].startswith("PERSON_") and row["name"].startswith("NAME_")
    assert row["email"].startswith("CONTACT_") and row["home_address"].startswith("ADDR_")
    assert row["date_of_birth"] == "40-44" and row["balance"] == 12345.6
    assert row["joined"] == "2026-02-01" and row["country"] == "GB"
    assert "occupation" not in row and "occupation" in rep.withheld
    assert NAME not in str(row) and "CUST-0001" not in str(row)
    assert NAME not in row["notes"]  # free text goes through the scrubber


def test_t2_bands_amounts_and_shifts_dates_and_withholds_free_text(vault: Vault) -> None:
    (row,), _ = _tr(vault).apply("customers", [ROW], "T2")
    assert row["balance"] == "10000-25000" and "notes" not in row and "mystery" not in row
    assert row["joined"] != "2026-02-01"
    (row2,), _ = _tr(vault).apply("customers", [{**ROW, "joined": "2026-02-11"}], "T2")
    from datetime import date as d

    assert (d.fromisoformat(row2["joined"]) - d.fromisoformat(row["joined"])).days == 10


def test_t0_keeps_values_and_per_class_options_are_configurable(vault: Vault) -> None:
    (row,), _ = _tr(vault).apply("customers", [ROW], "T0")
    assert row["name"] == NAME
    p = FieldPolicy().with_overrides(
        {("T1", DataClass.AMOUNT): Action.BAND}, amount_bands=AmountBands((0, 1000, 20000))
    )
    (r1,), _ = _tr(vault, p).apply("customers", [ROW], "T1")
    assert r1["balance"] == "1000-20000"
    with pytest.raises(ValueError):
        FieldPolicy().with_overrides({("T1", DataClass.NAME): Action.KEEP})
    with pytest.raises(ValueError):
        FieldPolicy().with_overrides({("T0", DataClass.SECRET): Action.KEEP})


def test_secrets_are_dropped_at_every_tier(vault: Vault) -> None:
    sem = Sem({"u": DS({"api_key": Col("text")})})
    tr = RowTransformer(vault.case("c"), FieldClassifier.from_semantic(sem))
    for tier in ("T0", "T1", "T2"):
        (row,), rep = tr.apply("u", [{"api_key": "sk-abc"}], tier)  # type: ignore[arg-type]
        assert row == {} and rep.dropped == ["api_key"]


# ---- scanner -------------------------------------------------------------------------------
def _case(vault: Vault) -> Any:
    c = vault.case("c")
    c.token("PERSON", NAME)
    c.token("ACCT", IBAN)
    return c


@pytest.mark.parametrize(
    "text",
    [
        f"customer {NAME} asked",
        "customer ZYXWEN QUORTHAL asked",
        "customer Quorthal, Zyxwen asked",
        "customer Z. Quorthal asked",
        "customer Zyx​wen Quor​thal asked",
        "customer Zyxwén Quörthal asked",
        "customer \u0455yxwen Quorthal asked",  # Cyrillic s
        "pay GB82 WEST 1234 5698 7654 32 now",
        "pay gb82-west-1234-5698-7654-32 now",
        "Quorthal called",  # surname alone: PERSON parts
    ],
)
def test_scanner_blocks_known_value_variants(vault: Vault, text: str) -> None:
    c = _case(vault)
    with pytest.raises(LeakBlocked):
        c.assert_clean(text)


def test_scanner_blocks_pattern_hits_without_knowing_them(vault: Vault) -> None:
    c = vault.case("empty")
    for text in (
        "mail a.person@example.org",
        "iban GB82 WEST 1234 5698 7654 32",
        "card 4111 1111 1111 1111",
        "call +44 20 7946 0958",
        "NI AB123456C",
        "ip 203.0.113.7 login",
        "Mr Hollis phoned",
    ):
        with pytest.raises(LeakBlocked):
            c.assert_clean(text)


def test_scanner_passes_tokens_handles_and_ordinary_text(vault: Vault) -> None:
    c = _case(vault)
    ok = (
        "PERSON_417 sent 47,000.50 to ACCT_012 on 2026-06-15; handle h_0123456789ab, "
        "evidence EV-abc123, high-risk countries, structuring over 14 days"
    )
    c.assert_clean(ok)


def test_leak_event_has_kinds_and_places_but_never_the_value(
    vault: Vault, audit: MemoryAudit
) -> None:
    c = _case(vault)
    sc = OutboundScanner(c, context={"task": "t"})
    with pytest.raises(LeakBlocked) as e:
        sc.check([("messages[0]", "hello"), ("messages[1]", f"{NAME} at a.b@example.org")])
    ev = [p for k, p in audit.events if k == "leak.blocked"]
    assert len(ev) == 1 and {f["where"] for f in ev[0]["findings"]} == {"messages[1]"}
    assert NAME not in repr(audit.events) and "a.b@example.org" not in repr(audit.events)
    assert NAME not in str(e.value)


def test_synthetic_raw_id_shape_is_blocked_even_if_unregistered(vault: Vault) -> None:
    with pytest.raises(LeakBlocked):
        vault.case("c").assert_clean("account ACC-0042")


def test_detector_checksums_cut_false_positives() -> None:
    kinds = {d.kind for d in detect("order 1234 5678 9012 3456 shipped; ref 12345678901")}
    assert "CARD" not in kinds
    assert {d.kind for d in detect("GB00 WEST 1234 5698 7654 32")} <= {"IBAN"}  # shape only, 0.7


@pytest.mark.parametrize(
    "text",
    [
        "distinct 1524 rows",
        "LISTING 152400",
        "a routine 9000 payment",
        "listing 152400 entries",
        "starting 20260101 onwards",
        "Destination 4452100 and counting 8812345",
        "tinned 1234567 goods",
        "martin 99887766",
    ],
)
def test_tin_inside_a_word_is_not_a_tax_number(text: str) -> None:
    assert "NATIONAL_ID" not in {d.kind for d in detect(text)}


@pytest.mark.parametrize(
    "text",
    [
        "TIN 912345678",
        "tin: 12-3456789",
        "Tin#98765432",
        "TIN123456789",
        "tin no. 123456789",
        "TINNo 123456789",
        "tin number 55512345",
        "(TIN) tax_tin 912345678",
        "holder's TIN is on file, tin:AB1234567",
        "TINs 912345678",
        "customerTIN 912345678",
        "SSN 078-05-1120",
        "NINO AB 12 34 56 C",
        "tax id 912345678",
        "passport number 533401372",
    ],
)
def test_real_identity_numbers_are_still_found_and_blocked(text: str) -> None:
    assert "NATIONAL_ID" in {d.kind for d in detect(text)}
    with pytest.raises(LeakBlocked):
        OutboundScanner(None).check([("outbound", text)])


# ---- free text ------------------------------------------------------------------------------
def test_free_text_is_tokenised_and_the_new_tokens_can_be_rehydrated(vault: Vault) -> None:
    from ella_vault.testing import INVESTIGATOR

    c = _case(vault)
    out = c.scrub({"note": f"{NAME} wrote from boss@example.org about 12 Station Road"})["note"]
    assert NAME not in out and "boss@example.org" not in out and "Station Road" not in out
    back = vault.rehydrate("c", out, INVESTIGATOR, "review")
    assert "boss@example.org" in back and NAME in back
    c.assert_clean(out)


def test_risky_free_text_is_withheld_whole(vault: Vault) -> None:
    c = vault.case("c")
    text = "Sources say Brindle Marchetti and Ottoline Prewett met Hadrian Voss near Calder Quay last Spring"
    out = c.scrub_free_text(text)
    assert out.startswith("TEXT_") and "Marchetti" not in out
