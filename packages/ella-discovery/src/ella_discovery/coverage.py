"""Coverage: which indicators, typologies and question types the mapped data can support.

Each requirement names the canonical attributes it needs. The engine looks each one up in a
view of the mapping (draft or approved) and returns supported, degraded or not supported, with
the reasons in plain words. "Absent in the source" and "not visible to this credential" are
kept apart, because the fix is different. The same table drives the capability banner a
future screen can show next to every answer.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from .model import CoverageItem, CoverageReport

Kind = Literal["indicator", "typology", "question"]
T = "transactions."
C = "customers."
A = "accounts."
_TXN = (T + "account_id", T + "ts", T + "amount", T + "direction")


@dataclass(frozen=True)
class Req:
    id: str
    label: str
    kind: Kind
    required: tuple[str, ...]
    optional: tuple[str, ...] = ()
    external: str = ""  # a source that is not part of this mapping (a watchlist, order data)
    quality: tuple[str, ...] = ()  # attributes whose completeness must be high


REQUIREMENTS: tuple[Req, ...] = (
    Req(
        "IND-STRUCT-01",
        "Structuring below the reporting threshold",
        "indicator",
        (*_TXN, T + "channel"),
        quality=(T + "amount", T + "ts"),
    ),
    Req(
        "IND-PASS-01",
        "Funds in and out again within days",
        "indicator",
        _TXN,
        quality=(T + "amount", T + "direction"),
    ),
    Req(
        "IND-GEO-01",
        "Payments to high-risk jurisdictions",
        "indicator",
        (*_TXN, T + "counterparty_country"),
        quality=(T + "counterparty_country",),
    ),
    Req(
        "IND-WATCH-01",
        "Payment to a watchlisted counterparty",
        "indicator",
        (T + "account_id", T + "ts", T + "amount", T + "counterparty_id"),
        external="a watchlist source",
    ),
    Req(
        "IND-TURNOVER-01",
        "Activity against expected turnover",
        "indicator",
        (
            C + "customer_id",
            C + "expected_monthly_turnover",
            A + "account_id",
            A + "customer_id",
            *_TXN,
        ),
        quality=(C + "expected_monthly_turnover",),
    ),
    Req(
        "IND-KYC-01",
        "Customer profile mitigates the pattern",
        "indicator",
        (
            C + "customer_id",
            C + "expected_monthly_turnover",
            A + "account_id",
            A + "customer_id",
            *_TXN,
        ),
        optional=(C + "risk_rating", C + "occupation"),
    ),
    Req(
        "IND-BASE-01",
        "Pattern is routine for this customer",
        "indicator",
        _TXN,
        optional=(T + "counterparty_country", T + "channel"),
    ),
    Req("TYP-STRUCT", "Structuring", "typology", (*_TXN, T + "channel")),
    Req("TYP-RAPID", "Rapid movement of funds", "typology", _TXN),
    Req("TYP-GEO", "High-risk geography", "typology", (*_TXN, T + "counterparty_country")),
    Req(
        "TYP-SANCTIONS",
        "Payments to listed parties",
        "typology",
        (T + "account_id", T + "counterparty_id"),
        external="a watchlist source",
    ),
    Req(
        "TYP-WASH",
        "Wash trade or self-match",
        "typology",
        (
            "orders.order_id",
            "orders.instrument_id",
            "orders.side",
            "orders.quantity",
            "orders.ordered_at",
        ),
        external="order data",
    ),
    Req(
        "TYP-SETTLE-FAIL",
        "Settlement fails",
        "typology",
        (
            "settlements.instruction_id",
            "settlements.settlement_status",
            "settlements.intended_settlement_date",
        ),
        external="settlement data",
    ),
    Req(
        "Q-CUSTOMER-FILTER",
        "Customers by country, risk, segment or status",
        "question",
        (C + "customer_id",),
        optional=(C + "country", C + "risk_rating", C + "segment_code", C + "status"),
    ),
    Req(
        "Q-RECENT-TO-COUNTERPARTY",
        "Customers with recent transactions to a counterparty",
        "question",
        (
            C + "customer_id",
            A + "account_id",
            A + "customer_id",
            T + "account_id",
            T + "ts",
            T + "counterparty_id",
        ),
    ),
    Req(
        "Q-MONEY-FLOW",
        "Where the money went, by country",
        "question",
        (A + "account_id", A + "customer_id", *_TXN, T + "counterparty_country"),
    ),
    Req(
        "Q-TOTALS",
        "Totals by channel and month",
        "question",
        (T + "ts", T + "amount", T + "channel"),
    ),
    Req("Q-DORMANT", "Dormant or closed customers", "question", (C + "customer_id", C + "status")),
)
_BY_ATTR: dict[str, list[str]] = {}
for _r in REQUIREMENTS:
    for _a in (*_r.required, *_r.optional):
        _BY_ATTR.setdefault(_a, []).append(_r.id)


def impact_of(attr_id: str) -> list[str]:
    return _BY_ATTR.get(attr_id, [])


@dataclass
class MappingView:
    """What the engine needs to know about a mapping, draft or approved."""

    state: dict[str, str] = field(default_factory=dict)  # attr id -> mapped | review
    null_rate: dict[str, float] = field(default_factory=dict)
    unmapped_codes: dict[str, float] = field(default_factory=dict)  # attr id -> share of rows
    not_visible: set[str] = field(
        default_factory=set
    )  # entities with an object this account cannot see
    external: set[str] = field(default_factory=set)  # external sources that are connected
    dq_low: set[str] = field(default_factory=set)  # entities whose data-quality score is poor
    basis: str = "draft"


def evaluate(view: MappingView) -> CoverageReport:
    items: list[CoverageItem] = []
    for r in REQUIREMENTS:
        missing: list[str] = []
        hidden: list[str] = []
        reasons: list[str] = []
        degraded = False
        for a in r.required:
            st = view.state.get(a)
            ent = a.split(".")[0]
            if st is None:
                (hidden if ent in view.not_visible else missing).append(a)
            elif st == "review":
                degraded = True
                reasons.append(f"mapping of {a} still needs review")
            if st is not None and view.null_rate.get(a, 0.0) > 0.1 and a in r.quality:
                degraded = True
                reasons.append(f"{a} is empty in {view.null_rate[a] * 100:.0f}% of sampled rows")
            if st is not None and view.unmapped_codes.get(a, 0.0) >= 0.005:
                degraded = True
                reasons.append(
                    f"{a} holds codes that are not mapped yet ({view.unmapped_codes[a] * 100:.1f}% of rows)"
                )
            if st is not None and ent in view.dq_low:
                degraded = True
                reasons.append(f"data quality of {ent} is poor")
        opt_missing = [a for a in r.optional if a not in view.state]
        if r.external and r.external not in view.external:
            reasons.append(f"needs {r.external}, which is not connected")
            missing.append(r.external)
        for a in missing:
            if "." in a:
                reasons.append(f"{a} has no field in the source (absent)")
        for a in hidden:
            reasons.append(f"{a} may sit in an object this account cannot see (not visible)")
        status: Literal["supported", "degraded", "not_supported"]
        if missing or hidden:
            status = "not_supported"
        elif degraded or opt_missing:
            status = "degraded"
            for a in opt_missing:
                reasons.append(f"optional {a} is not mapped; the result is less specific")
        else:
            status = "supported"
            reasons.append("every required attribute is mapped and no quality problem was measured")
        items.append(
            CoverageItem(
                id=r.id, label=r.label, kind=r.kind, status=status, reasons=sorted(set(reasons)),
                requires=[*r.required, *([r.external] if r.external else [])],
                missing=[m for m in missing if "." in m or m == r.external], not_visible=hidden,
            )
        )  # fmt: skip
    summary: dict[str, int] = {}
    for it in items:
        key = f"{it.kind}:{it.status}"
        summary[key] = summary.get(key, 0) + 1
    return CoverageReport(items=items, basis=view.basis, summary=summary)
