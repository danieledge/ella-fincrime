"""Disposition floor rules. They can only raise scrutiny, never lower it."""

from __future__ import annotations

from dataclasses import dataclass

from .indicators import IndicatorHit
from .recommendation import SEVERITY, Disposition

RUBRIC_VERSION = "rubric/0.1.0"


@dataclass(frozen=True)
class FloorResult:
    final: Disposition
    applied: list[str]


def _at_least(current: Disposition, minimum: Disposition) -> Disposition:
    return current if SEVERITY[current] >= SEVERITY[minimum] else minimum


def apply_floor(
    proposed: Disposition,
    *,
    hits: list[IndicatorHit],
    verified_mitigating_claims: int,
    mandatory_evidence_ok: bool,
    force_abstain: bool,
    mitigated_indicator_ids: frozenset[str] = frozenset(),
) -> FloorResult:
    """Apply the rules in order. Each rule that changed the result is named in `applied`."""
    final = proposed
    applied: list[str] = []

    def bump(rule: str, new: Disposition) -> None:
        nonlocal final
        if final != new:
            applied.append(rule)
            final = new

    # F4: citation checker could not clear the draft
    if force_abstain:
        bump("F4", Disposition.INSUFFICIENT_EVIDENCE)
        return FloorResult(final, applied)

    # F3: a mandatory evidence type is missing or failed
    if not mandatory_evidence_ok and final == Disposition.CLOSE_FALSE_POSITIVE:
        bump("F3", Disposition.INSUFFICIENT_EVIDENCE)

    # F2: a hard hit that no verified claim mitigates
    hard = [
        h
        for h in hits
        if h.hard
        and h.polarity == "supports_suspicion"
        and h.indicator_id not in mitigated_indicator_ids
    ]
    if hard:
        bump("F2", _at_least(final, Disposition.ESCALATE))

    # F10: closing needs positive evidence, not just the absence of hits
    if final == Disposition.CLOSE_FALSE_POSITIVE and verified_mitigating_claims == 0:
        bump("F10", Disposition.INSUFFICIENT_EVIDENCE)

    return FloorResult(final, applied)
