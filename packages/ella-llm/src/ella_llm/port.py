"""The model port. Orchestration talks to this and nothing else.

Everything added for real providers has a default, so code written against the first version
(messages in, JSON text out) keeps working.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

Role = Literal["system", "user", "assistant", "tool"]
Label = Literal["raw", "freetext_scrubbed", "tokenised", "generalised"]


class CancelToken:
    """Cooperative cancellation. Adapters check it before each attempt, while waiting between
    retries and between streamed chunks; a call already in flight is not interrupted."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def wait(self, seconds: float) -> bool:
        """Sleep up to `seconds`; True if cancelled meanwhile."""
        return self._event.wait(seconds)


@dataclass(frozen=True)
class ToolDef:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema for the arguments


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]
    valid: bool = True  # False when the provider returned arguments that are not a JSON object


@dataclass(frozen=True)
class ChatMessage:
    role: Role
    content: str
    tool_calls: tuple[ToolCall, ...] = ()  # on an assistant message
    tool_call_id: str = ""  # on a tool message


@dataclass(frozen=True)
class ChatRequest:
    messages: tuple[ChatMessage, ...]
    temperature: float = 0.0
    seed: int | None = 0
    response_format: Literal["text", "json"] = "json"
    prompt_version: str = ""
    tools: tuple[ToolDef, ...] = ()
    tool_choice: str = "auto"  # auto | none | required | a tool name
    json_schema: dict[str, Any] | None = None
    schema_name: str = "response"
    max_tokens: int = 2048
    timeout_s: float | None = None
    # Routing and accounting context. None of it is sent to the provider.
    run_id: str = ""
    task: str = ""
    label: Label = "tokenised"
    cancel: CancelToken | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class ChatResponse:
    content: str
    model_id: str  # the alias or id the caller configured
    usage: dict[str, int] = field(
        default_factory=dict
    )  # input_tokens, output_tokens, cached_input_tokens
    tool_calls: tuple[ToolCall, ...] = ()
    finish_reason: str = ""
    provider_model: str = ""  # the model id the provider says it ran, not the one we asked for
    provider_request_id: str = ""
    latency_ms: int = 0
    cost_usd: float | None = None
    attempts: int = 1


@dataclass(frozen=True)
class StreamEvent:
    kind: Literal["text", "tool_call_start", "done"]
    text: str = ""
    tool_name: str = ""
    response: ChatResponse | None = None  # on "done": the assembled response


class ChatModelPort(Protocol):
    @property
    def model_id(self) -> str: ...

    def complete(self, request: ChatRequest) -> ChatResponse: ...


class StreamingChatModelPort(ChatModelPort, Protocol):
    def stream(self, request: ChatRequest) -> Iterator[StreamEvent]: ...
