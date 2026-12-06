"""A name the user typed must not reach the model prompt in another form.

Before this change the stand-in vaults the ask path uses matched registered values as exact,
case-sensitive substrings, so "jane smith" passed once "Jane Smith" was registered. The
variants below are what people type: case, spacing, hyphens, accents, possessives, quotes,
partial names, initials. Each is checked in the question, in teach text and in analyst notes,
through the scrub and through the outbound scan, on all three vaults the graphs can be given.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from ella_domain import MemoryAudit
from ella_orchestration.tokens import TokenVault
from ella_tools.query.tokens import PersistentTokenVault
from ella_vault import (
    CapsWordRedactor,
    FreeTextGate,
    LeakBlocked,
    OutboundScanner,
    PatternRedactor,
    RedactionPipeline,
    ReleaseGate,
    ScriptRedactor,
    Vault,
)
from ella_vault.freetext_eval import qualify
from ella_vault.testing import throwaway_provider

FIRST, LAST = "Marguerite", "Delacroix-Venn"
NAME = f"{FIRST} {LAST}"

# (label, text as typed, the parts that must be gone from what the model sees)
VARIANTS: list[tuple[str, str, tuple[str, ...]]] = [
    ("as registered", NAME, ("marguerite", "delacroix")),
    ("lowercase", NAME.lower(), ("marguerite", "delacroix")),
    ("upper case", NAME.upper(), ("marguerite", "delacroix")),
    ("extra spaces", f"  {FIRST}    {LAST}  ", ("marguerite", "delacroix")),
    ("space for hyphen", "Marguerite Delacroix Venn", ("marguerite", "delacroix")),
    ("hyphen for space", "marguerite-delacroix-venn", ("marguerite", "delacroix")),
    ("accents added", "Marguérite Délacroix-Venn", ("marguerite", "delacroix")),
    ("possessive", f"{NAME}'s", ("marguerite", "delacroix")),
    ("possessive, lowercase", f"{NAME.lower()}\u2019s", ("marguerite", "delacroix")),
    ("surname first", "DELACROIX-VENN, Marguerite", ("marguerite", "delacroix")),
    ("first name only", "marguerite", ("marguerite",)),
    ("last name only", "delacroix-venn", ("delacroix",)),
    ("initial and surname", "m. delacroix-venn", ("delacroix",)),
    ("in a quoted phrase", f"the “{NAME.lower()}” relationship", ("marguerite",)),
    ("zero-width inside", "Marguerite​ Delacroix-Venn", ("marguerite", "delacroix")),
]

APOSTROPHE = "Zoë-Marie O'Brien"
APOSTROPHE_VARIANTS = [
    "zoe marie obrien", "ZOEMARIE O'BRIEN", "zoe-marie o'brien", "o'brien's", "Z. O'Brien",
]  # fmt: skip

Make = Callable[[Path], Any]


def _case(tmp: Path) -> Any:
    v = Vault(tmp / "v.sqlite", throwaway_provider(), audit=MemoryAudit(), durable=False)
    return v.case("c1")


def _orch(_tmp: Path) -> Any:
    return TokenVault()


def _persistent(tmp: Path) -> Any:
    return PersistentTokenVault(tmp / "t.sqlite")


VAULTS = pytest.mark.parametrize("make", [_case, _orch, _persistent], ids=["case", "orch", "ask"])


def seen(out: Any) -> str:
    """What a model would be sent, folded the way a reader would compare it."""
    import unicodedata

    s = str(out)
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def registered(make: Make, tmp: Path, names: tuple[str, ...] = (NAME,)) -> Any:
    v = make(tmp)
    for n in names:
        v.token("PERSON", n)
    return v


@VAULTS
@pytest.mark.parametrize(("label", "text", "gone"), VARIANTS, ids=[v[0] for v in VARIANTS])
def test_a_variant_in_the_question_is_replaced(
    make: Make, tmp_path: Path, label: str, text: str, gone: tuple[str, ...]
) -> None:
    v = registered(make, tmp_path)
    out = v.scrub({"question": f"show the payments of {text} last month"})["question"]
    assert all(p not in seen(out) for p in gone), (label, out)
    v.assert_clean(out)  # what is left is clean for the scanner too


@VAULTS
@pytest.mark.parametrize(("label", "text", "gone"), VARIANTS, ids=[v[0] for v in VARIANTS])
def test_a_variant_in_teach_text_is_replaced(
    make: Make, tmp_path: Path, label: str, text: str, gone: tuple[str, ...]
) -> None:
    v = registered(make, tmp_path)
    out = v.scrub({"teach_text": f"a watched customer means anyone linked to {text}"})
    flat = seen(out)
    assert all(p not in flat for p in gone), (label, out)


@VAULTS
@pytest.mark.parametrize(("label", "text", "gone"), VARIANTS, ids=[v[0] for v in VARIANTS])
def test_a_variant_that_reaches_the_scanner_blocks_the_request(
    make: Make, tmp_path: Path, label: str, text: str, gone: tuple[str, ...]
) -> None:
    v = registered(make, tmp_path)
    prompt = f"system rules. user: payments for {text} please"
    with pytest.raises(LeakBlocked):
        v.assert_clean(prompt)


def test_a_variant_in_the_scanner_of_the_case_vault_is_a_finding(tmp_path: Path) -> None:
    case = registered(_case, tmp_path)
    scanner = OutboundScanner(case)
    for label, text, _ in VARIANTS:
        res = scanner.scan([("messages[1]", f"payments for {text}")])
        assert not res.ok, label


@VAULTS
def test_the_scan_fails_closed_when_it_cannot_run(
    make: Make, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    v = registered(make, tmp_path)

    def boom(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("matcher broke")

    target = v.matcher if hasattr(v, "matcher") else v._known
    monkeypatch.setattr(target, "find", boom)
    if hasattr(v, "matcher"):
        with pytest.raises(LeakBlocked):
            OutboundScanner(v).check([("x", "nothing to see")])
    else:
        with pytest.raises(LeakBlocked):
            v.assert_clean("nothing to see")


@VAULTS
def test_a_lowercase_copy_earlier_in_the_payload_than_the_typed_name_is_replaced(
    make: Make, tmp_path: Path
) -> None:
    v = make(tmp_path)  # nobody registered the name: only the question gives it away
    body = {
        "history": f"earlier we looked at {NAME.lower()} and her accounts",
        "datasets": ["customers"],
        "question": f"show payments for {NAME}",
    }
    out = v.scrub(body)
    assert "marguerite" not in seen(out) and "delacroix" not in seen(out)


@VAULTS
def test_accents_apostrophes_and_hyphens_inside_one_name(make: Make, tmp_path: Path) -> None:
    v = make(tmp_path)
    first = v.scrub({"question": f"payments for {APOSTROPHE}"})["question"]
    assert "zo" not in first.lower().replace("person", "")  # the whole name, not a tail
    for text in APOSTROPHE_VARIANTS:
        out = v.scrub({"note": "x", "question": f"and {text} again"})["question"]
        assert "brien" not in seen(out) and "zoemarie" not in seen(out), (text, out)


@VAULTS
def test_a_second_typed_name_is_found_in_every_form_too(make: Make, tmp_path: Path) -> None:
    v = registered(make, tmp_path, ("Jean-Luc Pérez", "Olu Adeyemi"))
    out = v.scrub({"question": "compare JEAN LUC PEREZ with olu adeyemi's accounts"})["question"]
    assert not any(p in seen(out) for p in ("jean", "perez", "olu", "adeyemi"))


# ---- analyst notes: withheld by default, replaced when a pipeline is open ----------------------
def _open_gate() -> FreeTextGate:
    pipe = RedactionPipeline([PatternRedactor(), ScriptRedactor(), CapsWordRedactor()])
    q = qualify(pipe, n=500)
    return FreeTextGate(pipe, q, ReleaseGate(min_recall={"NAME": 0.5}, min_samples=200))


@pytest.fixture(scope="module")
def open_gate() -> FreeTextGate:
    return _open_gate()


def test_an_analyst_note_variant_never_passes_with_the_gate_closed(tmp_path: Path) -> None:
    for make in (_case, _orch, _persistent):
        v = registered(make, tmp_path / make.__name__.strip("_") if False else tmp_path)
        for _label, text, gone in VARIANTS:
            out = v.scrub({"analyst_note": f"spoke with {text} about the transfer"})
            assert all(p not in seen(out) for p in gone)


def test_an_analyst_note_variant_is_replaced_with_the_gate_open(
    tmp_path: Path, open_gate: FreeTextGate
) -> None:
    vault = Vault(
        tmp_path / "v.sqlite", throwaway_provider(), audit=MemoryAudit(), durable=False,
        free_text=open_gate,
    )  # fmt: skip
    case = vault.case("c1")
    case.token("PERSON", NAME)
    for label, text, gone in VARIANTS:
        out = case.scrub({"analyst_note": f"the officer said that {text} asked for the transfer"})
        assert "withheld" not in str(out), label
        assert all(p not in seen(out) for p in gone), (label, out)


# ---- the ask path over HTTP ---------------------------------------------------------------------
def test_variants_of_a_stored_customer_name_never_reach_the_ask_prompt(tmp_path: Path) -> None:
    import sqlite3

    from ella_api import Settings, create_app
    from ella_llm import ScriptedAskModel
    from fastapi.testclient import TestClient

    from conftest import SPEC, hdr

    model = ScriptedAskModel()
    c = TestClient(create_app(Settings(data_dir=tmp_path, auth_tokens=SPEC), ask_model=model))
    c.headers.update(hdr("ann"))
    db = sqlite3.connect(f"file:{tmp_path / 'synth' / 'warehouse.sqlite'}?mode=ro", uri=True)
    name = db.execute(
        "SELECT name FROM customers WHERE customer_type='individual' ORDER BY customer_id LIMIT 1"
    ).fetchone()[0]
    db.close()
    first, last = name.split(" ", 1)
    typed = [
        name.lower(), name.upper(), f"{first}   {last}", f"{first}-{last}", f"{name}'s",
        f"“{name.lower()}”", last.lower(), first.lower(), f"{first[0].lower()}. {last}",
    ]  # fmt: skip
    for t in typed:
        r = c.post("/ask", json={"question": f"show 5 wholesale customers like {t}"})
        assert r.status_code == 200, (t, r.text)
    out = c.post("/ask", json={"question": f"premium means customers like {name.lower()}"})
    assert out.status_code == 200
    prompt = model.all_prompt_text().lower()
    assert len(model.requests) >= len(typed)
    assert first.lower() not in prompt and last.lower() not in prompt
