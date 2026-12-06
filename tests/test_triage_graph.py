"""Graph-level tests: shape, determinism of indicators, citation loop, tokenisation, floors."""

from __future__ import annotations

import json
import re
from typing import Any

import pytest
from ella_domain import IndicatorInput, MemoryAudit, canonical_json
from ella_domain.indicators import evaluate
from ella_llm import ChatRequest, FakeChatModel, default_responder
from ella_orchestration import (
    LeakError,
    TokenVault,
    TriageConfig,
    TriageError,
    build_triage_graph,
    run_triage,
)
from ella_orchestration.state import TriageContext
from ella_synth import World

from conftest import Rig

NODES = {
    "load_alert",
    "gather_evidence",
    "compute_indicators",
    "draft_recommendation",
    "check_citations",
    "finalise",
}


def alert_of(world: World, kind: str, scenario: str | None = None) -> str:
    for aid, lab in sorted(world.labels.items()):
        if lab["kind"] == kind and (scenario is None or lab["scenario"] == scenario):
            return aid
    raise AssertionError("no such alert")


def run(
    rig: Rig, alert_id: str, model: FakeChatModel | None = None, run_id: str = "run-1", **cfg: Any
) -> dict[str, Any]:
    return run_triage(
        alert_id,
        run_id,
        tools=rig.live,
        model=model or FakeChatModel(),
        audit=rig.audit,
        config=TriageConfig(**cfg),
    )


def test_graph_has_exactly_the_six_nodes_in_order() -> None:
    g = build_triage_graph().get_graph()
    assert {n for n in g.nodes} - {"__start__", "__end__"} == NODES
    edges = {(e.source, e.target) for e in g.edges}
    assert ("check_citations", "draft_recommendation") in edges  # the bounded loop
    assert ("check_citations", "finalise") in edges
    assert ("load_alert", "gather_evidence") in edges and ("finalise", "__end__") in edges


def test_true_positive_is_escalated_with_cited_evidence(rig: Rig, world: World) -> None:
    out = run(rig, alert_of(world, "true_positive", "WATCHLIST-PAYMENT"))
    rec = out["recommendation"]
    assert rec["disposition"] == "ESCALATE" and out["status"] == "completed"
    assert "IND-WATCH-01" in rec["indicator_hit_ids"]
    assert out["claims"] and all(c["evidence_ids"] for c in out["claims"])
    assert all(c["verification"] == "verified" for c in out["claims"])
    ids = {e["evidence_id"] for e in out["evidence"]}
    assert {e for c in out["claims"] for e in c["evidence_ids"]} <= ids
    assert all(rig.ledger.verify(e) for e in ids)


def test_hard_negative_is_closed_only_because_of_a_verified_mitigating_claim(
    rig: Rig, world: World
) -> None:
    out = run(rig, alert_of(world, "hard_negative", "STRUCT-CASH"))
    rec = out["recommendation"]
    assert rec["disposition"] == "CLOSE_FALSE_POSITIVE" and rec["mitigating_claim_ids"]
    assert any(
        h["indicator_id"] == "IND-STRUCT-01" for h in out["indicator_hits"]
    )  # it did look suspicious


def test_indicators_come_from_code_not_the_model(rig: Rig, world: World) -> None:
    aid = alert_of(world, "true_positive", "STRUCT-CASH")

    def lying(req: ChatRequest) -> str:
        return json.dumps({"claims": [], "proposed_disposition": "CLOSE_FALSE_POSITIVE"})

    liar = run(rig, aid, FakeChatModel(lying), run_id="r-liar")
    honest = run(rig, aid, FakeChatModel(), run_id="r-honest")

    def strip(o: dict[str, Any]) -> list[dict[str, Any]]:
        return [{k: v for k, v in h.items() if k != "evidence_ids"} for h in o["indicator_hits"]]

    assert strip(liar) == strip(honest) and strip(honest)  # same hits whatever the model says
    # and the model's CLOSE with no claims does not survive
    assert liar["recommendation"]["disposition"] == "INSUFFICIENT_EVIDENCE"
    # recompute by hand from the stored snapshots
    roles = {e["tool"]: e["evidence_id"] for e in honest["evidence"]}
    inp = IndicatorInput(
        "2026-06-15",
        "2026-06-28",
        rig.ledger.snapshot(roles["get_customer"])[0],
        rig.ledger.snapshot(roles["search_transactions"]),
        None,
        None,
        None,
        {"kyc": roles["get_customer"], "transactions": roles["search_transactions"]},
    )
    assert "IND-STRUCT-01" in [h.indicator_id for h in evaluate(inp).hits]


