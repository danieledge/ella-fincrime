from __future__ import annotations

import operator
from dataclasses import dataclass
from typing import Annotated, Any, TypedDict

from ella_domain import AuditSink
from ella_llm import ChatModelPort
from ella_tools import ToolRuntime

from .prompts import PROMPT_VERSION
from .tokens import TokenVault


def merge(left: dict[str, Any] | None, right: dict[str, Any] | None) -> dict[str, Any]:
    return {**(left or {}), **(right or {})}


class TriageState(TypedDict, total=False):
    run_id: str
    alert_id: str
    alert: dict[str, Any]  # surrogate keys and window; no names, no narrative
    roles: Annotated[dict[str, str], merge]  # evidence role -> evidence id
    evidence_refs: Annotated[list[dict[str, Any]], operator.add]
    evidence_views: dict[str, dict[str, Any]]  # tokenised view of each item: what the model may see
    alert_view: dict[str, Any]
    coverage: dict[str, str]
    indicator_hits: list[dict[str, Any]]
    not_evaluated: list[str]
    claims: list[dict[str, Any]]
    proposed_disposition: str
    rounds: int  # model drafts so far
    repair_rounds: int  # loops back after a failed check
    feedback: list[dict[str, str]]
    needs_human: bool
    guard_events: Annotated[list[dict[str, Any]], operator.add]
    output: dict[str, Any]


@dataclass(frozen=True)
class TriageConfig:
    max_repair_rounds: int = 2
    prompt_version: str = PROMPT_VERSION
    # Set for a devil's-advocate pass: the disposition the model is asked to argue against. The pass
    # reads the same evidence, goes through the same citation checker and floor, and writes nothing.
    challenge_against: str | None = None


@dataclass
class TriageContext:
    """Per-run dependencies, passed as LangGraph runtime context. Never checkpointed as state."""

    tools: ToolRuntime
    model: ChatModelPort
    audit: AuditSink
    vault: TokenVault
    config: TriageConfig
