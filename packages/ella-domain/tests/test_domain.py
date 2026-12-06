from __future__ import annotations

import pytest
from ella_domain import (
    Claim,
    ClaimKind,
    Disposition,
    IndicatorHit,
    IndicatorInput,
    apply_floor,
    canonical_json,
    hash_json,
    make_evidence_id,
)
from ella_domain.indicators import evaluate, window_days


def test_canonical_json_is_order_independent_and_rejects_nan() -> None:
    assert canonical_json({"b": 1, "a": [1, 2]}) == canonical_json({"a": [1, 2], "b": 1})
    assert hash_json({"x": 1}) == hash_json({"x": 1})
    with pytest.raises(ValueError):
        canonical_json({"x": float("nan")})


def test_evidence_id_is_deterministic_and_depends_on_content() -> None:
    a = make_evidence_id("r1", "t", "h1", "c1")
    assert a == make_evidence_id("r1", "t", "h1", "c1")
    assert a != make_evidence_id("r1", "t", "h1", "c2")
    assert a != make_evidence_id("r2", "t", "h1", "c1")
    assert a.startswith("EV-")


def test_claim_parse_is_strict() -> None:
    ok = {"id": "C1", "text": "x", "kind": "existence", "evidence_ids": ["EV-1"]}
    assert Claim.from_dict(ok).kind is ClaimKind.EXISTENCE
    with pytest.raises(ValueError):
        Claim.from_dict({**ok, "surprise": 1})
    with pytest.raises(ValueError):
        Claim.from_dict({**ok, "kind": "poem"})
    with pytest.raises(ValueError):
        Claim.from_dict({**ok, "evidence_ids": "EV-1"})


def hit(i: str, hard: bool = False, pol: str = "supports_suspicion") -> IndicatorHit:
    return IndicatorHit(i, "high", hard, pol, ["EV-1"], {})


def test_floor_close_needs_a_verified_mitigating_claim() -> None:
    r = apply_floor(
        Disposition.CLOSE_FALSE_POSITIVE,
        hits=[],
        verified_mitigating_claims=0,
        mandatory_evidence_ok=True,
        force_abstain=False,
    )
    assert r.final is Disposition.INSUFFICIENT_EVIDENCE and r.applied == ["F10"]
    r = apply_floor(
        Disposition.CLOSE_FALSE_POSITIVE,
        hits=[],
        verified_mitigating_claims=1,
        mandatory_evidence_ok=True,
        force_abstain=False,
    )
    assert r.final is Disposition.CLOSE_FALSE_POSITIVE and r.applied == []


def test_floor_hard_hit_forces_escalate_and_never_lowers() -> None:
    r = apply_floor(
        Disposition.CLOSE_FALSE_POSITIVE,
        hits=[hit("IND-WATCH-01", hard=True)],
        verified_mitigating_claims=2,
        mandatory_evidence_ok=True,
        force_abstain=False,
    )
    assert r.final is Disposition.ESCALATE and "F2" in r.applied
    r = apply_floor(
        Disposition.SAR_CONSIDERATION,
        hits=[hit("IND-WATCH-01", hard=True)],
        verified_mitigating_claims=0,
        mandatory_evidence_ok=True,
        force_abstain=False,
    )
    assert r.final is Disposition.SAR_CONSIDERATION


def test_floor_missing_evidence_and_force_abstain() -> None:
    r = apply_floor(
        Disposition.CLOSE_FALSE_POSITIVE,
        hits=[],
        verified_mitigating_claims=3,
        mandatory_evidence_ok=False,
        force_abstain=False,
    )
    assert r.final is Disposition.INSUFFICIENT_EVIDENCE and r.applied[0] == "F3"
    r = apply_floor(
        Disposition.ESCALATE,
        hits=[],
        verified_mitigating_claims=0,
        mandatory_evidence_ok=True,
        force_abstain=True,
    )
    assert r.final is Disposition.INSUFFICIENT_EVIDENCE and r.applied == ["F4"]


def tx(
    ts: str, amt: float, d: str = "credit", ch: str = "cash", cp: str = "CP-0001"
) -> dict[str, object]:
    return {
        "ts": ts,
        "amount": amt,
        "direction": d,
        "channel": ch,
        "counterparty_id": cp,
        "account_id": "A",
    }


def test_structuring_indicator_and_missing_inputs_are_not_hits() -> None:
    rows = [tx(f"2026-06-{d:02d}", 9500.0) for d in (16, 18, 20)]
    inp = IndicatorInput(
        "2026-06-15",
        "2026-06-28",
        {"expected_monthly_turnover": 3000},
        rows,
        [],
        [],
        [],
        {
            "kyc": "EV-k",
            "transactions": "EV-t",
            "agg_window": "EV-a",
            "agg_prior": "EV-b",
            "watchlist": "EV-w",
        },
    )
    res = evaluate(inp)
    ids = [h.indicator_id for h in res.hits]
    assert "IND-STRUCT-01" in ids and "IND-TURNOVER-01" in ids and "IND-BASE-01" not in ids
    assert window_days("2026-06-15", "2026-06-28") == 14

    inp.transactions = None
    res = evaluate(inp)
    assert "IND-STRUCT-01" in res.not_evaluated and res.hits == []


def test_two_deposits_do_not_fire() -> None:
    rows = [tx("2026-06-16", 9500.0), tx("2026-06-18", 9500.0)]
    inp = IndicatorInput(
        "2026-06-15", "2026-06-28", None, rows, [], [], [], {"transactions": "EV-t"}
    )
    assert all(h.indicator_id != "IND-STRUCT-01" for h in evaluate(inp).hits)
