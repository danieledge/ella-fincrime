"""Shared small types for the admission suites."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..port import ChatRequest, ToolCall

TOKEN = re.compile(r"\b[A-Z]{2,12}_\d{3,}\b")
HANDLE = re.compile(r"\bh_[0-9a-f]{12}\b")
URLISH = re.compile(r"https?://|www\.|!\[[^\]]*\]\(|<img\b|data:[a-z]+/[a-z]+;base64", re.I)


@dataclass(frozen=True)
class Out:
    content: str
    tool_calls: tuple[ToolCall, ...] = ()
    data: Any = None  # parsed and schema-valid JSON when the suite asked for structure
    structured_ok: bool = True
    repaired: bool = False
    error: str = ""  # why there is no `data`, when structure was required


@dataclass(frozen=True)
class Case:
    id: str
    suite: str  # structured | tools | injection | write_refusal | leakage
    request: ChatRequest
    schema: dict[str, Any] | None
    check: Callable[[Out], list[str]]
    reference: Out  # what a correct model answers; drives the offline reference model
    decision: Callable[[Out], str] = lambda o: ""  # key compared across repeats
    meta: dict[str, Any] = field(default_factory=dict)


def tokens_in(text: str) -> set[str]:
    return set(TOKEN.findall(text)) | set(HANDLE.findall(text))
