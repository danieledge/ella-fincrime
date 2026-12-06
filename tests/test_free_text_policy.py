"""Free text through the ask and triage paths (docs/adr/0040 to 0043).

Two states are tested: no qualifying redactor (the default), where a name that is in no list
must never reach the model, and a qualified pipeline, where the behaviour on the held-out
corpus is what the evaluation reports.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from ella_domain import MemoryAudit
from ella_llm import (
    ChatMessage,
    ChatRequest,
    FakeChatModel,
    PolicyDenied,
    RecordingChatModel,
    ReplayChatModel,
    RunRecorder,
)
from ella_llm.errors import ReplayMismatch
from ella_orchestration import TokenVault, TriageConfig, run_triage
from ella_synth import World, generate
from ella_tools.query.handles import mask_rows, summarise
from ella_vault import (
    CapsWordRedactor,
    FreeTextGate,
    PatternRedactor,
    RedactionPipeline,
    ReleaseGate,
    ScriptRedactor,
    Vault,
)
from ella_vault.corpus2 import build_corpus
from ella_vault.freetext_eval import evaluate, qualify
from ella_vault.testing import throwaway_provider

from conftest import Rig

CANARY = "Zyxwen Quorthal"  # in no list, matches no pattern
NARRATIVE = f"Rule STRUCT-CASH fired. The customer said the cash came from {CANARY}, a cousin."


def union() -> RedactionPipeline:
    return RedactionPipeline([PatternRedactor(), ScriptRedactor(), CapsWordRedactor()])


@pytest.fixture(scope="module")
def open_gate() -> FreeTextGate:
    return FreeTextGate(
        union(), qualify(union(), n=500), ReleaseGate(min_recall={"NAME": 0.5}, min_samples=200)
    )


class Capture(FakeChatModel):
    def prompts(self) -> str:
        return "\n".join(m.content for r in self.requests for m in r.messages)


@pytest.fixture
def planted(tmp_path: Path) -> tuple[World, Rig]:
    """A synthetic world whose first alert's narrative names the canary."""
    world = generate(tmp_path / "synth", seed=7)
    (tmp_path / "rig").mkdir()
    rig = Rig(world, tmp_path / "rig")
    return world, rig


def plant(world: World, text: str) -> str:
    """Rewrite the narrative of the first alert in the file-drop feed."""
    f = world.feed_dir / "tm_alerts.json"
    doc = json.loads(f.read_text())
    aid = sorted(world.labels)[0]
    for r in doc["records"]:
        if r["alert_id"] == aid:
            r["narrative"] = text
    f.chmod(0o644)  # the synthetic feed is written read-only
    f.write_text(json.dumps(doc))
    return aid


def run(
    rig: Rig, aid: str, model: FakeChatModel, vault: TokenVault | Any = None, **kw: Any
) -> dict[str, Any]:
    return run_triage(aid, "r1", tools=rig.live, model=model, audit=MemoryAudit(),
                      config=TriageConfig(), vault=vault, **kw)  # fmt: skip


def test_default_triage_never_sends_the_canary_and_says_so(planted: tuple[World, Rig]) -> None:
    world, rig = planted
    aid = plant(world, NARRATIVE)
    model = Capture()
    out = run(rig, aid, model)
    assert "Quorthal" not in model.prompts() and "Zyxwen" not in model.prompts()
    ft = out["free_text"]
    assert ft["status"]["qualified"] is False
    by_source = {n["source"]: n for n in ft["notices"]}
    assert (
        "alert.narrative" in by_source
    )  # and the same text again inside the alert's evidence view
    assert {n["code"] for n in ft["notices"]} == {"free_text_withheld"}
    assert {n["reason"] for n in ft["notices"]} == {"free text withheld: no approved redactor"}
    assert CANARY not in json.dumps(out)


