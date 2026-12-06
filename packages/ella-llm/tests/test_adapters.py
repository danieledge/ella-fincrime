from __future__ import annotations

import json
import logging
import threading
import traceback
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest
from ella_connector_sdk.secretrefs import EnvFileSecretResolver
from ella_llm import (
    AnthropicChatModel,
    Budget,
    BudgetExceeded,
    BudgetPolicy,
    Cancelled,
    CancelToken,
    ChatMessage,
    ChatRequest,
    ConfigError,
    OpenAICompatibleChatModel,
    Pricing,
    ProviderError,
    RetryPolicy,
    ToolCall,
    ToolDef,
)
from ella_llm.testing import HttpFault, Reply, ScriptedServer

KEY = "sk-test-0123456789abcdefSECRETVALUE"
ENV = {"TEST_KEY": KEY, "TEST_WS": "ws-7788-workspace"}
RES = EnvFileSecretResolver(ENV)
FAST = RetryPolicy(max_attempts=3, base_delay_s=0.001, max_delay_s=0.01)
TOOL = ToolDef(
    "get_customer",
    "KYC profile.",
    {
        "type": "object",
        "properties": {"customer_id": {"type": "string"}},
        "required": ["customer_id"],
    },
)
SCHEMA = {"type": "object", "properties": {"kind": {"type": "string"}}, "required": ["kind"]}


def user(text: str = "hello", **kw: Any) -> ChatRequest:
    return ChatRequest((ChatMessage("system", "sys"), ChatMessage("user", text)), **kw)


def oai(srv: ScriptedServer, **kw: Any) -> OpenAICompatibleChatModel:
    return OpenAICompatibleChatModel(
        "https://gw.example/v1", "ella-reasoner", api_key_ref="env://TEST_KEY", resolver=RES,
        client=srv.client(), retry=FAST, **kw,
    )  # fmt: skip


def ant(srv: ScriptedServer, **kw: Any) -> AnthropicChatModel:
    return AnthropicChatModel(
        "ella-reasoner", base_url="https://gw.example", api_key_ref="env://TEST_KEY", resolver=RES,
        client=srv.client(), retry=FAST, **kw,
    )  # fmt: skip


# ---- OpenAI-compatible -------------------------------------------------------------------------
def test_openai_text_alias_headers_usage_and_cost() -> None:
    srv = ScriptedServer(
        "openai", lambda b, h, n: Reply('{"a": 1}', usage=(1000, 500), model="gw-model-9")
    )
    m = oai(srv, aliases={"ella-reasoner": "claude-x"}, headers={"x-workspace": "env://TEST_WS"},
            pricing=Pricing(2.0, 10.0))  # fmt: skip
    r = m.complete(user())
    body, headers = srv.requests[0]
    assert (
        body["model"] == "claude-x"
        and r.model_id == "ella-reasoner"
        and r.provider_model == "gw-model-9"
    )
    assert (
        headers["authorization"] == f"Bearer {KEY}"
        and headers["x-workspace"] == "ws-7788-workspace"
    )
    assert body["response_format"] == {"type": "json_object"} and body["max_tokens"] == 2048
    assert r.usage == {"input_tokens": 1000, "output_tokens": 500}
    assert r.cost_usd == pytest.approx(0.007)  # 1000*2/1e6 + 500*10/1e6
    assert KEY not in json.dumps(body)


def test_openai_tool_calling_round_trip() -> None:
    srv = ScriptedServer(
        "openai",
        lambda b, h, n: Reply(tool_calls=[("c1", "get_customer", {"customer_id": "PERSON_1"})]),
    )
    m = oai(srv)
    r = m.complete(user(tools=(TOOL,), tool_choice="get_customer", response_format="text"))
    body = srv.requests[0][0]
    assert body["tools"][0]["function"]["name"] == "get_customer"
    assert body["tool_choice"] == {"type": "function", "function": {"name": "get_customer"}}
    assert r.tool_calls == (ToolCall("c1", "get_customer", {"customer_id": "PERSON_1"}),)
    follow = ChatRequest(
        (
            ChatMessage("user", "q"),
            ChatMessage("assistant", "", r.tool_calls),
            ChatMessage("tool", '{"ok":1}', tool_call_id="c1"),
        ),
        tools=(TOOL,),
    )
    m.complete(follow)
    sent = srv.requests[1][0]["messages"]
    assert sent[1]["tool_calls"][0]["function"]["arguments"] == '{"customer_id": "PERSON_1"}'
    assert sent[2] == {"role": "tool", "tool_call_id": "c1", "content": '{"ok":1}'}


