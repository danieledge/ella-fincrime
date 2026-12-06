"""Pure parts of the panel: the confidence rubric, the checks, the stub linter and initials."""

from __future__ import annotations

from typing import Any

import pytest
from ella_api.challenge import OPPOSITE
from ella_api.invstore import initials_of
from ella_api.linter import lint
from ella_api.panel import ALL_INDICATORS, confidence, human_checks, indicator_rows


def run_out(**over: Any) -> dict[str, Any]:
    hit = {"indicator_id": "IND-GEO-01", "polarity": "supports_suspicion", "strength": "medium",
           "hard": False, "evidence_ids": ["EV-aaaaaaaaaaaa"]}  # fmt: skip
    out: dict[str, Any] = {
        "coverage": {k: "ok" for k in ("alert", "kyc", "transactions", "screening")},
        "not_evaluated": [], "indicator_hits": [hit],
        "claims": [{"id": "C1", "verification": "verified"}],
        "recommendation": {"floor_applied": [], "gaps": [], "needs_human": False,
                           "proposed_disposition": "ESCALATE", "disposition": "ESCALATE"},
    }  # fmt: skip
    out.update(over)
    return out


def test_band_follows_the_number_of_named_reasons() -> None:
    clean = confidence(run_out())
    assert clean["band"] == "high" and clean["would_be_higher_if"] == []
    one = confidence(run_out(not_evaluated=["IND-WATCH-01"]))
    assert one["band"] == "moderate" and len(one["would_be_higher_if"]) == 1
    two = confidence(
        run_out(
            not_evaluated=["IND-WATCH-01"],
            claims=[{"id": "C1", "verification": "removed"}],
        )
    )
    assert two["band"] == "low" and len(two["reasons"]) == 2
    assert all(r.endswith(".") for r in two["would_be_higher_if"])
    assert clean["calibrated"] is False


def test_no_indicator_and_mixed_signals_are_reasons() -> None:
    assert confidence(run_out(indicator_hits=[]))["band"] == "moderate"
    both = run_out()
    both["indicator_hits"].append(
        {**both["indicator_hits"][0], "indicator_id": "IND-KYC-01", "polarity": "mitigates"}
    )
    assert confidence(both)["band"] == "moderate"
    assert any("Weigh" in c for c in human_checks(both))


def test_indicator_rows_name_all_three_states() -> None:
    rows = indicator_rows(run_out(not_evaluated=["IND-WATCH-01"]))
    assert [r["indicator_id"] for r in rows] == list(ALL_INDICATORS)
    states = {r["indicator_id"]: r["status"] for r in rows}
    assert states["IND-GEO-01"] == "met" and states["IND-WATCH-01"] == "could_not_evaluate"
    assert states["IND-PASS-01"] == "not_met"


def test_stub_linter_finds_listed_phrases_and_counts_citations() -> None:
    bad = lint("We have reported this to the authorities.", cited=2, total=3)
    assert bad[0]["status"] == "warn" and bad[1]["status"] == "warn"
    ok = lint("Routine payee.", cited=3, total=3)
    assert [c["status"] for c in ok] == ["ok", "ok"] and "not a tipping-off review" in ok[0]["text"]


@pytest.mark.parametrize(
    ("subject", "initials"),
    [("ann", "AN"), ("ann.analyst@firm", "AA"), ("bob-smith", "BS"), ("", "??"), ("x", "X")],
)
def test_initials(subject: str, initials: str) -> None:
    assert initials_of(subject) == initials


def test_a_challenge_always_argues_for_something_else() -> None:
    assert all(k != v for k, v in OPPOSITE.items())
