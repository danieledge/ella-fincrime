"""Use cases as configuration over the exploration loop (see README.md in this folder)."""

from __future__ import annotations

from dataclasses import dataclass, fields
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from ..config import ALL_TOOLS, Budgets, ExploreConfig

_KEYS = {"id", "title", "question", "tools", "require_findings", "budgets", "instructions"}


@dataclass(frozen=True)
class UseCase:
    id: str
    title: str
    question: str
    tools: frozenset[str]
    require_findings: bool = False
    budgets: tuple[tuple[str, float], ...] = ()
    instructions: str = ""

    def config(self, **budget_overrides: Any) -> ExploreConfig:
        b = Budgets(**{**dict(self.budgets), "max_subtasks": 0, **budget_overrides})
        return ExploreConfig(
            budgets=b,
            require_findings=self.require_findings,
            instructions=self.instructions.strip(),
        )


def parse_use_case(raw: Any) -> UseCase:
    if not isinstance(raw, dict) or set(raw) - _KEYS:
        raise ValueError(f"a use case has only the keys {sorted(_KEYS)}")
    tools = frozenset(raw.get("tools") or ())
    if not tools or tools - ALL_TOOLS:
        raise ValueError("tools is a non-empty list of exploration tools")
    budgets = raw.get("budgets") or {}
    if set(budgets) - {f.name for f in fields(Budgets)}:
        raise ValueError("unknown budget")
    return UseCase(
        str(raw["id"]),
        str(raw["title"]),
        str(raw["question"]),
        tools,
        bool(raw.get("require_findings", False)),
        tuple(sorted(budgets.items())),
        str(raw.get("instructions") or ""),
    )


@lru_cache(maxsize=1)
def use_cases() -> dict[str, UseCase]:
    out = {}
    for path in sorted(Path(__file__).parent.glob("*.yaml")):
        u = parse_use_case(yaml.safe_load(path.read_text(encoding="utf-8")))
        if u.id != path.stem:
            raise ValueError(f"{path.name}: id does not match the file name")
        out[u.id] = u
    return out
