"""Indicator rules. Pure functions over evidence snapshots; no model is involved.

An indicator that cannot be evaluated is reported in `not_evaluated`. It is never
silently treated as "not hit".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

PACK_VERSION = "ind-pack/0.1.0"

REPORTING_THRESHOLD = 10_000.0
STRUCT_BAND_LOW = 9_000.0
PRIOR_DAYS = 90
HIGH_RISK_COUNTRIES = frozenset({"XA", "XB", "XC"})  # fictional codes, synthetic data only


@dataclass
class IndicatorHit:
    indicator_id: str
    strength: str  # low | medium | high
    hard: bool
    polarity: str  # supports_suspicion | mitigates
    evidence_ids: list[str]
    metrics: dict[str, Any]
    pack_version: str = PACK_VERSION
    evaluated_by: str = "deterministic"

    def to_dict(self) -> dict[str, Any]:
        return {
            "indicator_id": self.indicator_id,
            "pack_version": self.pack_version,
            "strength": self.strength,
            "hard": self.hard,
            "polarity": self.polarity,
            "evidence_ids": list(self.evidence_ids),
            "metrics": dict(self.metrics),
            "evaluated_by": self.evaluated_by,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> IndicatorHit:
        return cls(
            indicator_id=d["indicator_id"],
            strength=d["strength"],
            hard=bool(d["hard"]),
            polarity=d["polarity"],
            evidence_ids=list(d["evidence_ids"]),
            metrics=dict(d["metrics"]),
            pack_version=d.get("pack_version", PACK_VERSION),
            evaluated_by=d.get("evaluated_by", "deterministic"),
        )


@dataclass
class IndicatorInput:
    window_start: str
    window_end: str
    customer: dict[str, Any] | None
    transactions: list[dict[str, Any]] | None
    agg_window: list[dict[str, Any]] | None
    agg_prior: list[dict[str, Any]] | None
    watchlist: list[dict[str, Any]] | None
    evidence: dict[str, str] = field(default_factory=dict)  # role -> evidence id


@dataclass
class IndicatorResult:
    hits: list[IndicatorHit]
    not_evaluated: list[str]


def _req[T](x: T | None) -> T:
    if x is None:
        raise ValueError("indicator input missing; caller must check before evaluating")
    return x


def _r(x: float) -> float:
    return round(float(x), 2)


def window_days(start: str, end: str) -> int:
    return (date.fromisoformat(end) - date.fromisoformat(start)).days + 1


def _split(
    rows: list[dict[str, Any]], start: str, end: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    win = [r for r in rows if start <= r["ts"] <= end]
    prior = [r for r in rows if r["ts"] < start]
    return win, prior


def _structuring(inp: IndicatorInput, days: int) -> IndicatorHit | None:
    txns = _req(inp.transactions)

    def match(r: dict[str, Any]) -> bool:
        return bool(
            r["channel"] == "cash"
            and r["direction"] == "credit"
            and STRUCT_BAND_LOW <= r["amount"] < REPORTING_THRESHOLD
        )

    win, prior = _split(txns, inp.window_start, inp.window_end)
    w = [r for r in win if match(r)]
    p = [r for r in prior if match(r)]
    if len(w) < 3:
        return None
    return IndicatorHit(
        "IND-STRUCT-01",
        "high" if len(w) >= 5 else "medium",
        False,
        "supports_suspicion",
        [inp.evidence["transactions"]],
        {
            "count": len(w),
            "total": _r(sum(r["amount"] for r in w)),
            "band_low": STRUCT_BAND_LOW,
            "threshold": REPORTING_THRESHOLD,
            "window_days": days,
            "prior_count": len(p),
            "prior_days": PRIOR_DAYS,
            "window_rate": round(len(w) / days, 4),
            "prior_rate": round(len(p) / PRIOR_DAYS, 4),
        },
    )


def _pass_through(inp: IndicatorInput, days: int) -> IndicatorHit | None:
    win, prior = _split(_req(inp.transactions), inp.window_start, inp.window_end)
    t_in = sum(r["amount"] for r in win if r["direction"] == "credit")
    t_out = sum(r["amount"] for r in win if r["direction"] == "debit")
    if t_in < 20_000 or t_out < 0.8 * t_in:
        return None
    p_in = sum(r["amount"] for r in prior if r["direction"] == "credit")
    return IndicatorHit(
        "IND-PASS-01",
        "high" if t_in >= 40_000 else "medium",
        False,
        "supports_suspicion",
        [inp.evidence["transactions"]],
        {
            "total_in": _r(t_in),
            "total_out": _r(t_out),
            "out_in_ratio": _r(t_out / t_in),
            "min_in": 20_000.0,
            "min_ratio": 0.8,
            "window_days": days,
            "prior_in": _r(p_in),
            "prior_days": PRIOR_DAYS,
            "window_rate": _r(t_in / days),
            "prior_rate": _r(p_in / PRIOR_DAYS),
        },
    )


def _geo(inp: IndicatorInput, days: int) -> IndicatorHit | None:

    def risky(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            r
            for r in rows
            if r["direction"] == "debit" and r["counterparty_country"] in HIGH_RISK_COUNTRIES
        ]

    w = risky(_req(inp.agg_window))
    p = risky(_req(inp.agg_prior))
    count = sum(int(r["n"]) for r in w)
    total = sum(float(r["total"]) for r in w)
    if count < 2 or total < 5_000:
        return None
    p_total = sum(float(r["total"]) for r in p)
    return IndicatorHit(
        "IND-GEO-01",
        "high" if total >= 20_000 else "medium",
        False,
        "supports_suspicion",
        [inp.evidence["agg_window"], inp.evidence["agg_prior"]],
        {
            "count": count,
            "total": _r(total),
            "min_count": 2,
            "min_total": 5_000.0,
            "window_days": days,
            "prior_total": _r(p_total),
            "prior_days": PRIOR_DAYS,
            "window_rate": _r(total / days),
            "prior_rate": _r(p_total / PRIOR_DAYS),
            "countries": sorted({r["counterparty_country"] for r in w}),
        },
    )


def _watchlist(inp: IndicatorInput) -> IndicatorHit | None:
    watch = _req(inp.watchlist)
    if not watch:
        return None
    ids = {r["id"] for r in watch}
    win, _ = _split(_req(inp.transactions), inp.window_start, inp.window_end)
    hit_tx = [r for r in win if r["counterparty_id"] in ids]
    return IndicatorHit(
        "IND-WATCH-01",
        "high",
        True,
        "supports_suspicion",
        [inp.evidence["watchlist"], inp.evidence["transactions"]],
        {
            "matched_counterparties": len(ids),
            "payments": len(hit_tx),
            "total": _r(sum(r["amount"] for r in hit_tx)),
        },
    )


def evaluate(inp: IndicatorInput) -> IndicatorResult:
    hits: list[IndicatorHit] = []
    missing: list[str] = []
    days = window_days(inp.window_start, inp.window_end)

    if inp.transactions is None:
        missing += ["IND-STRUCT-01", "IND-PASS-01", "IND-TURNOVER-01", "IND-KYC-01"]
    else:
        for h in (_structuring(inp, days), _pass_through(inp, days)):
            if h:
                hits.append(h)
    if inp.agg_window is None or inp.agg_prior is None:
        missing.append("IND-GEO-01")
    else:
        g = _geo(inp, days)
        if g:
            hits.append(g)
    if inp.watchlist is None or inp.transactions is None:
        missing.append("IND-WATCH-01")
    else:
        w = _watchlist(inp)
        if w:
            hits.append(w)

    if inp.customer is not None and inp.transactions is not None:
        win, _ = _split(inp.transactions, inp.window_start, inp.window_end)
        credits = sum(r["amount"] for r in win if r["direction"] == "credit")
        monthly = credits * 30 / days
        expected = float(inp.customer["expected_monthly_turnover"])
        metrics = {
            "window_credits": _r(credits),
            "scaled_monthly": _r(monthly),
            "expected_monthly": _r(expected),
            "window_days": days,
            "multiple": _r(monthly / expected) if expected else 0.0,
        }
        ev = [inp.evidence["kyc"], inp.evidence["transactions"]]
        if expected and monthly >= 2 * expected:
            hits.append(
                IndicatorHit("IND-TURNOVER-01", "medium", False, "supports_suspicion", ev, metrics)
            )
        elif expected and monthly <= 1.2 * expected:
            hits.append(IndicatorHit("IND-KYC-01", "low", False, "mitigates", ev, metrics))
    elif inp.customer is None:
        missing += ["IND-TURNOVER-01", "IND-KYC-01"]

    # Baseline: every non-hard pattern that fired was already running at a similar rate before the window.
    patterns = [h for h in hits if h.indicator_id in {"IND-STRUCT-01", "IND-PASS-01", "IND-GEO-01"}]
    if patterns and all(
        h.metrics["prior_rate"] >= 0.5 * h.metrics["window_rate"] for h in patterns
    ):
        ev_ids = sorted({e for h in patterns for e in h.evidence_ids})
        hits.append(
            IndicatorHit(
                "IND-BASE-01",
                "medium",
                False,
                "mitigates",
                ev_ids,
                {
                    "routine_patterns": len(patterns),
                    "prior_days": PRIOR_DAYS,
                    "min_prior_share": 0.5,
                },
            )
        )
    return IndicatorResult(sorted(hits, key=lambda h: h.indicator_id), sorted(set(missing)))


def hit_text(hit: IndicatorHit) -> str:
    """Wording for a hit. Uses only numbers that are in the hit's metrics."""
    m = hit.metrics
    i = hit.indicator_id
    if i == "IND-STRUCT-01":
        return (
            f"{m['count']} cash deposits of {m['band_low']:.2f} or more and under {m['threshold']:.2f} "
            f"in the {m['window_days']} day alert window, {m['total']:.2f} in total; "
            f"{m['prior_count']} similar deposits in the prior {m['prior_days']} days."
        )
    if i == "IND-PASS-01":
        return (
            f"{m['total_in']:.2f} received and {m['total_out']:.2f} paid out in the "
            f"{m['window_days']} day alert window (ratio {m['out_in_ratio']:.2f}); "
            f"{m['prior_in']:.2f} received in the prior {m['prior_days']} days."
        )
    if i == "IND-GEO-01":
        return (
            f"{m['count']} payments totalling {m['total']:.2f} to counterparties in jurisdictions "
            f"on the synthetic high-risk list in the {m['window_days']} day alert window; "
            f"{m['prior_total']:.2f} in the prior {m['prior_days']} days."
        )
    if i == "IND-WATCH-01":
        return (
            f"{m['payments']} payments totalling {m['total']:.2f} to "
            f"{m['matched_counterparties']} counterparties on the synthetic watchlist."
        )
    if i == "IND-TURNOVER-01":
        return (
            f"Credits of {m['window_credits']:.2f} in {m['window_days']} days, equal to "
            f"{m['scaled_monthly']:.2f} a month against {m['expected_monthly']:.2f} expected "
            f"in the KYC profile ({m['multiple']:.2f} times)."
        )
    if i == "IND-KYC-01":
        return (
            f"Credits of {m['window_credits']:.2f} in {m['window_days']} days, equal to "
            f"{m['scaled_monthly']:.2f} a month, within {m['expected_monthly']:.2f} expected "
            f"in the KYC profile."
        )
    if i == "IND-BASE-01":
        return (
            f"{m['routine_patterns']} alerted pattern was already running at a similar rate "
            f"in the prior {m['prior_days']} days."
        )
    return f"Indicator {i} fired."
