"""Dispositions, version pins and the recommendation record."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any


class Disposition(StrEnum):
    CLOSE_FALSE_POSITIVE = "CLOSE_FALSE_POSITIVE"
    REQUEST_INFORMATION = "REQUEST_INFORMATION"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    ESCALATE = "ESCALATE"
    SAR_CONSIDERATION = "SAR_CONSIDERATION"


# Ordering used for "minimum" rules. Higher means more scrutiny.
SEVERITY: dict[Disposition, int] = {
    Disposition.CLOSE_FALSE_POSITIVE: 0,
    Disposition.REQUEST_INFORMATION: 1,
    Disposition.INSUFFICIENT_EVIDENCE: 2,
    Disposition.ESCALATE: 3,
    Disposition.SAR_CONSIDERATION: 4,
}


@dataclass(frozen=True)
class VersionPins:
    model_id: str
    prompt_version: str
    rubric_version: str
    indicator_pack_version: str
    graph_version: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Recommendation:
    disposition: Disposition
    proposed_disposition: Disposition
    floor_applied: list[str]
    rationale_claim_ids: list[str]
    mitigating_claim_ids: list[str]
    indicator_hit_ids: list[str]
    gaps: list[str]
    limitations: list[str]
    pins: VersionPins
    evidence_manifest_hash: str
    needs_human: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "disposition": self.disposition.value,
            "proposed_disposition": self.proposed_disposition.value,
            "floor_applied": list(self.floor_applied),
            "rationale_claim_ids": list(self.rationale_claim_ids),
            "mitigating_claim_ids": list(self.mitigating_claim_ids),
            "indicator_hit_ids": list(self.indicator_hit_ids),
            "gaps": list(self.gaps),
            "limitations": list(self.limitations),
            "pins": self.pins.to_dict(),
            "evidence_manifest_hash": self.evidence_manifest_hash,
            "needs_human": self.needs_human,
        }
