"""Adapter for the Anthropic Messages API, directly or through a gateway that speaks it.

Differences from the OpenAI shape that matter here:
  * system text is a top-level field, not a message
  * tool results are `tool_result` blocks inside a user message
  * there is no JSON mode. A JSON schema is enforced by offering one tool, `respond`, whose
    input schema is the schema, and forcing the model to call it; its input is the JSON
    answer. Plain `response_format="json"` adds an instruction to the system text instead.
  * `max_tokens` is required, and there is no `seed`
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator
from typing import Any

import httpx
from ella_connector_sdk.secretrefs import Secret, SecretResolver

from ._common import Endpoint, build_transport, make_tool_call, with_query
from .budget import Pricing
from .errors import ProviderError
from .http import DEFAULT_RETRY, DEFAULT_TIMEOUTS, RetryPolicy, Timeouts
from .port import ChatRequest, ChatResponse, StreamEvent, ToolCall

API_VERSION = "2023-06-01"
RESPOND_TOOL = "respond"
_JSON_NOTE = "Reply with one JSON object and nothing else."


class AnthropicChatModel:
    def __init__(
        self,
        model: str,
        *,
        base_url: str = "https://api.anthropic.com",
        api_key_ref: str | None = None,
        headers: dict[str, str] | None = None,
        aliases: dict[str, str] | None = None,
        query: dict[str, str] | None = None,
        send_temperature: bool = True,
        pricing: Pricing | None = None,
        timeouts: Timeouts = DEFAULT_TIMEOUTS,
        retry: RetryPolicy = DEFAULT_RETRY,
        resolver: SecretResolver | None = None,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        self._alias = model
        self.endpoint = Endpoint(base_url, api_key_ref, headers or {}, aliases or {}, query or {})
        self._send_temp = send_temperature
        self.pricing = pricing

        def auth(key: Secret | None) -> dict[str, str]:
            out = {"anthropic-version": API_VERSION}
            if key is not None:
                out["x-api-key"] = key.reveal()
            return out

        self._t = build_transport(
            self.endpoint,
            auth,
            resolver=resolver,
            client=client,
            timeouts=timeouts,
            retry=retry,
            sleep=sleep,
        )
        self._path = with_query("/v1/messages", self.endpoint.query)

    @property
    def model_id(self) -> str:
        return self._alias

    @property
    def host(self) -> str:
        return self._t.host

    def body(self, req: ChatRequest, *, stream: bool = False) -> dict[str, Any]:
        system = [m.content for m in req.messages if m.role == "system"]
        msgs: list[dict[str, Any]] = []
        for m in req.messages:
            if m.role == "system":
                continue
            if m.role == "tool":
                block = {"type": "tool_result", "tool_use_id": m.tool_call_id, "content": m.content}
                if msgs and msgs[-1]["role"] == "user" and isinstance(msgs[-1]["content"], list):
                    msgs[-1]["content"].append(block)
                else:
                    msgs.append({"role": "user", "content": [block]})
            elif m.role == "assistant" and m.tool_calls:
                blocks: list[dict[str, Any]] = (
                    [{"type": "text", "text": m.content}] if m.content else []
                )
                blocks += [
                    {"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments}
                    for c in m.tool_calls
                ]
                msgs.append({"role": "assistant", "content": blocks})
            else:
                msgs.append({"role": m.role, "content": m.content})
        tools = [
            {"name": t.name, "description": t.description, "input_schema": t.parameters}
            for t in req.tools
        ]
        choice: dict[str, Any] | None = None
        if req.tools:
            choice = (
                {"type": req.tool_choice} if req.tool_choice == "auto"
                else {"type": "none"} if req.tool_choice == "none"
                else {"type": "any"} if req.tool_choice == "required"
                else {"type": "tool", "name": req.tool_choice}
            )  # fmt: skip
        if req.json_schema is not None:
            tools.append({
                "name": RESPOND_TOOL,
                "description": "Give the final answer. The input is the answer.",
                "input_schema": req.json_schema,
            })  # fmt: skip
            choice = {"type": "tool", "name": RESPOND_TOOL} if not req.tools else {"type": "any"}
        elif req.response_format == "json" and not req.tools:
            system.append(_JSON_NOTE)
        body: dict[str, Any] = {
            "model": self.endpoint.wire_name(self._alias),
            "max_tokens": req.max_tokens,
            "messages": msgs,
        }
        if system:
            body["system"] = "\n\n".join(system)
        if self._send_temp:
            body["temperature"] = req.temperature
        if tools:
            body["tools"] = tools
        if choice:
            body["tool_choice"] = choice
        if stream:
            body["stream"] = True
        return body

    def _usage(self, u: dict[str, Any]) -> dict[str, int]:
        out = {
            "input_tokens": int(u.get("input_tokens", 0))
            + int(u.get("cache_read_input_tokens", 0))
            + int(u.get("cache_creation_input_tokens", 0)),
            "output_tokens": int(u.get("output_tokens", 0)),
        }
        if u.get("cache_read_input_tokens"):
            out["cached_input_tokens"] = int(u["cache_read_input_tokens"])
        return out

    def _assemble(
        self, blocks: list[dict[str, Any]], req: ChatRequest
    ) -> tuple[str, tuple[ToolCall, ...]]:
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        calls = [
            make_tool_call(b.get("id", ""), b.get("name", ""), b.get("input", {}))
            for b in blocks
            if b.get("type") == "tool_use"
        ]
        if req.json_schema is not None:
            for c in calls:
                if c.name == RESPOND_TOOL:
                    return json.dumps(c.arguments, sort_keys=True), tuple(
                        x for x in calls if x is not c
                    )
        return text, tuple(calls)

    def complete(self, request: ChatRequest) -> ChatResponse:
        started = time.monotonic()
        data, _, attempts = self._t.post_json(
            self._path, self.body(request), cancel=request.cancel, timeout_s=request.timeout_s
        )
        content, calls = self._assemble(list(data.get("content") or []), request)
        usage = self._usage(data.get("usage") or {})
        return ChatResponse(
            content=content, model_id=self._alias, usage=usage, tool_calls=calls,
            finish_reason=str(data.get("stop_reason") or ""),
            provider_model=str(data.get("model") or ""),
            provider_request_id=str(data.get("id") or ""),
            latency_ms=int((time.monotonic() - started) * 1000),
            cost_usd=self.pricing.cost(usage) if self.pricing else None,
            attempts=attempts,
        )  # fmt: skip

    def stream(self, request: ChatRequest) -> Iterator[StreamEvent]:
        started = time.monotonic()
        blocks: dict[int, dict[str, Any]] = {}
        usage_in: dict[str, Any] = {}
        usage_out = 0
        stop, model, rid = "", "", ""
        for event, data in self._t.post_stream(
            self._path,
            self.body(request, stream=True),
            cancel=request.cancel,
            timeout_s=request.timeout_s,
        ):
            try:
                d = json.loads(data)
            except ValueError:
                raise ProviderError("provider sent a stream chunk that is not JSON") from None
            kind = d.get("type") or event
            if kind == "error":
                raise ProviderError("provider reported an error in the stream")
            if kind == "message_start":
                m = d.get("message", {})
                model, rid, usage_in = m.get("model", ""), m.get("id", ""), m.get("usage", {}) or {}
            elif kind == "content_block_start":
                b = dict(d.get("content_block", {}))
                b.setdefault("text", "")
                b["_json"] = ""
                blocks[d.get("index", 0)] = b
                if b.get("type") == "tool_use":
                    yield StreamEvent("tool_call_start", tool_name=b.get("name", ""))
            elif kind == "content_block_delta":
                b = blocks.setdefault(d.get("index", 0), {"type": "text", "text": "", "_json": ""})
                delta = d.get("delta", {})
                if delta.get("type") == "text_delta":
                    b["text"] += delta.get("text", "")
                    yield StreamEvent("text", delta.get("text", ""))
                elif delta.get("type") == "input_json_delta":
                    b["_json"] += delta.get("partial_json", "")
            elif kind == "message_delta":
                stop = (d.get("delta") or {}).get("stop_reason") or stop
                usage_out = int((d.get("usage") or {}).get("output_tokens", usage_out))
        final: list[dict[str, Any]] = []
        for _, b in sorted(blocks.items()):
            if b.get("type") == "tool_use":
                final.append(
                    {"type": "tool_use", "id": b.get("id", ""), "name": b.get("name", ""),
                     "input": b["_json"] or {}}
                )  # fmt: skip
            else:
                final.append({"type": "text", "text": b.get("text", "")})
        content, calls = self._assemble(final, request)
        usage = self._usage({**usage_in, "output_tokens": usage_out})
        yield StreamEvent(
            "done",
            response=ChatResponse(
                content=content, model_id=self._alias, usage=usage, tool_calls=calls,
                finish_reason=stop, provider_model=model, provider_request_id=rid,
                latency_ms=int((time.monotonic() - started) * 1000),
                cost_usd=self.pricing.cost(usage) if self.pricing else None,
            ),
        )  # fmt: skip
