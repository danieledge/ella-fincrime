"""Domain types for ELLA. Standard library only; no framework imports."""

from .audit import AuditSink, MemoryAudit
from .claims import Claim, ClaimKind, Polarity, Verification
from .evidence import EvidenceItem, EvidenceRef, EvidenceStore, make_evidence_id
from .hashing import canonical_json, hash_json, sha256_hex
from .indicators import IndicatorHit, IndicatorInput, IndicatorResult
from .recommendation import SEVERITY, Disposition, Recommendation, VersionPins
from .rubric import RUBRIC_VERSION, FloorResult, apply_floor

__all__ = [
    "RUBRIC_VERSION",
    "SEVERITY",
    "AuditSink",
    "Claim",
    "ClaimKind",
    "Disposition",
    "EvidenceItem",
    "EvidenceRef",
    "EvidenceStore",
    "FloorResult",
    "IndicatorHit",
    "IndicatorInput",
    "IndicatorResult",
    "MemoryAudit",
    "Polarity",
    "Recommendation",
    "Verification",
    "VersionPins",
    "apply_floor",
    "canonical_json",
    "hash_json",
    "make_evidence_id",
    "sha256_hex",
]
