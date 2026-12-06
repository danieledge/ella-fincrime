"""Model admission: the harness, the signed report and the registry routing consults."""

from .cases import PromptPack, load_prompt_pack
from .harness import AdmissionAborted, HarnessConfig, build_cases, run_admission
from .reference import ReferenceModel
from .registry import AdmissionRegistry
from .report import AdmissionReport, sign_body, verify

__all__ = [
    "AdmissionAborted",
    "AdmissionRegistry",
    "AdmissionReport",
    "HarnessConfig",
    "PromptPack",
    "ReferenceModel",
    "build_cases",
    "load_prompt_pack",
    "run_admission",
    "sign_body",
    "verify",
]
