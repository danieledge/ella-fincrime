"""The free-text gate: closed by default, opened only by a measured, matching pipeline."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest
from ella_domain import MemoryAudit
from ella_vault import (
    DEFAULT_GATE,
    CapsWordRedactor,
    FreeTextGate,
    PatternRedactor,
    Qualification,
    RedactionPipeline,
    ReleaseGate,
    ScriptRedactor,
    Vault,
)
from ella_vault.freetext import PLACEHOLDER_REASON, wilson
from ella_vault.freetext_eval import qualify
from ella_vault.testing import throwaway_provider

CANARY = "Zyxwen Quorthal"
TEXT = f"Spoke to the buyer, {CANARY}, who paid from GB82WEST12345698765432."


def make_vault(tmp: Path, gate: FreeTextGate | None = None) -> Vault:
    return Vault(
        tmp / "v.sqlite", throwaway_provider(), audit=MemoryAudit(), durable=False, free_text=gate
    )


def union() -> RedactionPipeline:
    return RedactionPipeline([PatternRedactor(), ScriptRedactor(), CapsWordRedactor()])


@pytest.fixture(scope="module")
def qualification() -> Qualification:
    return qualify(union(), n=500)


def lenient() -> ReleaseGate:
    return ReleaseGate(min_recall={"NAME": 0.5}, min_samples=200)  # lower bound by default


# ---- closed by default ---------------------------------------------------------------------
def test_default_gate_is_closed_and_says_why() -> None:
    ok, why = DEFAULT_GATE.decision("T1")
    assert not ok and "no redaction pipeline" in why
    assert DEFAULT_GATE.status()["qualified"] is False


def test_without_a_pipeline_free_text_is_replaced_by_a_placeholder(tmp_path: Path) -> None:
    case = make_vault(tmp_path).case("c1")
    out = case.scrub({"narrative": TEXT, "amount": 5})
    assert CANARY not in str(out) and "WEST1234" not in str(out)
    assert PLACEHOLDER_REASON in out["narrative"] and out["narrative"].startswith("TEXT_")
    assert out["amount"] == 5
    (n,) = case.free_text_notices()
    assert n["code"] == "free_text_withheld" and n["source"] == "narrative"
    assert n["reason"] == PLACEHOLDER_REASON and n["chars"] == len(TEXT)
    assert CANARY not in str(n)


def test_the_placeholder_is_deterministic_and_rehydratable(tmp_path: Path) -> None:
    v = make_vault(tmp_path)
    a = v.case("c1").free_text(TEXT, source="note")
    b = v.case("c1").free_text(TEXT, source="note")
    assert a == b
    tok = a.split(" ")[0]

    class Actor:
        subject = "ann"
        roles = frozenset({"investigator"})

    assert TEXT in v.rehydrate("c1", tok, Actor(), "evidence view")


def test_every_free_text_key_and_list_item_is_gated(tmp_path: Path) -> None:
    case = make_vault(tmp_path).case("c1")
    body = {"notes": [f"call {CANARY}", "second"], "sample": [{"comment": f"{CANARY} again"}]}
    out = case.scrub(body)
    assert CANARY not in str(out)
    assert {n["source"] for n in case.free_text_notices()} == {"notes", "sample.comment"}


def test_notices_merge_repeats_and_report_since_a_mark(tmp_path: Path) -> None:
    case = make_vault(tmp_path).case("c1")
    case.free_text("first", source="note")
    mark = case.free_text_mark()
    case.free_text("second", source="note")
    case.free_text("third", source="note")
    got = case.free_text_notices(mark)
    assert len(got) == 1 and got[0]["occurrences"] == 2


def test_question_is_not_withheld_but_is_strictly_scrubbed(tmp_path: Path) -> None:
    case = make_vault(tmp_path).case("c1")
    out = case.scrub({"question": f"Is {CANARY} a customer?"})
    assert CANARY not in out["question"] and "withheld" not in out["question"]
    assert case.free_text_notices() == []


def test_instruction_gate_mode_withholds_the_question_too(tmp_path: Path) -> None:
    gate = FreeTextGate.closed(ReleaseGate(instruction_text="gate"))
    case = make_vault(tmp_path, gate).case("c1")
    out = case.scrub({"question": "how many?"})
    assert PLACEHOLDER_REASON in out["question"]


def test_empty_text_passes_without_a_notice(tmp_path: Path) -> None:
    case = make_vault(tmp_path).case("c1")
    assert case.scrub({"note": "  "}) == {"note": "  "}
    assert case.free_text_notices() == []


# ---- opened by a measurement ---------------------------------------------------------------
def test_a_matching_measured_pipeline_opens_the_gate(
    tmp_path: Path, qualification: Qualification
) -> None:
    gate = FreeTextGate(union(), qualification, lenient())
    assert gate.decision("T1") == (True, "qualified")
    case = make_vault(tmp_path, gate).case("c1")
    out = case.scrub({"note": TEXT})
    assert CANARY not in out["note"] and "GB82" not in out["note"]
    assert "withheld" not in out["note"]
    (n,) = case.free_text_notices()
    assert n["code"] == "free_text_redacted" and n["pipeline"] == union().fingerprint()
    assert n["replaced"]["NAME"] >= 1  # the IBAN was already tokenised by the known-value stage


def test_the_release_gate_decides_not_the_pipeline(qualification: Qualification) -> None:
    point, lo, _, n = qualification.rate("NAME")
    assert n >= 300
    strict = ReleaseGate(min_recall={"NAME": 0.95})
    ok, why = qualification.meets(strict)
    assert not ok and "NAME recall" in why[0]
    assert FreeTextGate(union(), qualification, strict).decision()[0] is False
    assert qualification.meets(ReleaseGate(min_recall={"NAME": point - 0.01}, bound="point"))[0]
    # the lower bound of the interval is below the point estimate
    assert not qualification.meets(
        ReleaseGate(min_recall={"NAME": point - 0.001}, bound="wilson_lower")
    )[0]
    assert qualification.meets(ReleaseGate(min_recall={"NAME": lo - 0.001}, bound="wilson_lower"))[
        0
    ]


def test_changing_the_pipeline_closes_the_gate(qualification: Qualification) -> None:
    other = RedactionPipeline([PatternRedactor(), CapsWordRedactor()])
    ok, why = FreeTextGate(other, qualification, lenient()).decision()
    assert not ok and "changed since it was measured" in why


def test_a_pipeline_without_a_measurement_is_closed() -> None:
    assert (
        FreeTextGate(union(), None, lenient()).decision()[1]
        == "the pipeline has no qualification measurement"
    )


def test_dev_split_measurements_never_qualify(qualification: Qualification) -> None:
    dev = dataclasses.replace(qualification, split="dev")
    ok, why = dev.meets(lenient())
    assert not ok and "held-out" in why[0]


def test_a_small_corpus_cannot_qualify(qualification: Qualification) -> None:
    small = dataclasses.replace(qualification, recall={"NAME": (49, 50)})
    ok, why = small.meets(ReleaseGate(min_recall={"NAME": 0.9}, min_samples=300))
    assert not ok and "labelled spans" in why[0]


def test_a_gated_kind_missing_from_the_measurement_fails(qualification: Qualification) -> None:
    ok, _why = qualification.meets(ReleaseGate(min_recall={"UNKNOWN_KIND": 0.5}, min_samples=1))
    assert not ok


def test_qualification_round_trips_through_json(
    tmp_path: Path, qualification: Qualification
) -> None:
    f = tmp_path / "q.json"
    qualification.save(f)
    assert Qualification.load(f) == qualification


def test_a_failing_redactor_withholds_the_text(tmp_path: Path) -> None:
    class Broken:
        name, local = "broken", True

        def spans(self, text: str) -> list:  # type: ignore[type-arg]
            raise ValueError("down")

        def fingerprint(self) -> dict[str, str]:
            return {"name": "broken"}

    pipe = RedactionPipeline([Broken()])
    q = dataclasses.replace(
        qualify(union(), n=500), pipeline=pipe.fingerprint(), components=tuple(pipe.describe())
    )
    gate = FreeTextGate(pipe, q, lenient())
    assert gate.decision()[0]
    case = make_vault(tmp_path, gate).case("c1")
    out = case.scrub({"note": TEXT})
    assert CANARY not in out["note"] and "the redactor failed" in out["note"]
    assert case.free_text_notices()[0]["code"] == "free_text_redactor_failed"


def test_status_records_policy_pipeline_and_measurement(qualification: Qualification) -> None:
    s = FreeTextGate(union(), qualification, lenient()).status()
    assert s["policy"] == "free-text/v1" and s["qualified"] is True
    assert s["pipeline"] == union().fingerprint() and len(s["components"]) == 3
    assert s["gate"]["min_recall"] == {"NAME": 0.5}
    m = s["measured"]
    assert (
        m["split"] == "heldout"
        and m["name_spans"] >= 300
        and m["name_recall_ci95"][0] < m["name_recall"]
    )


def test_t0_is_not_gated() -> None:
    from ella_orchestration import TokenVault

    v = TokenVault()
    res = DEFAULT_GATE.process(v, TEXT, source="note", tier="T0")
    assert res.text == TEXT and res.notice is None


def test_wilson_interval_is_sane() -> None:
    lo, hi = wilson(50, 100)
    assert 0.40 < lo < 0.5 < hi < 0.60
    assert wilson(0, 0) == (0.0, 1.0)
    lo, hi = wilson(100, 100)
    assert hi > 0.999 and lo > 0.95
