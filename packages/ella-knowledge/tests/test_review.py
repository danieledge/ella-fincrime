"""Review: accepting through the registry, approval rules, conflicts, bulk accept, re-ingest diff."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from ella_knowledge import (
    KnowledgeConflict,
    KnowledgeForbidden,
    KnowledgeInvalid,
    ScriptedKnowledgeModel,
)
from ella_knowledge.synthetic import corpus, variant_changed_view, variant_reformatted
from ella_synth import World

sys.path.insert(0, str(Path(__file__).parent))
from kbrig import ANN, BOB, CAROL, VIEWER, WHOLESALE, Rig


@pytest.fixture
def rig(world: World, tmp_path: Path) -> Rig:
    return Rig(world, tmp_path, ScriptedKnowledgeModel())


def test_accepting_creates_a_draft_or_review_version_never_an_active_one(rig: Rig) -> None:
    run = rig.run("agree")
    it = rig.item(run, WHOLESALE)
    done = rig.svc.accept(ANN, it.id)
    assert done.state == "accepted" and done.accepted_ref
    cv = rig.registry.store.get("shared", "", "wholesale_customer", 1)
    assert cv is not None and cv.status in ("draft", "in_review")
    assert cv.author == ANN.subject
    assert not any(v.status == "approved" for v in rig.registry.store.all())


def test_the_run_starter_cannot_approve_what_the_run_produced(rig: Rig) -> None:
    run = rig.run("agree")
    it = rig.item(run, WHOLESALE)
    with pytest.raises(KnowledgeForbidden):
        rig.svc.accept(ANN, it.id, approve=True)
    assert (
        rig.item(run, WHOLESALE).state == "pending" or rig.item(run, WHOLESALE).state == "accepted"
    )


def test_a_different_approver_can_approve(rig: Rig) -> None:
    run = rig.run("agree")
    it = rig.item(run, WHOLESALE)
    done = rig.svc.accept(CAROL, it.id, approve=True)
    cv = rig.registry.store.get("shared", "", "wholesale_customer", 1)
    assert cv is not None and cv.status == "approved" and done.accepted_ref


def test_a_viewer_cannot_accept_or_reject(rig: Rig) -> None:
    run = rig.run("agree")
    it = rig.item(run, WHOLESALE)
    with pytest.raises(KnowledgeForbidden):
        rig.svc.accept(VIEWER, it.id)
    with pytest.raises(KnowledgeForbidden):
        rig.svc.reject(VIEWER, it.id, "no")


def test_reject_needs_a_reason_and_is_final(rig: Rig) -> None:
    run = rig.run("agree")
    it = rig.item(run, WHOLESALE)
    with pytest.raises(KnowledgeInvalid):
        rig.svc.reject(ANN, it.id, " ")
    rig.svc.reject(ANN, it.id, "not a real segment")
    with pytest.raises(KnowledgeConflict):
        rig.svc.accept(ANN, it.id)


def test_conflicted_concept_stays_a_draft_until_the_owner_resolves(rig: Rig) -> None:
    run = rig.run("conflict")
    it = rig.item(run, WHOLESALE)
    with pytest.raises(KnowledgeConflict):
        rig.svc.accept(CAROL, it.id, approve=True)
    rig.svc.accept(ANN, it.id)
    cv = rig.registry.store.get("shared", "", "wholesale_customer", 1)
    assert cv is not None and cv.status == "draft"  # held: triage cannot use a draft
    (cf,) = rig.svc.store.conflicts(run.id)
    with pytest.raises(KnowledgeForbidden):
        rig.svc.resolve_conflict(ANN, cf.id, "code", "the view is right")
    rig.svc.resolve_conflict(CAROL, cf.id, "code", "segment code is the rule of record")
    cv = rig.registry.store.get("shared", "", "wholesale_customer", 1)
    assert cv is not None and cv.status == "in_review"
    assert "knowledge.conflict.resolved" in rig.kinds()


def test_resolving_for_the_document_keeps_triage_blocked(rig: Rig) -> None:
    run = rig.run("conflict")
    (cf,) = rig.svc.store.conflicts(run.id)
    out = rig.svc.resolve_conflict(CAROL, cf.id, "document", "turnover is intended")
    assert out.triage_blocked and "follow_up" in (out.resolution or {})


def test_edits_are_validated_and_marked_as_person_written(rig: Rig) -> None:
    run = rig.run("agree")
    it = rig.item(run, WHOLESALE)
    out = rig.svc.edit(
        ANN, it.id, {"label": "Wholesale customer", "description": "Business customers."}
    )
    assert out.drafted["description"] == "person" and not out.machine_drafted
    with pytest.raises(KnowledgeInvalid):
        rig.svc.edit(ANN, it.id, {"state": "accepted"})


def test_machine_drafted_text_is_labelled_in_the_registry(rig: Rig) -> None:
    run = rig.run("agree")
    it = rig.item(run, WHOLESALE)
    assert it.machine_drafted
    rig.svc.accept(ANN, it.id)
    cv = rig.registry.store.get("shared", "", "wholesale_customer", 1)
    assert cv is not None and cv.definition.description.startswith("[machine-drafted]")


def test_bulk_accept_needs_a_passed_qa_sample(rig: Rig) -> None:
    run = rig.run("agree")
    b = next(b for b in rig.svc.batches(run.id) if len(b.item_ids) >= 2)
    with pytest.raises(KnowledgeConflict):
        rig.svc.accept_batch(ANN, b.id)
    b = rig.svc.draw_sample(ANN, b.id, seed=5)
    assert b.sample_ids and b.seed == 5 and b.status == "sampled"
    assert rig.svc.draw_sample(ANN, b.id, seed=9).sample_ids == b.sample_ids  # frozen
    with pytest.raises(KnowledgeConflict):
        rig.svc.accept_batch(ANN, b.id)
    b = rig.svc.record_qa(ANN, b.id, [{"item_id": i, "verdict": "ok"} for i in b.sample_ids])
    assert b.status == "passed" and b.qa["passed"] and b.qa["seed"] == 5
    b = rig.svc.accept_batch(ANN, b.id)
    assert b.status == "accepted" and b.qa["accepted_items"] == len(b.item_ids)
    assert all(rig.svc.get_item(i).state == "accepted" for i in b.item_ids)


def test_a_failed_qa_sample_blocks_bulk_accept(rig: Rig) -> None:
    run = rig.run("agree")
    b = next(b for b in rig.svc.batches(run.id) if len(b.item_ids) >= 2)
    b = rig.svc.draw_sample(ANN, b.id, seed=1)
    reviews = [{"item_id": i, "verdict": "error", "note": "wrong"} for i in b.sample_ids]
    b = rig.svc.record_qa(ANN, b.id, reviews)
    assert b.status == "failed"
    with pytest.raises(KnowledgeConflict):
        rig.svc.accept_batch(ANN, b.id)
    assert all(rig.svc.get_item(i).tier == "B" for i in b.item_ids)


def test_only_tier_a_items_are_in_batches(rig: Rig) -> None:
    run = rig.run("conflict")
    for b in rig.svc.batches(run.id):
        for iid in b.item_ids:
            it = rig.svc.get_item(iid)
            assert it.tier == "A" and not it.conflict_ids
            assert (it.validation or {}).get("status") in ("ok", "skipped", None)


def test_qa_reviews_outside_the_sample_are_refused(rig: Rig) -> None:
    run = rig.run("agree")
    b = next(b for b in rig.svc.batches(run.id) if len(b.item_ids) >= 2)
    b = rig.svc.draw_sample(ANN, b.id, seed=3)
    with pytest.raises(KnowledgeInvalid):
        rig.svc.record_qa(ANN, b.id, [{"item_id": "nope", "verdict": "ok"}])


# ---- re-ingest ---------------------------------------------------------------------------------
def test_reformatting_changes_no_fact(rig: Rig) -> None:
    first = rig.run("agree", source="s")
    rig.svc.accept(ANN, rig.item(first, WHOLESALE).id)
    c = variant_reformatted()
    second = rig.svc.create_run(ANN, files=c.as_files(), source="s")
    assert second.diff is not None
    assert not second.diff["items"]["changed"] and second.diff["revalidate"] == []
    it = rig.item(second, WHOLESALE)
    assert it.state == "unchanged" and it.accepted_ref == "shared:wholesale_customer@1"


def test_a_changed_view_flags_the_accepted_concept(rig: Rig) -> None:
    first = rig.run("agree", source="s")
    rig.svc.accept(ANN, rig.item(first, WHOLESALE).id)
    c = variant_changed_view()
    second = rig.svc.create_run(ANN, files=c.as_files(), source="s")
    assert second.diff is not None
    keys = [r["key"] for r in second.diff["revalidate"]]
    assert WHOLESALE in keys
    it = rig.item(second, WHOLESALE)
    assert it.needs_revalidation and it.state == "pending"
    assert it.changes.get("accepted_before") == "shared:wholesale_customer@1"
    assert {x["path"] for x in second.diff["artefacts"]["changed"]} == {"sql/customer_segments.sql"}


def test_audit_events_cover_the_run_and_every_decision(rig: Rig) -> None:
    run = rig.run("agree")
    it = rig.item(run, WHOLESALE)
    rig.svc.accept(ANN, it.id)
    rig.svc.reject(BOB, rig.item(run, "concept|customers|high_risk_customer").id, "no rows")
    k = rig.kinds()
    for e in (
        "knowledge.run.created",
        "knowledge.run.finished",
        "knowledge.item.accepted",
        "knowledge.item.rejected",
    ):
        assert e in k
    assert corpus("agree")