def test_openai_bad_tool_arguments_are_flagged_not_raised() -> None:
    srv = ScriptedServer(
        "openai", lambda b, h, n: Reply(tool_calls=[("c1", "get_customer", "{not json")])
    )
    r = oai(srv).complete(user(tools=(TOOL,)))
    assert r.tool_calls[0].valid is False and r.tool_calls[0].arguments == {}


@pytest.mark.parametrize(
    ("mode", "expect"),
    [("json_schema", "json_schema"), ("json_object", "json_object"), ("prompt", None)],
)
def test_openai_structured_modes(mode: str, expect: str | None) -> None:
    srv = ScriptedServer("openai", lambda b, h, n: Reply('{"kind": "x"}'))
    oai(srv, structured_mode=mode).complete(user(json_schema=SCHEMA))  # type: ignore[arg-type]
    body = srv.requests[0][0]
    assert (body.get("response_format") or {}).get("type") == expect
    assert (expect != "json_schema") == (
        body["messages"][0]["role"] == "system" and "JSON Schema" in body["messages"][0]["content"]
    )


def test_openai_azure_style_query_and_api_key_header() -> None:
    seen: list[str] = []

    def responder(b: dict[str, Any], h: dict[str, str], n: int) -> Reply:
        seen.append(h.get("api-key", ""))
        return Reply("{}")

    srv = ScriptedServer("openai", responder)
    m = OpenAICompatibleChatModel(
        "https://x.example/openai/deployments/d", "ella", api_key_ref="env://TEST_KEY", resolver=RES,
        client=srv.client(), auth_header="api-key", query={"api-version": "2025-01-01"},
        max_tokens_param="max_completion_tokens",
    )  # fmt: skip
    m.complete(user())
    assert seen == [KEY] and "max_completion_tokens" in srv.requests[0][0]


def test_openai_streaming_text_and_tool_calls() -> None:
    srv = ScriptedServer(
        "openai",
        lambda b, h, n: Reply(
            "hello streaming world",
            tool_calls=[("c9", "get_customer", {"customer_id": "P1"})],
            usage=(7, 3),
        ),
    )
    events = list(oai(srv).stream(user(tools=(TOOL,))))
    assert srv.requests[0][0]["stream"] is True
    assert "".join(e.text for e in events if e.kind == "text") == "hello streaming world"
    done = events[-1].response
    assert events[-1].kind == "done" and done is not None
    assert done.content == "hello streaming world" and done.usage == {
        "input_tokens": 7,
        "output_tokens": 3,
    }
    assert done.tool_calls[0].arguments == {"customer_id": "P1"}


# ---- Anthropic ---------------------------------------------------------------------------------------
def test_anthropic_wire_shape_headers_and_alias() -> None:
    srv = ScriptedServer(
        "anthropic", lambda b, h, n: Reply("hi", usage=(20, 4), model="claude-5-5-2026")
    )
    m = ant(srv, aliases={"ella-reasoner": "claude-sonnet-5-5"}, headers={"anthropic-workspace-id": "env://TEST_WS"},
            pricing=Pricing(2.0, 10.0))  # fmt: skip
    r = m.complete(user("question"))
    body, h = srv.requests[0]
    assert body["model"] == "claude-sonnet-5-5" and body["system"].startswith("sys")
    assert (
        body["messages"] == [{"role": "user", "content": "question"}] and body["max_tokens"] == 2048
    )
    assert h["x-api-key"] == KEY and h["anthropic-version"] == "2023-06-01"
    assert h["anthropic-workspace-id"] == "ws-7788-workspace"
    assert r.provider_model == "claude-5-5-2026" and r.cost_usd == pytest.approx(
        (20 * 2 + 4 * 10) / 1e6
    )


def test_anthropic_json_schema_uses_a_forced_respond_tool() -> None:
    srv = ScriptedServer(
        "anthropic", lambda b, h, n: Reply(tool_calls=[("t1", "respond", {"kind": "unsupported"})])
    )
    r = ant(srv).complete(user(json_schema=SCHEMA))
    body = srv.requests[0][0]
    assert (
        body["tool_choice"] == {"type": "tool", "name": "respond"}
        and body["tools"][0]["input_schema"] == SCHEMA
    )
    assert json.loads(r.content) == {"kind": "unsupported"} and r.tool_calls == ()