# ---- citation checker and the bounded loop ------------------------------------------------


def draft(model_claims: list[dict[str, Any]], disposition: str = "ESCALATE"):  # type: ignore[no-untyped-def]
    return lambda req: json.dumps({"claims": model_claims, "proposed_disposition": disposition})


def test_uncited_claim_is_rejected_then_repaired(rig: Rig, world: World) -> None:
    calls = {"n": 0}

    def flaky(req: ChatRequest) -> str:
        calls["n"] += 1
        good = json.loads(default_responder(req))
        if calls["n"] == 1:
            good["claims"][0]["evidence_ids"] = []  # first draft drops the citation
        return json.dumps(good)

    out = run(rig, alert_of(world, "true_positive", "STRUCT-CASH"), FakeChatModel(flaky))
    assert calls["n"] == 2 and out["repair_rounds"] == 1 and out["status"] == "completed"
    first = out["guard_events"][0]
    assert first["failures"][0]["reason"] == "no evidence ids"
    assert all(c["evidence_ids"] and c["verification"] == "verified" for c in out["claims"])


def test_repair_feedback_reaches_the_model(rig: Rig, world: World) -> None:
    model = FakeChatModel(
        lambda r: json.dumps(
            {
                "claims": [{"id": "C1", "text": "x", "kind": "existence", "evidence_ids": []}],
                "proposed_disposition": "ESCALATE",
            }
        )
    )
    run(rig, alert_of(world, "true_positive"), model, max_repair_rounds=1)
    assert "rejected_claims_to_fix" in model.requests[1].messages[-1].content
    assert "no evidence ids" in model.requests[1].messages[-1].content
    assert "no evidence ids" not in model.requests[0].messages[-1].content


def test_loop_is_bounded_then_marks_needs_human(rig: Rig, world: World) -> None:
    model = FakeChatModel(
        lambda r: json.dumps(
            {
                "claims": [{"id": "C1", "text": "x", "kind": "existence", "evidence_ids": []}],
                "proposed_disposition": "CLOSE_FALSE_POSITIVE",
            }
        )
    )
    out = run(rig, alert_of(world, "hard_negative"), model, max_repair_rounds=2)
    assert len(model.requests) == 3  # one draft plus two repairs, then stop
    assert out["repair_rounds"] == 2 and out["status"] == "needs_human"
    rec = out["recommendation"]
    assert (
        rec["needs_human"]
        and rec["disposition"] == "INSUFFICIENT_EVIDENCE"
        and rec["floor_applied"] == ["F4"]
    )
    assert [c["verification"] for c in out["claims"]] == ["removed"]
    assert rec["rationale_claim_ids"] == []


@pytest.mark.parametrize(
    ("mutate", "reason"),
    [
        (lambda c: c.update(evidence_ids=["EV-doesnotexist00"]), "invalid evidence id"),
        (
            lambda c: c.update(text=c["text"].replace("ACCT_1", "ACCT_99")),
            "not found in cited evidence",
        ),
        (lambda c: c.update(derivation=None), "no derivation"),
        (lambda c: c["derivation"].update(value=c["derivation"]["value"] + 1), "does not match"),
        (
            lambda c: c.update(text=c["text"] + " Also 12345 other things."),
            "not in the indicator metrics",
        ),
        (lambda c: c.update(polarity="mitigates"), "polarity differs"),
        (lambda c: c["derivation"].update(indicator_id="IND-NOPE-99"), "did not fire"),
    ],
)
def test_citation_checker_rejects_bad_claims(
    rig: Rig, world: World, mutate: Any, reason: str
) -> None:
    def once_bad(req: ChatRequest) -> str:
        d = json.loads(default_responder(req))
        mutate(d["claims"][0])
        return json.dumps(d)

    model = FakeChatModel(once_bad)
    out = run(rig, alert_of(world, "true_positive", "STRUCT-CASH"), model, max_repair_rounds=0)
    assert out["status"] == "needs_human"
    assert reason in out["guard_events"][0]["failures"][0]["reason"]
    assert out["claims"][0]["verification"] == "removed"