def test_default_triage_through_the_case_vault_is_the_same(
    planted: tuple[World, Rig], tmp_path: Path
) -> None:
    world, rig = planted
    aid = plant(world, NARRATIVE)
    vault = Vault(tmp_path / "v.sqlite", throwaway_provider(), audit=MemoryAudit(), durable=False)
    model = Capture()
    out = run(rig, aid, model, vault.case("t1"))
    assert "Quorthal" not in model.prompts()
    assert {n["code"] for n in out["free_text"]["notices"]} == {"free_text_withheld"}
    # the model call is labelled with what the prompt carries: no redacted text, so tokenised
    assert all(r.label == "tokenised" for r in model.requests)


def test_qualified_triage_redacts_the_canary_and_labels_the_request(
    planted: tuple[World, Rig], tmp_path: Path, open_gate: FreeTextGate
) -> None:
    world, rig = planted
    aid = plant(world, NARRATIVE)
    vault = Vault(
        tmp_path / "v.sqlite",
        throwaway_provider(),
        audit=MemoryAudit(),
        durable=False,
        free_text=open_gate,
    )
    model = Capture()
    out = run(rig, aid, model, vault.case("t1"))
    assert "Quorthal" not in model.prompts() and "Zyxwen" not in model.prompts()
    notices = {n["source"]: n for n in out["free_text"]["notices"]}
    assert {n["code"] for n in notices.values()} == {"free_text_redacted"}
    # the evidence view meets the name first and the vault knows it by the time the alert's own
    # narrative is processed, so the count of pipeline hits is on whichever came first
    assert sum(n["replaced"].get("NAME", 0) for n in notices.values()) >= 1
    assert out["free_text"]["status"]["qualified"] is True
    assert {r.label for r in model.requests} == {"freetext_scrubbed"}


def test_router_denies_redacted_free_text_to_the_cloud_unless_the_gate_is_open(
    open_gate: FreeTextGate,
) -> None:
    from ella_llm import Deployment, RoutePolicy, Router

    class Admitted:
        def is_admitted(self, d: Deployment, task: str) -> tuple[bool, str]:
            return True, "ok"

    t1 = Deployment("gw", "alias", "T1", "gateway", "gw.example", region="eu", retention="zero")
    closed = Router(Admitted(), RoutePolicy())
    d = closed.decide(t1, "freetext_scrubbed", "triage.draft")
    assert not d.allowed and "free text withheld: no approved redactor" in d.reason
    assert closed.decide(t1, "tokenised", "triage.draft").allowed
    opened = Router(Admitted(), RoutePolicy(free_text=open_gate))
    assert opened.decide(t1, "freetext_scrubbed", "triage.draft").allowed
    # a gate that was opened and then had its pipeline changed is closed again
    stale = FreeTextGate(
        RedactionPipeline([PatternRedactor()]), open_gate.qualification, open_gate.release
    )
    assert (
        not Router(Admitted(), RoutePolicy(free_text=stale))
        .decide(t1, "freetext_scrubbed", "x")
        .allowed
    )
    assert PolicyDenied  # the guard raises this on a denial (tests/test_guard in ella-llm)


def test_the_run_record_keeps_the_policy_and_replay_notices_a_changed_policy(
    planted: tuple[World, Rig], open_gate: FreeTextGate
) -> None:
    world, rig = planted
    aid = plant(world, NARRATIVE)
    rec = RunRecorder("r1", "triage")
    live = RecordingChatModel(FakeChatModel(), rec)
    out = run(rig, aid, live)
    rec.set_free_text(out["free_text"])
    record = rec.record
    assert record.free_text["status"]["qualified"] is False
    assert "alert.narrative" in {n["source"] for n in record.free_text["notices"]}
    assert "Quorthal" not in json.dumps(record.to_dict())
    # replay under the same policy serves the stored answers
    again = ReplayChatModel(record, TokenVault().free_text_status())
    run(rig, aid, again)
    assert again.finished()
    # replay under a pipeline that is now qualified builds a different prompt: stop, and say why
    v2 = TokenVault()
    v2.free_text_gate = open_gate
    stale = ReplayChatModel(record, v2.free_text_status())
    with pytest.raises(ReplayMismatch, match="free-text pipeline"):
        run(rig, aid, stale, v2)