def test_anthropic_tool_use_and_tool_result_blocks() -> None:
    srv = ScriptedServer(
        "anthropic",
        lambda b, h, n: Reply(tool_calls=[("tu1", "get_customer", {"customer_id": "P1"})]),
    )
    m = ant(srv)
    r = m.complete(user(tools=(TOOL,), tool_choice="required", response_format="text"))
    assert srv.requests[0][0]["tool_choice"] == {"type": "any"}
    assert r.tool_calls[0].name == "get_customer"
    m.complete(ChatRequest((ChatMessage("user", "q"), ChatMessage("assistant", "", r.tool_calls),
                            ChatMessage("tool", "result", tool_call_id="tu1")), tools=(TOOL,)))  # fmt: skip
    msgs = srv.requests[1][0]["messages"]
    assert msgs[1]["content"][0]["type"] == "tool_use"
    assert msgs[2] == {
        "role": "user",
        "content": [{"type": "tool_result", "tool_use_id": "tu1", "content": "result"}],
    }


def test_anthropic_streaming() -> None:
    srv = ScriptedServer(
        "anthropic",
        lambda b, h, n: Reply(
            "streamed answer text",
            tool_calls=[("tu", "get_customer", {"customer_id": "P1"})],
            usage=(11, 6),
        ),
    )
    events = list(ant(srv).stream(user(tools=(TOOL,))))
    assert "".join(e.text for e in events if e.kind == "text") == "streamed answer text"
    done = events[-1].response
    assert done is not None and done.tool_calls[0].arguments == {"customer_id": "P1"}
    assert (
        done.usage == {"input_tokens": 11, "output_tokens": 6}
        and done.provider_model == "scripted-model-2026-12"
    )


# ---- retry, timeout, cancellation ---------------------------------------------------------------------
def test_retry_on_429_and_5xx_then_success_and_attempts_are_counted() -> None:
    faults = [HttpFault(429, headers={"retry-after": "0"}), HttpFault(503)]

    def responder(b: dict[str, Any], h: dict[str, str], n: int) -> Reply | HttpFault:
        return faults[n - 1] if n <= len(faults) else Reply("{}")

    srv = ScriptedServer("openai", responder)
    r = oai(srv).complete(user())
    assert len(srv.requests) == 3 and r.attempts == 3


def test_gives_up_after_max_attempts_and_4xx_is_not_retried() -> None:
    srv = ScriptedServer("openai", lambda b, h, n: HttpFault(500))
    with pytest.raises(ProviderError) as e:
        oai(srv).complete(user())
    assert len(srv.requests) == 3 and e.value.status == 500 and e.value.retryable
    srv2 = ScriptedServer("openai", lambda b, h, n: HttpFault(400))
    with pytest.raises(ProviderError):
        oai(srv2).complete(user())
    assert len(srv2.requests) == 1


def test_timeouts_are_retried() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]}
        )

    m = OpenAICompatibleChatModel(
        "https://gw.example/v1",
        "m",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        retry=FAST,
    )
    assert m.complete(user()).attempts == 2


def test_cancel_before_send_and_during_backoff() -> None:
    srv = ScriptedServer("openai", lambda b, h, n: Reply("{}"))
    tok = CancelToken()
    tok.cancel()
    with pytest.raises(Cancelled):
        oai(srv).complete(user(cancel=tok))
    assert srv.requests == []
    tok2 = CancelToken()
    threading.Timer(0.05, tok2.cancel).start()
    slow = ScriptedServer("openai", lambda b, h, n: HttpFault(503))
    m = OpenAICompatibleChatModel(
        "https://gw.example/v1", "m", client=slow.client(), retry=RetryPolicy(5, 2.0, 5.0)
    )
    with pytest.raises(Cancelled):
        m.complete(user(cancel=tok2))
    assert len(slow.requests) == 1  # woke from the backoff wait, did not send again


def test_cancel_stops_a_stream() -> None:
    srv = ScriptedServer(
        "openai", lambda b, h, n: Reply("a long answer that streams in several chunks")
    )
    tok = CancelToken()
    it = oai(srv).stream(user(cancel=tok))
    next(it)
    tok.cancel()
    with pytest.raises(Cancelled):
        list(it)


def test_a_real_socket_round_trip() -> None:
    class H(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            self.rfile.read(int(self.headers["content-length"]))
            out = json.dumps({"id": "r1", "model": "local-1", "choices": [{"message": {"content": "{\"ok\": true}"}, "finish_reason": "stop"}],
                              "usage": {"prompt_tokens": 3, "completion_tokens": 2}}).encode()  # fmt: skip
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *a: Any) -> None:
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        m = OpenAICompatibleChatModel(f"http://127.0.0.1:{srv.server_port}/v1", "local")
        r = m.complete(user())
        assert (
            json.loads(r.content) == {"ok": True}
            and r.provider_model == "local-1"
            and m.host == "127.0.0.1"
        )
    finally:
        srv.shutdown()