def test_evidence_from_another_run_cannot_be_cited(rig: Rig, world: World) -> None:
    other = run(rig, alert_of(world, "true_positive", "STRUCT-CASH"), run_id="other-run")
    foreign = other["evidence"][0]["evidence_id"]

    def steal(req: ChatRequest) -> str:
        d = json.loads(default_responder(req))
        d["claims"][0]["evidence_ids"] = [foreign]
        return json.dumps(d)

    out = run(
        rig,
        alert_of(world, "true_positive", "STRUCT-CASH"),
        FakeChatModel(steal),
        run_id="this-run",
        max_repair_rounds=0,
    )
    assert out["guard_events"][0]["failures"][0]["reason"].startswith("invalid evidence id")


def test_tampered_snapshot_fails_the_citation_check(rig: Rig, world: World) -> None:
    import sqlite3

    aid = alert_of(world, "true_positive", "STRUCT-CASH")

    def tamper(req: ChatRequest) -> str:
        db = sqlite3.connect(rig.tmp / "evidence.sqlite", isolation_level=None)
        db.execute("DROP TRIGGER IF EXISTS evidence_no_update")
        db.execute("UPDATE evidence SET snapshot = '[]' WHERE tool = 'search_transactions'")
        return default_responder(req)

    out = run(rig, aid, FakeChatModel(tamper), max_repair_rounds=0)
    assert out["status"] == "needs_human"
    assert "invalid evidence id" in out["guard_events"][0]["failures"][0]["reason"]


def test_garbage_model_output_is_handled(rig: Rig, world: World) -> None:
    out = run(
        rig,
        alert_of(world, "true_positive"),
        FakeChatModel(lambda r: "not json"),
        max_repair_rounds=1,
    )
    assert out["status"] == "needs_human"
    assert out["guard_events"][0] == {
        "gate": "G5",
        "round": 1,
        "result": "schema_failed",
        "error": "JSONDecodeError",
    }


# ---- floors and coverage -------------------------------------------------------------------


def test_missing_screening_evidence_blocks_close(world: World, tmp_path: Any) -> None:
    allow = {
        "get_alert",
        "get_customer",
        "search_transactions",
        "aggregate_transactions",
    }  # no watchlist tool
    rig = Rig(world, tmp_path, allow=allow)
    out = run(rig, alert_of(world, "hard_negative", "STRUCT-CASH"))
    rec = out["recommendation"]
    assert out["coverage"]["screening"] == "failed"
    assert (
        rec["proposed_disposition"] == "CLOSE_FALSE_POSITIVE"
        and rec["disposition"] == "INSUFFICIENT_EVIDENCE"
    )
    assert rec["floor_applied"] == ["F3"]
    assert "evidence not obtained: screening" in rec["gaps"]
    assert "tool.denied" in [e["kind"] for e in rig.audit.events()]


def test_unknown_alert_fails_the_run(rig: Rig) -> None:
    with pytest.raises(TriageError):
        run(rig, "ALT-9999")


# ---- tokenisation --------------------------------------------------------------------------


def raw_values(rig: Rig, world: World, alert_id: str) -> list[str]:
    from ella_connector_sdk import GetRequest, SearchRequest

    a = rig.files.get(GetRequest(dataset="alerts", key=alert_id)).rows[0]
    cust = rig.sql.get(GetRequest(dataset="customers", key=a["customer_id"])).rows[0]
    txs = rig.sql.search(SearchRequest(dataset="transactions", limit=500)).rows
    names = {cust["name"]} | {
        t["counterparty_name"] for t in txs if t["account_id"] == a["account_id"]
    }
    ids = {a["customer_id"], a["account_id"]} | {
        t["counterparty_id"] for t in txs if t["account_id"] == a["account_id"]
    }
    return sorted(names | ids)


