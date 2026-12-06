"""E0.3 exit milestone: 20+ synthetic alerts triaged, every claim cited, replay exact."""

from __future__ import annotations

from collections import Counter

from ella_domain import canonical_json
from ella_llm import FakeChatModel
from ella_orchestration import TriageConfig, run_triage
from ella_synth import World

from conftest import Rig, file_sha256


def triage_all(rig: Rig, world: World) -> dict[str, dict]:  # type: ignore[type-arg]
    return {
        aid: run_triage(
            aid,
            f"run-{aid}",
            tools=rig.live,
            model=FakeChatModel(),
            audit=rig.audit,
            config=TriageConfig(),
        )
        for aid in world.alert_ids
    }


def test_every_alert_is_triaged_and_every_claim_carries_evidence_ids(
    rig: Rig, world: World
) -> None:
    outs = triage_all(rig, world)
    assert len(outs) >= 20
    claims = [c for o in outs.values() for c in o["claims"]]
    assert len(claims) >= 60
    assert all(c["evidence_ids"] for c in claims)  # 100%
    assert all(c["verification"] == "verified" for c in claims)
    for o in outs.values():
        ids = {e["evidence_id"] for e in o["evidence"]}
        assert {e for c in o["claims"] for e in c["evidence_ids"]} <= ids
        assert o["status"] == "completed" and not o["recommendation"]["gaps"]
    assert rig.audit.verify().ok


def test_dispositions_match_the_synthetic_ground_truth(rig: Rig, world: World) -> None:
    outs = triage_all(rig, world)
    got = {a: o["recommendation"]["disposition"] for a, o in outs.items()}
    want = {a: v["expected_disposition"] for a, v in world.labels.items()}
    wrong = {a: (got[a], want[a], world.labels[a]["scenario"]) for a in got if got[a] != want[a]}
    assert not wrong, wrong
    assert Counter(want.values()) == {"ESCALATE": 15, "CLOSE_FALSE_POSITIVE": 8}


def test_replay_reproduces_every_stored_output_byte_for_byte(rig: Rig, world: World) -> None:
    from ella_domain import MemoryAudit

    outs = triage_all(rig, world)
    for aid, stored in outs.items():
        again = run_triage(
            aid,
            f"run-{aid}",
            tools=rig.replay,
            model=FakeChatModel(),
            audit=MemoryAudit(),
            config=TriageConfig(),
        )
        assert canonical_json(again) == canonical_json(stored)


def test_triage_never_touches_the_sources(rig: Rig, world: World) -> None:
    before = {p: file_sha256(p) for p in [world.warehouse, *world.feed_dir.iterdir()]}
    triage_all(rig, world)
    assert {p: file_sha256(p) for p in before} == before


def test_audit_chain_records_the_run(rig: Rig, world: World) -> None:
    triage_all(rig, world)
    kinds = Counter(e["kind"] for e in rig.audit.events())
    assert kinds["tool.call"] >= 20 * 5 and kinds["recommendation.issued"] == len(world.alert_ids)
    assert not {"sql.denied", "driver.write_blocked", "egress.denied", "tool.denied"} & set(kinds)
    call = next(e for e in rig.audit.events("tool.call"))
    assert (
        call["payload"]["evidence_id"].startswith("EV-")
        and len(call["payload"]["content_hash"]) == 64
    )
