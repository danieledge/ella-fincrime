"""The model port. Orchestration talks to this and nothing else."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Protocol


@dataclass(frozen=True)
class ChatMessage:
    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True)
class ChatRequest:
    messages: tuple[ChatMessage, ...]
    temperature: float = 0.0
    seed: int | None = 0
    response_format: Literal["text", "json"] = "json"
    prompt_version: str = ""


@dataclass(frozen=True)
class ChatResponse:
    content: str
    model_id: str
    usage: dict[str, int] = field(default_factory=dict)


class ChatModelPort(Protocol):
    @property
    def model_id(self) -> str: ...

    def complete(self, request: ChatRequest) -> ChatResponse: ...