def test_raw_names_and_ids_never_appear_in_the_prompt(rig: Rig, world: World) -> None:
    for kind, scenario in (
        ("true_positive", "WATCHLIST-PAYMENT"),
        ("hard_negative", "RAPID-MOVEMENT"),
        ("true_positive", "HIGH-RISK-GEO"),
    ):
        aid = alert_of(world, kind, scenario)
        model = FakeChatModel()  # records every request: this is the prompt-capture model
        run(rig, aid, model, run_id=f"tok-{aid}")
        prompt = model.all_prompt_text()
        raws = raw_values(rig, world, aid)
        assert len(raws) > 5
        for raw in raws:
            assert raw not in prompt, f"{raw!r} leaked into the prompt"
        assert re.search(r"PERSON_1|ORG_1", prompt) and "ACCT_1" in prompt and "CPTY_1" in prompt
        assert not re.search(r"\b(CUST|ACC|CP)-\d{4}\b", prompt)


def test_the_alert_narrative_is_withheld_when_no_redactor_is_approved(
    rig: Rig, world: World
) -> None:
    """Free text is withheld by default (docs/adr/0040); tests/test_free_text_policy.py covers
    the qualified case."""
    aid = alert_of(world, "true_positive", "STRUCT-CASH")
    model = FakeChatModel()
    out = run(rig, aid, model)
    from ella_connector_sdk import GetRequest

    a = rig.files.get(GetRequest(dataset="alerts", key=aid)).rows[0]
    name = rig.sql.get(GetRequest(dataset="customers", key=a["customer_id"])).rows[0]["name"]
    assert name in a["narrative"]  # the source narrative does carry the name
    payload = json.loads(model.requests[0].messages[-1].content)
    assert name not in payload["alert"]["narrative"]
    assert "free text withheld: no approved redactor" in payload["alert"]["narrative"]
    assert out["free_text"]["notices"][0]["code"] == "free_text_withheld"


def test_leak_scanner_fails_closed_and_the_model_is_never_called(rig: Rig, world: World) -> None:
    class Leaky(TokenVault):
        def scrub(self, obj: Any) -> Any:  # a broken scrubber
            return obj

    model = FakeChatModel()
    aid = alert_of(world, "true_positive")
    ctx = TriageContext(
        tools=rig.live, model=model, audit=MemoryAudit(), vault=Leaky(), config=TriageConfig()
    )
    with pytest.raises(LeakError):
        build_triage_graph().invoke(
            {"run_id": "r", "alert_id": aid, "guard_events": [], "evidence_refs": []}, context=ctx
        )
    assert model.requests == []


def test_vault_roundtrip_and_backstop() -> None:
    v = TokenVault()
    t = v.token("PERSON", "Jane Roe")
    assert t == "PERSON_1" and v.token("PERSON", "Jane Roe") == t
    assert v.scrub({"a": ["hello Jane Roe"]}) == {"a": ["hello PERSON_1"]}
    assert v.rehydrate("see PERSON_1") == "see Jane Roe"
    with pytest.raises(LeakError):
        v.assert_clean("Jane Roe")
    with pytest.raises(LeakError):
        v.assert_clean("account ACC-0007")  # id-shaped, never registered


# ---- determinism ---------------------------------------------------------------------------


def test_same_inputs_give_byte_identical_output(world: World, tmp_path: Any) -> None:
    aid = alert_of(world, "true_positive", "RAPID-MOVEMENT")
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    a, b = Rig(world, tmp_path / "a"), Rig(world, tmp_path / "b")
    oa = run(a, aid, run_id="same")
    ob = run(b, aid, run_id="same")
    assert canonical_json(oa) == canonical_json(ob)
    oc = run(a, aid, run_id="different")
    assert oc["recommendation"]["disposition"] == oa["recommendation"]["disposition"]
    assert canonical_json(oc) != canonical_json(oa)  # evidence ids carry the run id