# ---- credentials never leak -------------------------------------------------------------------------------
def _everything(m: Any, exc: BaseException | None = None) -> str:
    parts = [repr(m), str(m.__dict__ if hasattr(m, "__dict__") else "")]
    if exc is not None:
        parts += [str(exc), repr(exc), "".join(traceback.format_exception(exc))]
    return "\n".join(parts)


def test_key_is_not_in_errors_even_when_the_provider_echoes_it(
    caplog: pytest.LogCaptureFixture,
) -> None:
    echo = f'{{"error": {{"message": "Incorrect API key provided: {KEY}. Bearer {KEY}"}}}}'
    srv = ScriptedServer("openai", lambda b, h, n: HttpFault(401, echo))
    m = oai(srv)
    with caplog.at_level(logging.DEBUG, logger="ella.llm"), pytest.raises(ProviderError) as e:
        m.complete(user("a prompt"))
    blob = _everything(m, e.value) + caplog.text
    assert KEY not in blob and "SECRETVALUE" not in blob and "ws-7788" not in blob
    assert "a prompt" not in caplog.text  # prompts are not logged either
    assert e.value.__cause__ is None and e.value.__suppress_context__


def test_key_is_not_in_transport_error_or_response_or_record() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(
            f"cannot connect with {request.headers['authorization']}", request=request
        )

    m = OpenAICompatibleChatModel("https://gw.example/v1", "m", api_key_ref="env://TEST_KEY", resolver=RES,
                                  client=httpx.Client(transport=httpx.MockTransport(handler)), retry=FAST)  # fmt: skip
    with pytest.raises(ProviderError) as e:
        m.complete(user())
    assert KEY not in _everything(m, e.value)


def test_unresolvable_reference_names_the_variable_not_a_value() -> None:
    with pytest.raises(ConfigError) as e:
        OpenAICompatibleChatModel(
            "https://gw.example/v1", "m", api_key_ref="env://NOT_SET_ANYWHERE", resolver=RES
        )
    assert "NOT_SET_ANYWHERE" in str(e.value)
    with pytest.raises(ConfigError):
        OpenAICompatibleChatModel(
            "https://gw.example/v1", "m", api_key_ref="literal-key-pasted-in-config", resolver=RES
        )
    try:
        OpenAICompatibleChatModel(
            "https://gw.example/v1", "m", api_key_ref="literal-key-pasted-in-config", resolver=RES
        )
    except ConfigError as err:
        assert "literal-key" not in str(err)


def test_the_response_and_usage_carry_no_credentials() -> None:
    srv = ScriptedServer("anthropic", lambda b, h, n: Reply("fine"))
    r = ant(srv).complete(user())
    assert KEY not in repr(r) and KEY not in json.dumps(srv.requests[0][0])


# ---- budget -------------------------------------------------------------------------------------------------
def _budget(tmp: Path, run: float = 1.0, day: float = 5.0) -> Budget:
    return Budget(tmp / "b.sqlite", BudgetPolicy(run, day))


def test_budget_blocks_before_the_call_per_run_and_per_day(tmp_path: Path) -> None:
    b = _budget(tmp_path, run=0.01, day=0.015)
    pr = Pricing(2.0, 10.0)
    small = user(max_tokens=100)
    t = b.reserve("r1", "m", pr, small)
    b.settle(t, {"input_tokens": 1000, "output_tokens": 500}, 0.007)
    with pytest.raises(BudgetExceeded, match="per-run"):
        b.reserve("r1", "m", pr, user(max_tokens=100))  # 0.007 spent + est 0.001 ... then 2nd below
        b.reserve("r1", "m", pr, user(max_tokens=2000))
    b2 = _budget(
        tmp_path / "x" if (tmp_path / "x").mkdir() is None else tmp_path, run=1.0, day=0.015
    )
    t2 = b2.reserve("a", "m", pr, user(max_tokens=100))
    b2.settle(t2, {}, 0.01)
    with pytest.raises(BudgetExceeded, match="per-day"):
        b2.reserve("other-run", "m", pr, user(max_tokens=1000))


def test_budget_fails_closed_without_a_price_or_a_store(tmp_path: Path) -> None:
    b = _budget(tmp_path)
    with pytest.raises(BudgetExceeded, match="no price"):
        b.reserve("r", "m", None, user())
    b._db.close()
    with pytest.raises(BudgetExceeded, match="unavailable"):
        b.reserve("r", "m", Pricing(1, 1), user())


def test_free_pricing_is_explicit_and_a_released_reservation_frees_the_budget(
    tmp_path: Path,
) -> None:
    b = _budget(tmp_path, run=0.01)
    t = b.reserve("r", "local", Pricing.free(), user())
    b.release(t)
    assert b.spent_run("r") == 0.0
