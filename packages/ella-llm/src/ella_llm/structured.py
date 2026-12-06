"""Structured output with validation and one repair retry.

The adapter asks the provider for JSON that fits a schema, using whatever the endpoint
supports. The answer is then checked here anyway, because "valid JSON" from a provider is a
claim and a small model can return a wrong shape. If it does not validate, the model gets one
chance to fix it with the validator's message; after that this raises. There is no further
loop (docs/privacy-llm-boundary.md 4.6, item 4).

`semantic` is an optional extra check run on parsed, schema-valid data (for example that
every token and evidence id in the answer exists). Its messages go into the same repair.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from jsonschema import Draft202012Validator

from .errors import StructuredOutputError
from .port import ChatMessage, ChatModelPort, ChatRequest, ChatResponse

_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL)


@dataclass(frozen=True)
class StructuredResult:
    data: Any
    response: ChatResponse  # usage and cost summed over both attempts
    repaired: bool
    attempts: int


def parse_json(text: str) -> Any:
    m = _FENCE.match(text)
    return json.loads(m.group(1) if m else text)


def problems(data: Any, schema: dict[str, Any]) -> list[str]:
    v = Draft202012Validator(schema)
    out = []
    for e in sorted(v.iter_errors(data), key=lambda e: list(e.absolute_path))[:5]:
        where = "/".join(str(p) for p in e.absolute_path) or "(root)"
        out.append(f"{where}: {e.message[:160]}")
    return out


def _sum(a: ChatResponse, b: ChatResponse) -> ChatResponse:
    usage = {k: a.usage.get(k, 0) + b.usage.get(k, 0) for k in {*a.usage, *b.usage}}
    cost = None if a.cost_usd is None or b.cost_usd is None else a.cost_usd + b.cost_usd
    return replace(b, usage=usage, cost_usd=cost, latency_ms=a.latency_ms + b.latency_ms)


def generate_structured(
    model: ChatModelPort,
    request: ChatRequest,
    schema: dict[str, Any],
    *,
    semantic: Callable[[Any], list[str]] | None = None,
    schema_name: str = "response",
) -> StructuredResult:
    req = replace(request, json_schema=schema, schema_name=schema_name, response_format="json")
    first = model.complete(req)
    issues, data = _check(first.content, schema, semantic)
    if not issues:
        return StructuredResult(data, first, False, 1)
    fix = (
        "Your reply did not match the required format:\n- "
        + "\n- ".join(issues)
        + "\nReply again with only the corrected JSON object."
    )
    retry = replace(
        req,
        messages=(*req.messages, ChatMessage("assistant", first.content), ChatMessage("user", fix)),
    )
    second = model.complete(retry)
    issues2, data2 = _check(second.content, schema, semantic)
    total = _sum(first, second)
    if issues2:
        raise StructuredOutputError(
            "the model's reply did not match the schema after one repair: " + "; ".join(issues2),
            raw=second.content,
        )
    return StructuredResult(data2, total, True, 2)


def _check(
    text: str, schema: dict[str, Any], semantic: Callable[[Any], list[str]] | None
) -> tuple[list[str], Any]:
    try:
        data = parse_json(text)
    except ValueError:
        return ["the reply is not valid JSON"], None
    issues = problems(data, schema)
    if not issues and semantic is not None:
        issues = semantic(data)
    return issues, data
