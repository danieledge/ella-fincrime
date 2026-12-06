"""A scripted fake provider server, for tests and offline runs. No socket, no network.

`ScriptedServer` is an `httpx.MockTransport` that speaks the wire format of the OpenAI chat
completions API or the Anthropic Messages API, including server-sent-event streaming. A
responder function sees each parsed request body and its headers and returns a `Reply` (or an
`HttpFault` for an error status). The adapters under test run unchanged over it.

Every request is kept in `.requests` (body, headers) so tests can assert on what went on the
wire, including that no credential appears in a body.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx


@dataclass
class Reply:
    text: str = ""
    tool_calls: list[tuple[str, str, dict[str, Any] | str]] = field(
        default_factory=list
    )  # (id, name, args)
    model: str = "scripted-model-2026-12"
    usage: tuple[int, int] = (10, 5)  # input, output tokens
    finish: str = "stop"
    request_id: str = "req_scripted"


@dataclass
class HttpFault:
    status: int
    body: str = '{"error": {"message": "scripted fault"}}'
    headers: dict[str, str] = field(default_factory=dict)


Responder = Callable[[dict[str, Any], dict[str, str], int], Reply | HttpFault]


def _args_text(a: dict[str, Any] | str) -> str:
    return a if isinstance(a, str) else json.dumps(a)


class ScriptedServer:
    def __init__(self, protocol: Literal["openai", "anthropic"], responder: Responder) -> None:
        self.protocol = protocol
        self._responder = responder
        self.requests: list[tuple[dict[str, Any], dict[str, str]]] = []
        self.transport = httpx.MockTransport(self._handle)

    def client(self) -> httpx.Client:
        return httpx.Client(transport=self.transport)

    # ---- handler ------------------------------------------------------------------------------
    def _handle(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        headers = {k.lower(): v for k, v in request.headers.items()}
        self.requests.append((body, headers))
        out = self._responder(body, headers, len(self.requests))
        if isinstance(out, HttpFault):
            return httpx.Response(out.status, text=out.body, headers=out.headers)
        if body.get("stream"):
            lines = self._sse_openai(out) if self.protocol == "openai" else self._sse_anthropic(out)
            return httpx.Response(200, text=lines, headers={"content-type": "text/event-stream"})
        return httpx.Response(
            200,
            json=self._json_openai(out) if self.protocol == "openai" else self._json_anthropic(out),
        )

    # ---- openai ---------------------------------------------------------------------------------
    def _json_openai(self, r: Reply) -> dict[str, Any]:
        msg: dict[str, Any] = {"role": "assistant", "content": r.text or None}
        if r.tool_calls:
            msg["tool_calls"] = [
                {"id": i, "type": "function", "function": {"name": n, "arguments": _args_text(a)}}
                for i, n, a in r.tool_calls
            ]
        return {
            "id": r.request_id, "model": r.model,
            "choices": [{"index": 0, "message": msg, "finish_reason": "tool_calls" if r.tool_calls else r.finish}],
            "usage": {"prompt_tokens": r.usage[0], "completion_tokens": r.usage[1]},
        }  # fmt: skip

    def _sse_openai(self, r: Reply) -> str:
        def ev(d: dict[str, Any]) -> str:
            return "data: " + json.dumps(d) + "\n\n"

        base = {"id": r.request_id, "model": r.model}
        out = [ev({**base, "choices": [{"index": 0, "delta": {"role": "assistant"}}]})]
        for i in range(0, len(r.text), 7):
            out.append(
                ev({**base, "choices": [{"index": 0, "delta": {"content": r.text[i : i + 7]}}]})
            )
        for idx, (cid, name, args) in enumerate(r.tool_calls):
            txt = _args_text(args)
            out.append(ev({**base, "choices": [{"index": 0, "delta": {"tool_calls": [
                {"index": idx, "id": cid, "function": {"name": name, "arguments": txt[:5]}}]}}]}))  # fmt: skip
            out.append(ev({**base, "choices": [{"index": 0, "delta": {"tool_calls": [
                {"index": idx, "function": {"arguments": txt[5:]}}]}}]}))  # fmt: skip
        out.append(
            ev(
                {
                    **base,
                    "choices": [
                        {
                            "index": 0,
                            "delta": {},
                            "finish_reason": "tool_calls" if r.tool_calls else r.finish,
                        }
                    ],
                }
            )
        )
        out.append(
            ev(
                {
                    **base,
                    "choices": [],
                    "usage": {"prompt_tokens": r.usage[0], "completion_tokens": r.usage[1]},
                }
            )
        )
        out.append("data: [DONE]\n\n")
        return "".join(out)

    # ---- anthropic --------------------------------------------------------------------------------
    def _json_anthropic(self, r: Reply) -> dict[str, Any]:
        blocks: list[dict[str, Any]] = []
        if r.text:
            blocks.append({"type": "text", "text": r.text})
        for i, n, a in r.tool_calls:
            blocks.append(
                {
                    "type": "tool_use",
                    "id": i,
                    "name": n,
                    "input": a if isinstance(a, dict) else json.loads(a),
                }
            )
        return {
            "id": r.request_id, "type": "message", "role": "assistant", "model": r.model, "content": blocks,
            "stop_reason": "tool_use" if r.tool_calls else "end_turn",
            "usage": {"input_tokens": r.usage[0], "output_tokens": r.usage[1]},
        }  # fmt: skip

    def _sse_anthropic(self, r: Reply) -> str:
        def ev(name: str, d: dict[str, Any]) -> str:
            return f"event: {name}\ndata: " + json.dumps({"type": name, **d}) + "\n\n"

        out = [ev("message_start", {"message": {"id": r.request_id, "model": r.model,
                                                "usage": {"input_tokens": r.usage[0], "output_tokens": 1}}})]  # fmt: skip
        idx = 0
        if r.text:
            out.append(
                ev(
                    "content_block_start",
                    {"index": idx, "content_block": {"type": "text", "text": ""}},
                )
            )
            for i in range(0, len(r.text), 7):
                out.append(
                    ev(
                        "content_block_delta",
                        {"index": idx, "delta": {"type": "text_delta", "text": r.text[i : i + 7]}},
                    )
                )
            out.append(ev("content_block_stop", {"index": idx}))
            idx += 1
        for cid, name, args in r.tool_calls:
            txt = _args_text(args)
            out.append(
                ev(
                    "content_block_start",
                    {
                        "index": idx,
                        "content_block": {"type": "tool_use", "id": cid, "name": name, "input": {}},
                    },
                )
            )
            out.append(
                ev(
                    "content_block_delta",
                    {"index": idx, "delta": {"type": "input_json_delta", "partial_json": txt[:4]}},
                )
            )
            out.append(
                ev(
                    "content_block_delta",
                    {"index": idx, "delta": {"type": "input_json_delta", "partial_json": txt[4:]}},
                )
            )
            out.append(ev("content_block_stop", {"index": idx}))
            idx += 1
        out.append(ev("message_delta", {"delta": {"stop_reason": "tool_use" if r.tool_calls else "end_turn"},
                                        "usage": {"output_tokens": r.usage[1]}}))  # fmt: skip
        out.append(ev("message_stop", {}))
        return "".join(out)
