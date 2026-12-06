"""Sample concepts shipped with the synthetic world."""

from __future__ import annotations

from pathlib import Path

from ..model import ConceptDef, concept_from_yaml

_DIR = Path(__file__).parent


def load_seed(name: str) -> ConceptDef:
    return concept_from_yaml((_DIR / f"{name}.yaml").read_text(encoding="utf-8"))
