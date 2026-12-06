from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from ella_llm import (
    CapabilityProbe,
    ChatMessage,
    ChatRequest,
    ChatResponse,
    FakeChatModel,
    OpenAICompatibleChatModel,
    RecordingChatModel,
    ReplayMismatch,
    RunRecorder,
    RunRecordStore,
    StructuredOutputError,
    generate_structured,
    request_hash,
)
from ella_llm.gateway import build_model, parse_config
from ella_llm.testing import Reply, ScriptedServer

SCHEMA = {
    "type": "object",
    "required": ["kind"],
    "additionalProperties": False,
    "properties": {"kind": {"enum": ["a", "b"]}},
}


def r(text: str = "q") -> ChatRequest:
    return ChatRequest((ChatMessage("system", "s"), ChatMessage("user", text)))


def scripted(*replies: str) -> FakeChatModel:
    it = iter(replies)
    m = FakeChatModel(lambda req: next(it), "m")
    return m


# ---- structured output --------------------------------------------------------------------------------
def test_valid_output_needs_no_repair() -> None:
    res = generate_structured(scripted('{"kind": "a"}'), r(), SCHEMA)
    assert res.data == {"kind": "a"} and not res.repaired and res.attempts == 1


def test_fenced_json_is_accepted() -> None:
    assert generate_structured(scripted('```json\n{"kind": "b"}\n```'), r(), SCHEMA).data == {
        "kind": "b"
    }


def test_one_repair_with_the_validator_message() -> None:
    m = scripted('{"kind": "zzz"}', '{"kind": "a"}')
    res = generate_structured(m, r(), SCHEMA)
    assert res.repaired and res.attempts == 2 and res.data == {"kind": "a"}
    fix = m.requests[1].messages[-1].content
    assert (
        "did not match" in fix
        and "kind" in fix
        and m.requests[1].messages[-2].content == '{"kind": "zzz"}'
    )


def test_second_failure_raises_and_there_is_no_third_attempt() -> None:
    m = scripted("not json", '{"kind": "nope"}', '{"kind": "a"}')
    with pytest.raises(StructuredOutputError):
        generate_structured(m, r(), SCHEMA)
    assert len(m.requests) == 2


def test_semantic_check_feeds_the_repair() -> None:
    m = scripted('{"kind": "a"}', '{"kind": "b"}')
    res = generate_structured(
        m, r(), SCHEMA, semantic=lambda d: ["kind must be b"] if d["kind"] == "a" else []
    )
    assert res.data["kind"] == "b" and "kind must be b" in m.requests[1].messages[-1].content


def test_usage_and_cost_are_summed_over_both_attempts() -> None:
    calls = iter([ChatResponse("bad", "m", {"input_tokens": 10, "output_tokens": 1}, cost_usd=0.01),
                  ChatResponse('{"kind": "a"}', "m", {"input_tokens": 20, "output_tokens": 2}, cost_usd=0.02)])  # fmt: skip

    class M:
        model_id = "m"

        def complete(self, request: ChatRequest) -> ChatResponse:
            return next(calls)

    res = generate_structured(M(), r(), SCHEMA)
    assert res.response.usage == {
        "input_tokens": 30,
        "output_tokens": 3,
    } and res.response.cost_usd == pytest.approx(0.03)


# ---- capability probe ----------------------------------------------------------------------------------
def test_probe_measures_caches_and_expires(tmp_path: Path) -> None:
    def responder(body: dict[str, Any], h: dict[str, str], n: int) -> Reply:
        if body.get("tools"):
            return Reply(tool_calls=[("c", "echo", {"word": "ping"})], model="prov-model-3")
        return Reply('{"ok": true}', model="prov-model-3")

    srv = ScriptedServer("openai", responder)
    m = OpenAICompatibleChatModel("https://gw.example/v1", "alias", client=srv.client())
    now = [1000.0]
    probe = CapabilityProbe(
        m,
        tmp_path / "caps.json",
        endpoint_key="gw.example",
        declared_context=200_000,
        ttl_s=100,
        clock=lambda: now[0],
    )
    caps = probe.probe()
    assert caps.tool_calling and caps.json_mode and caps.json_schema
    assert (
        caps.max_context_tokens == 200_000
        and caps.context_source == "declared"
        and caps.provider_model == "prov-model-3"
    )
    n = len(srv.requests)
    assert probe.probe() == caps and len(srv.requests) == n  # cached, no new calls
    now[0] += 101
    probe.probe()
    assert len(srv.requests) > n  # expired


def test_probe_reports_a_missing_capability_as_false_not_an_error(tmp_path: Path) -> None:
    srv = ScriptedServer("openai", lambda b, h, n: Reply("plain prose, no tools, no JSON"))
    m = OpenAICompatibleChatModel("https://gw.example/v1", "alias", client=srv.client())
    caps = CapabilityProbe(m, tmp_path / "c.json", endpoint_key="x").probe()
    assert (caps.tool_calling, caps.json_mode, caps.json_schema, caps.context_source) == (
        False,
        False,
        False,
        "unknown",
    )


# ---- run record and replay -------------------------------------------------------------------------------
def _graph(model: Any) -> str:
    """A stand-in for a graph: two model calls, deterministic otherwise."""
    a = model.complete(r("first")).content
    b = model.complete(r(f"second after {a}")).content
    return json.dumps([a, b])


class Flaky:
    """A real-model stand-in: every call gives a different answer."""

    model_id = "live"

    def __init__(self) -> None:
        self.n = 0

    def complete(self, request: ChatRequest) -> ChatResponse:
        self.n += 1
        return ChatResponse(
            f"answer-{self.n}",
            "live",
            {"input_tokens": 5, "output_tokens": 2},
            provider_model=f"prov-{self.n}",
            cost_usd=0.001,
        )


