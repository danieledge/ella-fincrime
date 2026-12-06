from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal, TypedDict

from ella_concepts import Actor, ConceptRegistry
from ella_domain import AuditSink
from ella_llm import ChatModelPort
from ella_tools import ToolRuntime
from ella_tools.query import HandleStore, PersistentTokenVault, SemanticModel
from pydantic import BaseModel, ConfigDict, Field

from .ask_prompts import ASK_PROMPT_VERSION

GRAPH_VERSION = "ask-graph/0.1.0"


class AskState(TypedDict, total=False):
    run_id: str
    question: str
    as_of: str
    allow_assumptions: bool
    previous: dict[str, Any] | None
    responses: list[dict[str, Any]]
    carry: dict[str, Any]
    understood: dict[str, Any]
    kind: str
    pins: dict[str, list[Any]]  # concept id -> [scope, version]
    assumed: list[str]  # concept ids chosen on an assumption
    notes: list[str]
    pending: dict[str, Any] | None
    queries: list[dict[str, Any]]
    plans: list[dict[str, Any]]
    handles: list[dict[str, Any]]
    summaries: list[dict[str, Any]]
    assumption: bool
    views: list[dict[str, Any]]
    answer: dict[str, Any]
    feedback: list[str]
    repair_rounds: int
    teach: dict[str, Any] | None
    status: str
    message: str
    output: dict[str, Any]


@dataclass(frozen=True)
class AskConfig:
    prompt_version: str = ASK_PROMPT_VERSION
    max_repair_rounds: int = 1
    max_queries: int = 3


Emit = Callable[[str, dict[str, Any]], None]


@dataclass
class AskContext:
    tools: ToolRuntime
    model: ChatModelPort
    audit: AuditSink
    vault: PersistentTokenVault
    registry: ConceptRegistry
    handles: HandleStore
    semantic: SemanticModel
    actor: Actor
    engine: str = "sql-warehouse"
    config: AskConfig = field(default_factory=AskConfig)
    emit: Emit = lambda _kind, _data: None
    events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)


# ---- what the model returns for each task ---------------------------------------------------
class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TermRef(_M):
    text: str = Field(min_length=1, max_length=120)
    entity: str | None = None


class TeachDraft(_M):
    id: str
    label: str
    synonyms: list[str] = Field(default_factory=list)
    entity: str
    expr: dict[str, Any]
    description: str = ""


class Understood(_M):
    kind: Literal["data_question", "follow_up", "concept_teaching", "unsupported"]
    terms: list[TermRef] = Field(default_factory=list, max_length=8)
    refers_to: str | None = None
    teach: TeachDraft | None = None
    reason: str = ""


class ViewsOut(_M):
    views: list[dict[str, Any]] = Field(default_factory=list, max_length=8)


class AnswerOut(_M):
    text: str = Field(min_length=1, max_length=4000)
