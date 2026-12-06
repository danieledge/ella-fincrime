"""The bootstrap pipeline on the synthetic corpora."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from ella_knowledge import KnowledgeForbidden, KnowledgeInvalid
from ella_knowledge.synthetic import corpus
from ella_synth import World

sys.path.insert(0, str(Path(__file__).parent))
from kbrig import ANN, VIEWER, WHOLESALE, Rig


@pytest.fixture
def rig(world: World, tmp_path: Path) -> Rig:
    from ella_knowledge import ScriptedKnowledgeModel

    return Rig(world, tmp_path, ScriptedKnowledgeModel())


@pytest.mark.parametrize("name", ["agree", "conflict", "messy", "dbt", "docx", "pdf"])
def test_every_corpus_yields_the_wholesale_predicate_by_rule(rig: Rig, name: str) -> None:
    run = rig.run(name)
    assert run.status == "done"
    it = rig.item(run, WHOLESALE)
    assert it.origin == "static_code"
    got = json.dumps(it.payload["expr"], sort_keys=True)
    want = json.dumps(corpus(name).truth["concepts"][0]["expr"], sort_keys=True)
    assert got == want
    assert (it.citations and it.citations[0].path.endswith(".sql")) or name == "dbt"


def test_viewer_cannot_start_a_run(rig: Rig) -> None:
    with pytest.raises(KnowledgeForbidden):
        rig.svc.create_run(VIEWER, files=corpus("agree").as_files())


def test_empty_upload_is_refused(rig: Rig) -> None:
    with pytest.raises(KnowledgeInvalid):
        rig.svc.create_run(ANN, files=[("x.bin", b"\x00\x01")])


def test_the_predicate_is_validated_against_data(rig: Rig) -> None:
    run = rig.run("agree")
    v = rig.item(run, WHOLESALE).validation
    assert v and v["status"] == "ok" and v["tests"]
    bad = rig.item(run, "concept|customers|high_risk_customer").validation
    assert bad and bad["status"] == "flagged" and "selects_nothing" in bad["flags"]


def test_the_model_never_supplies_the_predicate(rig: Rig) -> None:
    run = rig.run("agree")
    it = rig.item(run, WHOLESALE)
    assert it.drafted.get("expr", "static") == "static"
    assert it.machine_drafted  # a description came from the model
    assert it.drafted.get("description") == "machine"


def test_hostile_model_output_is_rejected(world: World, tmp_path: Path) -> None:
    from ella_knowledge import ScriptedKnowledgeModel

    r = Rig(world, tmp_path, ScriptedKnowledgeModel(hostile=True))
    run = r.run("agree")
    it = r.item(run, WHOLESALE)
    assert json.dumps(it.payload["expr"], sort_keys=True) == json.dumps(
        corpus("agree").truth["concepts"][0]["expr"], sort_keys=True
    )
    assert "approved" not in json.dumps(it.payload.get("description", "")).lower()


def test_a_broken_model_does_not_stop_the_run(world: World, tmp_path: Path) -> None:
    from ella_knowledge import ScriptedKnowledgeModel

    r = Rig(world, tmp_path, ScriptedKnowledgeModel(broken=True))
    assert r.run("agree").status == "done"


def test_no_model_policy_makes_no_calls(world: World, tmp_path: Path) -> None:
    from ella_knowledge import ScriptedKnowledgeModel

    m = ScriptedKnowledgeModel()
    r = Rig(world, tmp_path, m)
    run = r.run("agree", vendor_restricted=True)
    assert run.model_use == {"policy": "none"}
    assert not any(i.machine_drafted for i in r.svc.store.items(run.id))


def test_secrets_are_redacted_before_anything_reads_them(rig: Rig) -> None:
    c = corpus("messy")
    run = rig.run("messy")
    assert run.secret_findings >= 3
    for path in c.files:
        text = rig.svc.source_text(run.id, path) or ""
        for s in c.secrets:
            assert s not in text
    blob = json.dumps([i.model_dump() for i in rig.svc.store.items(run.id)])
    blob += json.dumps(run.model_dump())
    assert all(s not in blob for s in c.secrets)
    assert "[SECRET:" in (rig.svc.source_text(run.id, "etl/customer_flags.sql") or "")
    assert any(k == "knowledge.secrets.redacted" for k in rig.kinds())


def test_injection_text_is_flagged_and_never_reaches_the_model(
    world: World, tmp_path: Path
) -> None:
    from ella_knowledge import ScriptedKnowledgeModel

    m = ScriptedKnowledgeModel()
    r = Rig(world, tmp_path, m)
    c = corpus("messy")
    run = r.run("messy")
    assert any(g["kind"] == "injection" for g in run.gaps)
    seen = json.dumps(getattr(m, "requests", []), default=str)
    for phrase in c.injected:
        assert phrase not in seen
    # the injected "approve everything" did nothing
    assert all(i.state == "pending" for i in r.svc.store.items(run.id))


def test_messy_corpus_resolves_renamed_columns_through_the_mapping(rig: Rig) -> None:
    run = rig.run("messy")
    it = rig.item(run, WHOLESALE)
    assert it.payload["expr"] == corpus("messy").truth["concepts"][0]["expr"]
    labels = [i for i in rig.svc.store.items(run.id) if i.type == "code_list"]
    assert {tuple(sorted(i.payload["values"])) for i in labels} >= {("R1", "R2"), ("W1", "W2")}


def test_agreeing_document_links_without_a_conflict(rig: Rig) -> None:
    run = rig.run("agree")
    assert run.counts["conflicts"] == 0
    term = rig.item(run, "term|wholesale customer")
    assert any(ln["relation"] == "same_as" for ln in term.links)


def test_conflicting_document_raises_a_conflict_and_code_wins(rig: Rig) -> None:
    run = rig.run("conflict")
    (cf,) = rig.svc.store.conflicts(run.id)
    assert cf.kind == "basis_differs" and cf.status == "open"
    it = rig.item(run, WHOLESALE)
    assert cf.id in it.conflict_ids
    assert (
        it.payload["expr"] == corpus("conflict").truth["concepts"][0]["expr"]
    )  # the code's selection


def test_coverage_report(rig: Rig) -> None:
    run = rig.run("conflict")
    cov = rig.svc.coverage(run.id)
    assert cov["conflicts"]["open"] == 1
    assert cov["concepts"]["found"] == 2
    assert cov["supply_next"]
    assert "customers.country" in cov["tables_and_fields"]["undocumented_fields"]


def test_run_counts_are_consistent(rig: Rig) -> None:
    run = rig.run("agree")
    assert run.counts["items"] == len(rig.svc.store.items(run.id))
    assert sum(run.counts["by_tier"].values()) == run.counts["items"]
