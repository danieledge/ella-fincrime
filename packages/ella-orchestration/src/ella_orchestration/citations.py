"""Citation checker: stages A and B of the design (structural and value checks, no model).

A claim passes only if every cited evidence id is real, belongs to this run and still
matches its hash; every token in its text appears in what it cites; every number in its
text is backed by a derivation that matches a deterministic indicator metric; and an
inference claim rests on premises that all passed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ella_domain import Claim, ClaimKind, EvidenceStore, IndicatorHit, Verification, canonical_json

from .tokens import TOKEN_SHAPE

_ISO_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
TOL = 0.005


@dataclass
class CheckOutcome:
    claims: list[Claim]
    failures: list[dict[str, str]]  # {"claim_id", "reason"}


def _numbers(d: Any) -> list[float]:
    out: list[float] = []
    if isinstance(d, bool):
        return out
    if isinstance(d, int | float):
        out.append(float(d))
    elif isinstance(d, dict):
        for v in d.values():
            out += _numbers(v)
    elif isinstance(d, list):
        for v in d:
            out += _numbers(v)
    return out


def _text_numbers(text: str) -> list[float]:
    stripped = TOKEN_SHAPE.sub(" ", _ISO_DATE.sub(" ", text))
    return [float(x) for x in _NUMBER.findall(stripped)]


def check_claims(
    claims: list[Claim],
    *,
    run_id: str,
    ledger: EvidenceStore,
    run_evidence: set[str],
    views: dict[str, dict[str, Any]],
    hits: list[IndicatorHit],
) -> CheckOutcome:
    by_ind = {h.indicator_id: h for h in hits}
    failures: list[dict[str, str]] = []
    seen: set[str] = set()

    def fail(c: Claim, reason: str) -> None:
        c.verification = Verification.UNSUPPORTED
        c.reason = reason
        failures.append({"claim_id": c.id, "reason": reason})

    if not claims:
        failures.append({"claim_id": "-", "reason": "draft contained no claims"})

    for c in claims:
        c.verification = Verification.PENDING
        c.reason = ""
        if c.id in seen:
            fail(c, "duplicate claim id")
            continue
        seen.add(c.id)
        # Stage A
        if not c.evidence_ids:
            fail(c, "no evidence ids")
            continue
        bad = [e for e in c.evidence_ids if e not in run_evidence or not _valid(ledger, e, run_id)]
        if bad:
            fail(c, f"invalid evidence id {bad[0]}")
            continue
        haystack = " ".join(canonical_json(views[e]) for e in c.evidence_ids if e in views)
        missing_tok = [t for t in TOKEN_SHAPE.findall(c.text) if t not in haystack]
        if missing_tok:
            fail(c, f"token {missing_tok[0]} not found in cited evidence")
            continue
        # Stage B
        nums = _text_numbers(c.text)
        if c.kind == ClaimKind.QUANTITATIVE and c.derivation is None:
            fail(c, "quantitative claim has no derivation")
            continue
        if c.derivation is not None:
            hit = by_ind.get(str(c.derivation.get("indicator_id")))
            if hit is None:
                fail(c, "derivation names an indicator that did not fire")
                continue
            metric = c.derivation.get("metric")
            val = c.derivation.get("value")
            if (
                metric not in hit.metrics
                or not isinstance(val, int | float)
                or abs(float(val) - float(hit.metrics[metric])) > TOL
            ):
                fail(c, "derivation value does not match the indicator metric")
                continue
            if not set(hit.evidence_ids) <= set(c.evidence_ids):
                fail(c, "claim does not cite the evidence the indicator used")
                continue
            if c.polarity.value != hit.polarity:
                fail(c, "polarity differs from the indicator's")
                continue
            allowed = _numbers(hit.metrics)
            stray = [n for n in nums if not any(abs(n - a) <= TOL for a in allowed)]
            if stray:
                fail(c, f"number {stray[0]:g} is not in the indicator metrics")
                continue
        elif nums:
            fail(c, "numbers in text without a derivation")
            continue
        if c.kind != ClaimKind.INFERENCE:
            c.verification = Verification.VERIFIED

    # Inference claims last: every premise must itself be verified.
    verified = {c.id for c in claims if c.verification == Verification.VERIFIED}
    for c in claims:
        if c.kind != ClaimKind.INFERENCE or c.verification == Verification.UNSUPPORTED:
            continue
        if not c.premise_claim_ids:
            fail(c, "inference claim has no premises")
        elif not set(c.premise_claim_ids) <= verified or c.id in c.premise_claim_ids:
            fail(c, "a premise is missing or not verified")
        else:
            c.verification = Verification.VERIFIED
    return CheckOutcome(claims, failures)


def _valid(ledger: EvidenceStore, evidence_id: str, run_id: str) -> bool:
    item = ledger.get(evidence_id)
    return item is not None and item.run_id == run_id and ledger.verify(evidence_id)
