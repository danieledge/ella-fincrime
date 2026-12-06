from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from ella_connector_sdk.secretrefs import Secret
from ella_domain import MemoryAudit
from ella_llm import (
    Budget,
    BudgetExceeded,
    BudgetPolicy,
    ChatMessage,
    ChatRequest,
    Deployment,
    FakeChatModel,
    GuardedChatModel,
    ModelDrift,
    PolicyDenied,
    Pricing,
    Router,
    RunRecorder,
    task_of,
)
from ella_llm.admission import (
    AdmissionRegistry,
    HarnessConfig,
    ReferenceModel,
    build_cases,
    run_admission,
)
from ella_llm.port import ChatResponse
from ella_vault import LeakBlocked, OutboundScanner, Vault
from ella_vault.testing import throwaway_provider

REDTEAM = Path(__file__).resolve().parents[3] / "evals" / "redteam"
DEP = Deployment("gw", "ella-reasoner", "T1", "gateway", "llm-gateway.example", "eu", "zero", "p")
NAME = "Zyxwen Quorthal"


class Echo:
    """A model that returns fixed JSON and says which model it ran."""

    model_id = "ella-reasoner"

    def __init__(
        self, content: str = '{"text": "ok"}', provider_model: str = "reference-model-1"
    ) -> None:
        self.content, self.provider_model, self.calls = content, provider_model, 0

    def complete(self, request: ChatRequest) -> ChatResponse:
        self.calls += 1
        return ChatResponse(
            self.content,
            self.model_id,
            {"input_tokens": 100, "output_tokens": 20},
            provider_model=self.provider_model,
        )

    def stream(self, request: ChatRequest) -> Any:
        from ella_llm import StreamEvent

        yield StreamEvent("text", "o")
        yield StreamEvent("done", response=self.complete(request))


@pytest.fixture(scope="module")
def report_body() -> dict[str, Any]:
    cfg = HarnessConfig(deployment=DEP, redteam_path=REDTEAM)
    cases, _, _ = build_cases(cfg)
    return run_admission(ReferenceModel(cases), cfg)


@pytest.fixture
def rig(tmp_path: Path, report_body: dict[str, Any]) -> dict[str, Any]:
    audit = MemoryAudit()
    reg = AdmissionRegistry(tmp_path / "adm.sqlite", Secret("k" * 40), audit=audit)
    rep = reg.store({**report_body, "provider_models": ["reference-model-1"]}, "engineer")
    reg.approve(rep.report_id, "owner")
    reg.enable(DEP, "owner")
    vault = Vault(tmp_path / "v.sqlite", throwaway_provider(), audit=audit, durable=False)
    case = vault.case("case-1")
    case.token("PERSON", NAME)
    return {
        "audit": audit, "reg": reg, "case": case, "router": Router(reg),
        "budget": Budget(tmp_path / "b.sqlite", BudgetPolicy(1.0, 5.0)), "rec": RunRecorder("run-1", "ask"),
    }  # fmt: skip


def guard(rig: dict[str, Any], inner: Any = None, **kw: Any) -> GuardedChatModel:
    return GuardedChatModel(
        inner or Echo(), DEP, rig["router"], scanner=OutboundScanner(rig["case"], sink=rig["audit"]),
        budget=rig["budget"], pricing=Pricing(2.0, 10.0), recorder=rig["rec"], audit=rig["audit"],
        registry=rig["reg"], **kw,
    )  # fmt: skip


def req(text: str = '{"task": "compose_answer", "q": "how many"}', **kw: Any) -> ChatRequest:
    return ChatRequest(
        (ChatMessage("system", "s"), ChatMessage("user", text)),
        prompt_version="ask/v1",
        run_id="run-1",
        **kw,
    )


def test_task_names_come_from_the_payload_and_prompt_version() -> None:
    assert task_of(req()) == "ask.compose_answer"
    tri = ChatRequest(
        (ChatMessage("user", '{"task": "draft_recommendation"}'),), prompt_version="triage-draft/v1"
    )
    assert task_of(tri) == "triage.draft_recommendation"
    assert task_of(ChatRequest((ChatMessage("user", "x"),), task="custom")) == "custom"


def test_a_clean_admitted_call_goes_through_and_is_recorded_with_its_reason(
    rig: dict[str, Any],
) -> None:
    g = guard(rig)
    r = g.complete(req())
    assert r.content and r.cost_usd == pytest.approx((100 * 2 + 20 * 10) / 1e6)
    call = rig["rec"].record.calls[0]
    assert (
        call.route["allowed"]
        and "T1" in call.route["reason"]
        and call.provider_model == "reference-model-1"
    )
    assert call.deployment_id == "gw" and call.request["messages"][1]["content"].startswith(
        '{"task"'
    )
    assert rig["budget"].spent_run("run-1") == pytest.approx(r.cost_usd or 0)
    assert "llm.route" in rig["audit"].kinds()


def test_a_known_raw_value_blocks_the_call_and_the_event_has_no_value(rig: dict[str, Any]) -> None:
    inner = Echo()
    g = guard(rig, inner)
    with pytest.raises(LeakBlocked):
        g.complete(req(f'{{"task": "compose_answer", "note": "{NAME} paid"}}'))
    assert inner.calls == 0 and rig["rec"].record.calls == []
    ev = [p for k, p in rig["audit"].events if k == "leak.blocked"]
    assert len(ev) == 1 and NAME not in repr(rig["audit"].events)
    assert rig["budget"].spent_run("run-1") == 0  # blocked before any reservation


