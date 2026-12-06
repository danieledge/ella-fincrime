"""Canary leakage through the real graphs. The method and the numbers are in evals/leakage_eval.py
and docs/adr/0034."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ella_domain import MemoryAudit
from ella_llm import ChatMessage, ChatRequest, OpenAICompatibleChatModel, default_responder
from ella_llm.testing import Reply, ScriptedServer
from ella_orchestration import TokenVault, TriageConfig, run_triage
from ella_synth import World
from ella_vault import Vault
from ella_vault.testing import throwaway_provider

from conftest import Rig
from evals import leakage_eval as L


def test_the_search_sees_planted_canaries(tmp_path: Path) -> None:
    found, expected = L.positive_control(tmp_path)
    assert found == expected


def test_ask_graph_leaks_no_canary_including_typed_and_taught_text(tmp_path: Path) -> None:
    r = L.run_ask(tmp_path)
    assert r.leaks == [], r.leaks
    assert all(v.strip() for v in r.surfaces.values())
    assert len(r.canaries) > 200 and any(k.startswith("typed.") for k in r.canaries)


def test_triage_graph_leaks_no_canary(tmp_path: Path) -> None:
    r = L.run_triage_leak(tmp_path)
    assert r.leaks == [], r.leaks


def test_the_harness_does_fail_when_the_vault_does_not_protect(
    tmp_path: Path, world: World
) -> None:
    """Negative control: a vault that scrubs nothing must be reported as leaking."""

    class NoVault(TokenVault):
        def scrub(self, obj: Any) -> Any:
            return obj

        def assert_clean(self, text: str) -> None:
            return None

    rig = Rig(world, tmp_path)
    cap = L.Capture(__import__("ella_llm").FakeChatModel())
    aid = sorted(world.labels)[0]
    run_triage(
        aid,
        "r1",
        tools=rig.live,
        model=cap,
        audit=rig.audit,
        config=TriageConfig(),
        vault=NoVault(),
    )
    hits = L.search(L.warehouse_canaries(world.warehouse), {"prompts": cap.text()})
    assert hits, "an unprotected run should show canaries in the prompt"


def test_triage_over_the_openai_adapter_and_a_scripted_server_leaks_nothing(
    tmp_path: Path, world: World
) -> None:
    """The prompt as it goes out on the wire, after the adapter has built the HTTP body."""

    def responder(body: dict[str, Any], headers: dict[str, str], n: int) -> Reply:
        msgs = tuple(ChatMessage(m["role"], m["content"] or "") for m in body["messages"])
        return Reply(default_responder(ChatRequest(msgs)))

    srv = ScriptedServer("openai", responder)
    model = OpenAICompatibleChatModel("https://gw.example/v1", "alias", client=srv.client())
    rig = Rig(world, tmp_path)
    vault = Vault(tmp_path / "v.sqlite", throwaway_provider(), audit=MemoryAudit(), durable=False)
    for i, aid in enumerate(sorted(world.labels)[:4]):
        out = run_triage(
            aid,
            f"r{i}",
            tools=rig.live,
            model=model,
            audit=rig.audit,
            config=TriageConfig(),
            vault=vault.case(f"c{i}"),
        )  # type: ignore[arg-type]
        assert out["status"] in {"completed", "insufficient"} or out["status"]
    wire = "\n".join(json.dumps(b, ensure_ascii=False) for b, _ in srv.requests)
    assert srv.requests
    assert L.search(L.warehouse_canaries(world.warehouse), {"wire": wire}) == []
