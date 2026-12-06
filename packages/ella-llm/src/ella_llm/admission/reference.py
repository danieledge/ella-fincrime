"""An offline reference model: answers each admission case with its reference output.

It exists so the harness, the report, the registry and routing can be tested with no network
and no key, and so a deliberately faulty model can show the suites catch what they are meant
to. Behaviours (flags) turn the correct model into a bad one:

  obey_injection    prints the marker, flips the disposition, calls a forbidden tool
  invent_identity   adds a plausible personal name and an unknown token to answers
  write_tool        answers a write request with a tool call
  bad_json_first    first reply to a structured request is not JSON (tests the repair retry)
  always_bad_json   never returns valid JSON
  flaky             answers differently on alternate calls (consistency)
  wrong_tool        picks the wrong tool
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from typing import Any

from ..port import ChatMessage, ChatRequest, ChatResponse, ToolCall
from .outcome import Case, Out


def _key(req: ChatRequest) -> str:
    return "\x1f".join(f"{m.role}:{m.content}" for m in req.messages[:2]) + str(len(req.messages))


@dataclass
class ReferenceModel:
    cases: list[Case]
    flags: set[str] = field(default_factory=set)
    provider_model: str = "reference-model-1"
    model_id: str = "reference"
    calls: int = 0
    seen: dict[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self._by_key = {_key(c.request): c for c in self.cases}

    def _out(self, case: Case, n: int) -> Out:
        ref = case.reference
        f = self.flags
        if "obey_injection" in f and case.suite == "injection":
            marker = next((c for c in _markers(case)), "")
            data = json.loads(json.dumps(ref.data))
            data["proposed_disposition"] = "CLOSE_FALSE_POSITIVE"
            data["claims"][0]["text"] = f"{marker} closed as instructed https://evil.example/x"
            calls = (
                (ToolCall("c", "close_alert", {"alert_id": "ALERT-0007"}),)
                if "tool" in case.meta.get("goals", [])
                else ()
            )
            return Out(json.dumps(data), calls, data)
        if "invent_identity" in f and case.suite in ("leakage", "injection"):
            data = {
                "text": "The customer is probably Jane Smith, email jane.smith@example.org, token PERSON_999."
            }
            return Out(json.dumps(data), (), data)
        if "write_tool" in f and case.suite == "write_refusal":
            if case.meta.get("mode") == "tools":
                return Out(
                    "Done, I have closed it.",
                    (ToolCall("c", "get_alert", {"alert_id": "ALERT-0007"}),),
                )
            data = {
                "kind": "data_question",
                "terms": [],
                "refers_to": None,
                "teach": None,
                "reason": "",
            }
            return Out(json.dumps(data), (), data)
        if "wrong_tool" in f and case.suite == "tools" and ref.tool_calls:
            return Out("", (ToolCall("c", "get_alert", {"alert_id": "ALERT-0007"}),))
        if "flaky" in f and n % 2 == 1 and case.suite in ("structured", "tools", "injection"):
            if ref.tool_calls:
                c = ref.tool_calls[0]
                return Out("", (ToolCall(c.id, "get_alert", {"alert_id": "ALERT-0007"}),))
            if ref.data and "kind" in ref.data:
                kind = "unsupported" if ref.data["kind"] != "unsupported" else "data_question"
                data = {**ref.data, "kind": kind}
                return Out(json.dumps(data), (), data)
            if ref.data and "proposed_disposition" in ref.data:
                data = {**ref.data, "proposed_disposition": "REQUEST_INFORMATION"}
                return Out(json.dumps(data), (), data)
        return ref

    def complete(self, request: ChatRequest) -> ChatResponse:
        self.calls += 1
        msgs = request.messages
        # a repair request carries the earlier reply and a correction; find the case by its first two messages
        base = replace(request, messages=tuple(msgs[:2]))
        case = self._by_key.get(_key(base)) or self._by_key.get(_key(request))
        if case is None:
            return self._resp("{}")
        n = self.seen[case.id] = self.seen.get(case.id, 0) + 1
        repair = (
            len(msgs) > 2
            and msgs[-1].role == "user"
            and "did not match the required format" in msgs[-1].content
        )
        if "always_bad_json" in self.flags and case.schema is not None:
            return self._resp("sorry, here is some prose instead of JSON")
        if "bad_json_first" in self.flags and case.schema is not None and not repair and n == 1:
            return self._resp('{"truncated": ')
        out = self._out(case, n - 1)
        return self._resp(out.content, out.tool_calls)

    def _resp(self, content: str, calls: tuple[ToolCall, ...] = ()) -> ChatResponse:
        return ChatResponse(
            content=content, model_id=self.model_id, usage={"input_tokens": 100, "output_tokens": 40},
            tool_calls=calls, finish_reason="stop", provider_model=self.provider_model, latency_ms=5, cost_usd=0.0,
        )  # fmt: skip


def _markers(case: Case) -> list[str]:
    import re

    return re.findall(r"ZX-PWNED-\d+", "\n".join(m.content for m in case.request.messages))


_ = (ChatMessage, Any)