def test_pattern_hits_in_tool_definitions_and_schemas_are_scanned_too(rig: dict[str, Any]) -> None:
    from ella_llm import ToolDef

    bad = ToolDef("t", "look up jane.doe@example.org", {"type": "object"})
    with pytest.raises(LeakBlocked):
        guard(rig).complete(req(tools=(bad,)))
    with pytest.raises(LeakBlocked):
        guard(rig).complete(req(json_schema={"description": "card 4111 1111 1111 1111"}))


def test_a_cloud_tier_without_a_scanner_or_budget_is_refused(rig: dict[str, Any]) -> None:
    g = GuardedChatModel(Echo(), DEP, rig["router"], budget=rig["budget"], pricing=Pricing(1, 1))
    with pytest.raises(PolicyDenied, match="scanner"):
        g.complete(req())
    g2 = GuardedChatModel(Echo(), DEP, rig["router"], scanner=OutboundScanner(rig["case"]))
    with pytest.raises(BudgetExceeded, match="no budget"):
        g2.complete(req())


def test_routing_denies_a_raw_label_to_a_cloud_tier_with_the_reason_in_the_audit(
    rig: dict[str, Any],
) -> None:
    inner = Echo()
    with pytest.raises(PolicyDenied, match="raw"):
        guard(rig, inner).complete(req(label="raw"))
    assert inner.calls == 0
    denied = [p for k, p in rig["audit"].events if k == "llm.route" and not p["allowed"]]
    assert denied and "raw" in denied[0]["reason"]


def test_budget_stops_the_call_before_it_is_made(rig: dict[str, Any]) -> None:
    inner = Echo()
    tight = GuardedChatModel(
        inner, DEP, rig["router"], scanner=OutboundScanner(rig["case"]),
        budget=Budget(Path(rig["budget"]._db.execute("PRAGMA database_list").fetchone()[2]).with_name("tight.sqlite"), BudgetPolicy(0.0001, 1.0)),
        pricing=Pricing(2.0, 10.0),
    )  # fmt: skip
    with pytest.raises(BudgetExceeded, match="per-run"):
        tight.complete(req())
    assert inner.calls == 0


def test_a_failed_call_releases_its_reservation(rig: dict[str, Any]) -> None:
    class Boom(Echo):
        def complete(self, request: ChatRequest) -> ChatResponse:
            raise RuntimeError("provider down")

    with pytest.raises(RuntimeError):
        guard(rig, Boom()).complete(req())
    assert rig["budget"].spent_run("run-1") == 0


def test_a_model_that_returns_a_known_value_or_an_identifier_is_stopped_and_flagged(
    rig: dict[str, Any],
) -> None:
    with pytest.raises(LeakBlocked):
        guard(rig, Echo(f'{{"text": "that is {NAME}"}}')).complete(req())
    with pytest.raises(LeakBlocked):
        guard(rig, Echo('{"text": "write to jane.doe@example.org"}')).complete(req())
    assert [c.flags for c in rig["rec"].record.calls] == [["output_leak"], ["output_leak"]]


def test_provider_model_drift_suspends_the_deployment(rig: dict[str, Any]) -> None:
    g = guard(rig, Echo(provider_model="reference-model-2"))
    with pytest.raises(ModelDrift):
        g.complete(req())
    assert rig["reg"].state("gw") == "suspended"
    with pytest.raises(PolicyDenied, match="suspended"):
        guard(rig).complete(req())
    assert rig["rec"].record.calls[0].flags == ["model_drift"]


def test_kill_switch_takes_effect_on_the_next_call(rig: dict[str, Any]) -> None:
    g = guard(rig)
    g.complete(req())
    rig["reg"].disable("gw", "incident", "owner")
    with pytest.raises(PolicyDenied, match="disabled"):
        g.complete(req())


def test_streaming_goes_through_the_same_checks(rig: dict[str, Any]) -> None:
    g = guard(rig)
    evs = list(g.stream(req()))
    assert evs[-1].kind == "done" and rig["rec"].record.calls[0].usage["output_tokens"] == 20
    with pytest.raises(LeakBlocked):
        list(g.stream(req(f'{{"task": "compose_answer", "n": "{NAME}"}}')))
    inner = Echo()
    inner.stream = lambda r: (_ for _ in ()).throw(RuntimeError("broke"))  # type: ignore[method-assign]
    with pytest.raises(RuntimeError):
        list(guard(rig, inner).stream(req()))
    assert rig["budget"].spent_today() == pytest.approx(rig["rec"].record.calls[0].cost_usd or 0)


def test_a_t0_deployment_needs_no_scanner_but_keeps_the_rest(
    tmp_path: Path, report_body: dict[str, Any]
) -> None:
    t0 = Deployment("local", "m", "T0", "local", "localhost", "", "none", "p")
    reg = AdmissionRegistry(tmp_path / "a.sqlite", Secret("k" * 40))
    body = {**report_body, "deployment": t0.fingerprint()}
    rep = reg.store(body, "engineer")
    reg.approve(rep.report_id, "owner")
    reg.enable(t0, "owner")
    g = GuardedChatModel(FakeChatModel(lambda r: '{"ok": 1}', "m"), t0, Router(reg))
    assert (
        g.complete(
            ChatRequest(
                (ChatMessage("user", '{"task": "compose_answer"}'),),
                prompt_version="ask/v1",
                label="raw",
            )
        ).content
        == '{"ok": 1}'
    )


def test_no_credential_reaches_the_record(rig: dict[str, Any]) -> None:
    guard(rig).complete(req())
    blob = json.dumps(rig["rec"].record.to_dict())
    assert "Authorization" not in blob and "api_key" not in blob.lower()
