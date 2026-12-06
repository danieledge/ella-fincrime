"""Data-quality scoring on six dimensions, per object, from the sampled profiles.

Completeness, validity, uniqueness, consistency, timeliness and plausibility, each 0 to 100,
with the measurement behind each finding and the indicators it affects. The score is an aid to
a conversation with the data owner; the firm sets thresholds. Sampled figures are samples, and
the findings say so.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from .canonical import BY_ID
from .coverage import impact_of
from .model import (
    DqFinding,
    DqObject,
    DqReport,
    FieldProposal,
    JoinCandidate,
    ObjectEntity,
    ObjectProfile,
)

Rows = list[dict[str, Any]]


def _pct(x: float) -> float:
    return round(max(0.0, min(1.0, x)) * 100, 1)


def freshness_score(days: float | None) -> float:
    if days is None:
        return 50.0
    for limit, score in ((2, 100.0), (7, 85.0), (31, 60.0), (92, 30.0)):
        if days <= limit:
            return score
    return 10.0


def score_object(
    prof: ObjectProfile,
    entity: ObjectEntity | None,
    props: list[FieldProposal],
    joins: list[JoinCandidate],
    rows: Rows,
    as_of: date,
) -> DqObject:
    name = prof.object
    find: list[DqFinding] = []
    mapped = [p for p in props if p.target]
    comp: list[float] = []
    valid: list[float] = []

    def add(
        dim: str, sev: str, text: str, field: str | None = None, attr: str | None = None
    ) -> None:
        find.append(DqFinding(
            object=name, dimension=dim, severity=sev,  # type: ignore[arg-type]
            text=text, field=field, impact=impact_of(attr) if attr else [],
        ))  # fmt: skip

    for p in mapped:
        col = prof.columns.get(p.source_field)
        a = BY_ID.get(p.target or "")
        if col is None or a is None:
            continue
        empty = min(1.0, col.null_rate + col.empty_rate + col.sentinel_rate)
        if p.critical or a.critical:
            comp.append(1 - empty)
            if empty > 0.5:
                add(
                    "completeness",
                    "fail",
                    f"{p.source_field} is empty or a placeholder in {empty * 100:.0f}% of sampled rows",
                    p.source_field,
                    a.id,
                )
            elif empty > 0.1:
                add(
                    "completeness",
                    "warn",
                    f"{p.source_field} is empty or a placeholder in {empty * 100:.0f}% of sampled rows",
                    p.source_field,
                    a.id,
                )
        if a.type in {"date", "datetime"} and col.date_parse_rate is not None:
            valid.append(col.date_parse_rate)
            if col.date_parse_rate < 0.98:
                add(
                    "validity",
                    "warn",
                    f"{(1 - col.date_parse_rate) * 100:.1f}% of {p.source_field} values do not parse as dates",
                    p.source_field,
                    a.id,
                )
        elif a.value_kind == "iso_country" and col.iso_country_rate is not None:
            valid.append(col.iso_country_rate)
            if col.iso_country_rate < 0.98:
                add(
                    "validity",
                    "info",
                    f"{(1 - col.iso_country_rate) * 100:.1f}% of {p.source_field} values are not ISO 3166 codes: unknown enumeration or a private code",
                    p.source_field,
                    a.id,
                )
        elif a.value_kind == "iso_currency" and col.iso_currency_rate is not None:
            valid.append(col.iso_currency_rate)
            if col.iso_currency_rate < 0.98:
                add(
                    "validity",
                    "warn",
                    f"{(1 - col.iso_currency_rate) * 100:.1f}% of {p.source_field} values are not ISO 4217 codes",
                    p.source_field,
                    a.id,
                )
        elif a.value_kind == "enum" and p.transform.kind in {"code_map", "identity"}:
            share_bad = _unmapped_share(p)
            valid.append(1 - share_bad)
            if share_bad > 0:
                add(
                    "validity",
                    "warn",
                    f"{share_bad * 100:.1f}% of {p.source_field} rows hold a code with no canonical meaning yet",
                    p.source_field,
                    a.id,
                )
        if col.possibly_masked:
            add(
                "plausibility",
                "warn",
                f"{p.source_field} looks masked or hidden from this account",
                p.source_field,
                a.id,
            )
    # uniqueness of the object's key
    uniq: list[float] = []
    for p in mapped:
        a = BY_ID.get(p.target or "")
        col = prof.columns.get(p.source_field)
        if a is not None and a.key and col is not None:
            uniq.append(col.uniqueness)
            if col.uniqueness < 0.999:
                add(
                    "uniqueness",
                    "fail",
                    f"key {p.source_field} is {col.uniqueness * 100:.1f}% unique in the sample",
                    p.source_field,
                    a.id,
                )
    # consistency: referential containment, amount without currency
    cons: list[float] = []
    for j in joins:
        if j.child_object == name:
            cons.append(j.containment)
            if j.containment < 0.98:
                add(
                    "consistency",
                    "warn",
                    f"{(1 - j.containment) * 100:.1f}% of {j.child_field} values have no parent in {j.parent_object}.{j.parent_field} (orphans)",
                    j.child_field,
                )
    amt = next(
        (
            p
            for p in mapped
            if p.target and BY_ID[p.target].type == "amount" and p.target.endswith(".amount")
        ),
        None,
    )
    ccy_col = next(
        (c for c, cp in prof.columns.items() if (cp.iso_currency_rate or 0) >= 0.8), None
    )
    if amt and ccy_col and rows:
        bad = sum(1 for r in rows if r.get(amt.source_field) is not None and not r.get(ccy_col))
        cons.append(1 - bad / len(rows))
        if bad:
            add(
                "consistency",
                "warn",
                f"{bad} sampled rows have an amount and no currency",
                amt.source_field,
                amt.target,
            )
    # plausibility
    plaus: list[float] = []
    for p in mapped:
        col = prof.columns.get(p.source_field)
        a = BY_ID.get(p.target or "")
        if col is None or a is None:
            continue
        if (
            a.type == "amount"
            and col.negative_rate
            and any(x.target == f"{a.entity}.direction" for x in mapped)
        ):
            plaus.append(1 - col.negative_rate)
            if col.negative_rate > 0.01:
                add(
                    "plausibility",
                    "warn",
                    f"{col.negative_rate * 100:.1f}% of {p.source_field} are negative although a direction field exists: signed amounts would double count",
                    p.source_field,
                    a.id,
                )
        if a.type in {"date", "datetime"} and col.future_rate:
            plaus.append(1 - col.future_rate)
            add(
                "plausibility",
                "warn",
                f"{col.future_rate * 100:.1f}% of {p.source_field} lie after the reference date",
                p.source_field,
                a.id,
            )
        if col.midnight_rate and col.midnight_rate > 0.95 and col.inferred == "datetime":
            add(
                "plausibility",
                "info",
                f"{p.source_field} is a timestamp but every value is at midnight: date-only data",
                p.source_field,
                a.id,
            )
        if (
            a.type == "amount"
            and col.min is not None
            and col.max is not None
            and col.min == col.max == 0
        ):
            plaus.append(0.0)
            add(
                "plausibility",
                "fail",
                f"{p.source_field} is zero in every sampled row",
                p.source_field,
                a.id,
            )
        if a.type == "amount" and (col.round_rate or 0) > 0.5:
            add(
                "plausibility",
                "info",
                f"{(col.round_rate or 0) * 100:.0f}% of {p.source_field} are round hundreds",
                p.source_field,
                a.id,
            )
    time_ok = freshness_score(prof.freshness_days)
    if prof.freshness_days is not None and prof.freshness_days > 31:
        add(
            "timeliness",
            "warn",
            f"newest record is {prof.freshness_days:.0f} days older than the reference date {as_of.isoformat()}",
        )
    elif prof.time_field is None:
        add(
            "timeliness", "info", "no time field was identified, so freshness could not be measured"
        )
    scores = {
        "completeness": _pct(sum(comp) / len(comp)) if comp else 50.0,
        "validity": _pct(sum(valid) / len(valid)) if valid else 50.0,
        "uniqueness": _pct(sum(uniq) / len(uniq)) if uniq else 50.0,
        "consistency": _pct(sum(cons) / len(cons)) if cons else 50.0,
        "timeliness": time_ok,
        "plausibility": _pct(sum(plaus) / len(plaus)) if plaus else 80.0,
    }
    overall = round(sum(scores.values()) / len(scores), 1)
    return DqObject(
        object=name, entity=entity.entity if entity else None, scores=scores, overall=overall,
        findings=find,
    )  # fmt: skip


def _unmapped_share(p: FieldProposal) -> float:
    return p.unmapped_share


def report(objs: list[DqObject], as_of: date) -> DqReport:
    return DqReport(objects=objs, as_of=as_of.isoformat())