def test_replay_serves_the_stored_outputs_without_calling_the_model(tmp_path: Path) -> None:
    store = RunRecordStore(tmp_path / "rr.sqlite")
    rec = RunRecorder("run-1", "ask")
    out1 = _graph(RecordingChatModel(Flaky(), rec))
    rec.add_tool_result("get_customer", {"customer_id": "PERSON_1"}, {"rows": 1}, "EV-1", "ab" * 32)
    store.put(rec.record)
    live = Flaky()
    assert out1 == '["answer-1", "answer-2"]'
    again = store.replay("run-1", _graph)
    assert again == out1 and live.n == 0
    got = store.get("run-1")
    assert (
        got is not None
        and got.calls[0].provider_model == "prov-1"
        and got.total_cost_usd == pytest.approx(0.002)
    )
    assert (
        got.calls[0].request["params"]["temperature"] == 0.0
        and got.tool_results[0]["evidence_id"] == "EV-1"
    )
    assert got.calls[0].request_sha256 == request_hash(r("first"))


def test_replay_stops_when_the_request_differs_or_the_call_count_does(tmp_path: Path) -> None:
    store = RunRecordStore(tmp_path / "rr.sqlite")
    rec = RunRecorder("run-1", "ask")
    _graph(RecordingChatModel(Flaky(), rec))
    store.put(rec.record)
    with pytest.raises(ReplayMismatch, match="differs"):
        store.replay("run-1", lambda m: m.complete(r("something else")))
    with pytest.raises(ReplayMismatch, match="more model calls"):
        store.replay("run-1", lambda m: (_graph(m), m.complete(r("third"))))
    with pytest.raises(ReplayMismatch, match="fewer"):
        store.replay("run-1", lambda m: m.complete(r("first")))
    with pytest.raises(ReplayMismatch, match="no stored"):
        store.replay("missing", _graph)


def test_explicit_rerun_makes_a_new_version_and_leaves_the_old_one_replayable(
    tmp_path: Path,
) -> None:
    store = RunRecordStore(tmp_path / "rr.sqlite")
    rec = RunRecorder("run-1", "ask")
    first = _graph(RecordingChatModel(Flaky(), rec))
    store.put(rec.record)
    flaky2 = Flaky()
    flaky2.n = 10
    out2, rec2 = store.rerun(
        "run-1",
        _graph,
        lambda recorder: RecordingChatModel(flaky2, recorder),
        note="analyst asked for a re-run",
    )
    assert (
        out2 != first
        and rec2.version == 2
        and rec2.parent_version == 1
        and rec2.note.startswith("analyst")
    )
    assert store.versions("run-1") == [1, 2]
    assert (
        store.replay("run-1", _graph, version=1) == first and store.replay("run-1", _graph) == out2
    )


def test_the_store_is_immutable_and_checks_its_hash(tmp_path: Path) -> None:
    import sqlite3

    store = RunRecordStore(tmp_path / "rr.sqlite")
    rec = RunRecorder("run-1", "ask")
    _graph(RecordingChatModel(Flaky(), rec))
    store.put(rec.record)
    with pytest.raises(sqlite3.IntegrityError):
        store.put(rec.record)  # same run and version
    with pytest.raises(sqlite3.DatabaseError):
        store._db.execute("DELETE FROM run_records")
    store._db.execute("DROP TRIGGER run_records_no_update")
    store._db.execute("UPDATE run_records SET body = replace(body, 'answer-1', 'tampered')")
    with pytest.raises(ReplayMismatch, match="hash"):
        store.get("run-1")


# ---- gateway configuration ---------------------------------------------------------------------------------
RAW = {
    "gateway": {"protocol": "openai", "base_url": "https://llm-gateway.example/v1", "api_key": "env://GW_KEY",
                "headers": {"x-workspace": "env://GW_WS"}, "aliases": {"ella-reasoner": "routed-model"}},
    "deployments": {"reasoner": {"alias": "ella-reasoner", "tier": "T1", "region": "eu", "retention": "zero",
                                 "pricing": {"input_per_mtok": 2.0, "output_per_mtok": 10.0}}},
    "budget": {"per_run_usd": 0.5, "per_day_usd": 20.0},
}  # fmt: skip


def test_gateway_config_builds_a_model_with_alias_headers_and_a_deployment() -> None:
    from ella_connector_sdk.secretrefs import EnvFileSecretResolver

    cfg = parse_config(RAW)
    srv = ScriptedServer("openai", lambda b, h, n: Reply("{}"))
    model, dep = build_model(
        cfg,
        "reasoner",
        resolver=EnvFileSecretResolver({"GW_KEY": "x" * 12, "GW_WS": "ws-1"}),
        client=srv.client(),
    )
    model.complete(r())
    body, h = srv.requests[0]
    assert (
        body["model"] == "routed-model"
        and h["x-workspace"] == "ws-1"
        and h["authorization"] == "Bearer " + "x" * 12
    )
    assert (dep.tier, dep.region, dep.retention, dep.endpoint_host) == (
        "T1",
        "eu",
        "zero",
        "llm-gateway.example",
    )
    assert cfg.budget is not None and cfg.budget.per_day_usd == 20.0


def test_gateway_config_refuses_a_literal_key() -> None:
    from ella_llm import ConfigError

    bad = {**RAW, "gateway": {**RAW["gateway"], "api_key": "sk-literal-value-0000"}}
    with pytest.raises(ConfigError, match="reference") as e:
        parse_config(bad)
    assert "sk-literal" not in str(e.value)
