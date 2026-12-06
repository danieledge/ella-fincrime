"""Adapter for OpenAI-compatible chat completion endpoints.

One adapter covers OpenAI, Azure OpenAI (set `Endpoint.query` and `auth_header="api-key"`),
most LLM gateways, vLLM, llama.cpp's server and Ollama's `/v1` API. Differences between
them are configuration, not code:

  structured_mode   "json_schema"  response_format {type: json_schema}, for endpoints that enforce it
                    "json_object"  JSON mode only; the schema goes into the prompt and is checked after
                    "prompt"       no response_format at all
  max_tokens_param  "max_tokens" or "max_completion_tokens"
  auth_header       "authorization" (Bearer) or "api-key"
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator
from typing import Any, Literal

import httpx
from ella_connector_sdk.secretrefs import Secret, SecretResolver

from ._common import Endpoint, build_transport, make_tool_call, with_query
from .budget import Pricing
from .errors import ProviderError
from .http import DEFAULT_RETRY, DEFAULT_TIMEOUTS, RetryPolicy, Timeouts
from .port import ChatMessage, ChatRequest, ChatResponse, StreamEvent, ToolCall


class OpenAICompatibleChatModel:
    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        api_key_ref: str | None = None,
        headers: dict[str, str] | None = None,
        aliases: dict[str, str] | None = None,
        query: dict[str, str] | None = None,
        structured_mode: Literal["json_schema", "json_object", "prompt"] = "json_schema",
        max_tokens_param: str = "max_tokens",
        auth_header: Literal["authorization", "api-key"] = "authorization",
        pricing: Pricing | None = None,
        timeouts: Timeouts = DEFAULT_TIMEOUTS,
        retry: RetryPolicy = DEFAULT_RETRY,
        resolver: SecretResolver | None = None,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        self._alias = model
        self.endpoint = Endpoint(base_url, api_key_ref, headers or {}, aliases or {}, query or {})
        self._mode = structured_mode
        self._max_param = max_tokens_param
        self.pricing = pricing

        def auth(key: Secret | None) -> dict[str, str]:
            if key is None:
                return {}
            return (
                {"api-key": key.reveal()}
                if auth_header == "api-key"
                else {"authorization": f"Bearer {key.reveal()}"}
            )

        self._t = build_transport(
            self.endpoint,
            auth,
            resolver=resolver,
            client=client,
            timeouts=timeouts,
            retry=retry,
            sleep=sleep,
        )
        self._path = with_query("/chat/completions", self.endpoint.query)

    @property
    def model_id(self) -> str:
        return self._alias

    @property
    def host(self) -> str:
        return self._t.host

    # ---- request ----------------------------------------------------------------------------
    def _messages(self, req: ChatRequest) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for m in req.messages:
            if m.role == "tool":
                out.append({"role": "tool", "tool_call_id": m.tool_call_id, "content": m.content})
            elif m.role == "assistant" and m.tool_calls:
                out.append({
                    "role": "assistant", "content": m.content or None,
                    "tool_calls": [
                        {"id": c.id, "type": "function",
                         "function": {"name": c.name, "arguments": json.dumps(c.arguments)}}
                        for c in m.tool_calls
                    ],
                })  # fmt: skip
            else:
                out.append({"role": m.role, "content": m.content})
        return out

    def body(self, req: ChatRequest, *, stream: bool = False) -> dict[str, Any]:
        msgs = self._messages(req)
        body: dict[str, Any] = {
            "model": self.endpoint.wire_name(self._alias),
            "messages": msgs,
            "temperature": req.temperature,
            self._max_param: req.max_tokens,
        }
        if req.seed is not None:
            body["seed"] = req.seed
        if req.tools:
            body["tools"] = [
                {"type": "function",
                 "function": {"name": t.name, "description": t.description, "parameters": t.parameters}}
                for t in req.tools
            ]  # fmt: skip
            body["tool_choice"] = (
                req.tool_choice if req.tool_choice in ("auto", "none", "required")
                else {"type": "function", "function": {"name": req.tool_choice}}
            )  # fmt: skip
        if req.json_schema is not None:
            if self._mode == "json_schema":
                body["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {
                        "name": req.schema_name,
                        "schema": req.json_schema,
                        "strict": False,
                    },
                }
            else:
                if self._mode == "json_object":
                    body["response_format"] = {"type": "json_object"}
                note = "Reply with one JSON object that matches this JSON Schema:\n" + json.dumps(
                    req.json_schema
                )
                msgs.insert(0, {"role": "system", "content": note})
        elif req.response_format == "json" and self._mode != "prompt" and not req.tools:
            body["response_format"] = {"type": "json_object"}
        if stream:
            body["stream"] = True
            body["stream_options"] = {"include_usage": True}
        return body

    # ---- response ---------------------------------------------------------------------------
    def _parse(self, data: dict[str, Any], started: float, attempts: int) -> ChatResponse:
        try:
            choice = data["choices"][0]
            msg = choice["message"]
        except (KeyError, IndexError, TypeError):
            raise ProviderError("provider response has no choices") from None
        calls = tuple(
            make_tool_call(
                c.get("id", ""),
                c.get("function", {}).get("name", ""),
                c.get("function", {}).get("arguments"),
            )
            for c in (msg.get("tool_calls") or [])
        )
        usage = self._usage(data.get("usage") or {})
        return ChatResponse(
            content=msg.get("content") or "",
            model_id=self._alias,
            usage=usage,
            tool_calls=calls,
            finish_reason=str(choice.get("finish_reason") or ""),
            provider_model=str(data.get("model") or ""),
            provider_request_id=str(data.get("id") or ""),
            latency_ms=int((time.monotonic() - started) * 1000),
            cost_usd=self.pricing.cost(usage) if self.pricing else None,
            attempts=attempts,
        )

    @staticmethod
    def _usage(u: dict[str, Any]) -> dict[str, int]:
        out = {
            "input_tokens": int(u.get("prompt_tokens", 0)),
            "output_tokens": int(u.get("completion_tokens", 0)),
        }
        cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens")
        if cached:
            out["cached_input_tokens"] = int(cached)
        return out

    def complete(self, request: ChatRequest) -> ChatResponse:
        started = time.monotonic()
        data, _, attempts = self._t.post_json(
            self._path, self.body(request), cancel=request.cancel, timeout_s=request.timeout_s
        )
        return self._parse(data, started, attempts)

    def stream(self, request: ChatRequest) -> Iterator[StreamEvent]:
        started = time.monotonic()
        text: list[str] = []
        calls: dict[int, dict[str, Any]] = {}
        finish, model, rid = "", "", ""
        usage: dict[str, int] = {}
        for _, data in self._t.post_stream(
            self._path,
            self.body(request, stream=True),
            cancel=request.cancel,
            timeout_s=request.timeout_s,
        ):
            if data == "[DONE]":
                break
            try:
                chunk = json.loads(data)
            except ValueError:
                raise ProviderError("provider sent a stream chunk that is not JSON") from None
            if "error" in chunk:
                raise ProviderError("provider reported an error in the stream")
            model, rid = chunk.get("model") or model, chunk.get("id") or rid
            if chunk.get("usage"):
                usage = self._usage(chunk["usage"])
            for ch in chunk.get("choices") or []:
                delta = ch.get("delta") or {}
                if delta.get("content"):
                    text.append(delta["content"])
                    yield StreamEvent("text", delta["content"])
                for tc in delta.get("tool_calls") or []:
                    slot = calls.setdefault(tc.get("index", 0), {"id": "", "name": "", "args": ""})
                    fn = tc.get("function") or {}
                    if tc.get("id"):
                        slot["id"] = tc["id"]
                    if fn.get("name") and not slot["name"]:
                        slot["name"] = fn["name"]
                        yield StreamEvent("tool_call_start", tool_name=slot["name"])
                    slot["args"] += fn.get("arguments") or ""
                if ch.get("finish_reason"):
                    finish = ch["finish_reason"]
        tool_calls: tuple[ToolCall, ...] = tuple(
            make_tool_call(c["id"], c["name"], c["args"]) for _, c in sorted(calls.items())
        )
        yield StreamEvent(
            "done",
            response=ChatResponse(
                content="".join(text), model_id=self._alias, usage=usage, tool_calls=tool_calls,
                finish_reason=finish, provider_model=model, provider_request_id=rid,
                latency_ms=int((time.monotonic() - started) * 1000),
                cost_usd=self.pricing.cost(usage) if self.pricing else None,
            ),
        )  # fmt: skip


_ = ChatMessage  # re-exported for adapters' callers