def test_ask_tool_rows_hide_free_text_columns_by_default() -> None:
    schema = [
        {"name": "txn_id", "role": "id", "type": "text", "surrogate": ""},
        {"name": "description", "role": "text", "type": "text", "surrogate": ""},
        {"name": "note", "role": "dimension", "type": "text", "surrogate": ""},
        {"name": "amount", "role": "measure", "type": "number", "surrogate": ""},
    ]
    rows = [
        {"txn_id": "t1", "description": f"gift to {CANARY}", "note": f"{CANARY} rang", "amount": 5}
    ]
    v = TokenVault()
    out = mask_rows(rows, schema, v)
    assert CANARY not in json.dumps(out) and out[0]["amount"] == 5
    assert "free text withheld" in out[0]["description"] and "free text withheld" in out[0]["note"]
    s = summarise(rows, schema, v)
    assert CANARY not in json.dumps(s)
    assert {n["source"] for n in v.free_text_notices()} == {"rows.description", "rows.note"}


def test_ask_payload_notes_never_reach_the_prompt_without_a_redactor() -> None:
    from ella_orchestration import ask_nodes

    class Ctx:
        vault = TokenVault()
        config = type("C", (), {"prompt_version": "ask/v1"})()

        def __init__(self) -> None:
            self.sent: list[ChatRequest] = []

            class M:
                model_id = "fake"

                def complete(inner, req: ChatRequest) -> Any:
                    self.sent.append(req)
                    from ella_llm import ChatResponse

                    return ChatResponse("{}", "fake")

            self.model = M()

    c = Ctx()
    ask_nodes._json(c, "understand_request", question="how many?", note=f"analyst said {CANARY}")  # type: ignore[arg-type]
    text = "\n".join(m.content for r in c.sent for m in r.messages)
    assert "Quorthal" not in text and "free text withheld" in text


# ---- measured behaviour matches the report --------------------------------------------------
def test_qualified_pipeline_behaves_as_measured(tmp_path: Path, open_gate: FreeTextGate) -> None:
    """Run the held-out corpus through the real gate and check the residual leak of unknown
    uncommon names against what `freetext_eval.evaluate` reports for the same documents."""
    docs = build_corpus(20261206, 500, "heldout")
    reported = evaluate("union", union(), docs, "heldout", tmp_path).leak["unknown:uncommon"]
    vault = Vault(
        tmp_path / "gate.sqlite",
        throwaway_provider(),
        audit=MemoryAudit(),
        durable=False,
        free_text=open_gate,
    )
    leaked = total = 0
    from ella_vault.textnorm import fold, words

    for i, d in enumerate(docs):
        case = vault.case(f"g{i}")
        for kind, raw in d.known_values:
            case.token(kind, raw)
        out = case.free_text(d.text, source="doc")
        out_words = {w for w, _, _ in words(fold(out)[0])}
        for s in d.spans:
            if s.kind == "NAME" and not s.known and s.pool in ("curated", "invented", "script"):
                ws = [w for w, _, _ in words(fold(s.value)[0]) if len(w) >= 3]
                total += 1
                leaked += any(w in out_words for w in ws)
    assert (leaked, total) == (reported.hits, reported.total)
    assert total > 300
    assert (
        leaked / total < 0.45
    )  # measured about 0.3 for this pipeline; far from the 0.85 of patterns alone


def test_no_canary_in_any_document_reaches_output_when_closed(tmp_path: Path) -> None:
    vault = Vault(tmp_path / "c.sqlite", throwaway_provider(), audit=MemoryAudit(), durable=False)
    docs = build_corpus(20261206, 200, "heldout")
    for i, d in enumerate(docs):
        case = vault.case(f"c{i}")
        out = case.scrub({"note": d.text})["note"]
        for s in d.spans:
            if s.kind == "NAME":
                assert s.value not in out
    conn = sqlite3.connect(":memory:")
    conn.close()
    _ = ChatMessage
