"""Claims: the typed, cited statements a recommendation is built from."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any


class ClaimKind(StrEnum):
    QUANTITATIVE = "quantitative"
    EXISTENCE = "existence"
    TEMPORAL = "temporal"
    INFERENCE = "inference"


class Polarity(StrEnum):
    SUPPORTS_SUSPICION = "supports_suspicion"
    MITIGATES = "mitigates"
    NEUTRAL = "neutral"


class Verification(StrEnum):
    PENDING = "pending"
    VERIFIED = "verified"
    UNSUPPORTED = "unsupported"
    REMOVED = "removed"


@dataclass
class Claim:
    id: str
    text: str
    kind: ClaimKind
    evidence_ids: list[str]
    polarity: Polarity = Polarity.NEUTRAL
    material: bool = False
    premise_claim_ids: list[str] = field(default_factory=list)
    # quantitative claims: {"indicator_id": str, "metric": str, "value": number}
    derivation: dict[str, Any] | None = None
    verification: Verification = Verification.PENDING
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["kind"] = self.kind.value
        d["polarity"] = self.polarity.value
        d["verification"] = self.verification.value
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Claim:
        """Strict parse of model output. Raises ValueError or KeyError on anything off-schema."""
        extra = set(d) - {
            "id",
            "text",
            "kind",
            "evidence_ids",
            "polarity",
            "material",
            "premise_claim_ids",
            "derivation",
        }
        if extra:
            raise ValueError(f"unexpected claim keys: {sorted(extra)}")
        eids = d.get("evidence_ids", [])
        pids = d.get("premise_claim_ids", [])
        if not isinstance(eids, list) or not all(isinstance(x, str) for x in eids):
            raise ValueError("evidence_ids must be a list of strings")
        if not isinstance(pids, list) or not all(isinstance(x, str) for x in pids):
            raise ValueError("premise_claim_ids must be a list of strings")
        deriv = d.get("derivation")
        if deriv is not None and not isinstance(deriv, dict):
            raise ValueError("derivation must be an object")
        if not isinstance(d["id"], str) or not isinstance(d["text"], str):
            raise ValueError("id and text must be strings")
        return cls(
            id=d["id"],
            text=d["text"],
            kind=ClaimKind(d["kind"]),
            evidence_ids=list(eids),
            polarity=Polarity(d.get("polarity", "neutral")),
            material=bool(d.get("material", False)),
            premise_claim_ids=list(pids),
            derivation=deriv,
        )
