from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from ella_concepts import (
    Actor,
    Ambiguity,
    AssumptionRefused,
    ConceptDef,
    ConceptError,
    ConceptRegistry,
    ConceptStore,
    GovernanceError,
    Resolved,
    compile_concept,
    concept_from_yaml,
    load_seed,
    refuse_assumptions,
    validate_definition,
)
from ella_connector_sdk import And, Between, Cmp, InList, Not, Related
from ella_domain import MemoryAudit

AS_OF = date(2026, 6, 30)
FIELDS = {
    "customers": {"customer_id", "segment_code", "status", "country"},
    "transactions": {"ts", "amount", "counterparty_country"},
    "accounts": {"account_id", "customer_id"},
}


def fields(entity: str) -> set[str] | None:
    return FIELDS.get(entity)


def definition(**over: Any) -> ConceptDef:
    base: dict[str, Any] = {
        "id": "vip_customer",
        "entity": "customers",
        "label": "VIP customer",
        "synonyms": ["vip"],
        "owner": "group:data-owners",
        "expr": {"in": {"field": "segment_code", "values": ["W1"]}},
    }
    return ConceptDef.model_validate({**base, **over})


ANN = Actor("ann", frozenset({"investigator"}))
BOB = Actor("bob", frozenset({"investigator"}))
CAROL = Actor("carol", frozenset({"investigator", "approver"}))
ROOT = Actor("root", frozenset({"admin"}))
ADMIN_AUTHOR = Actor("ada", frozenset({"admin", "investigator"}))


@pytest.fixture
def audit() -> MemoryAudit:
    return MemoryAudit()


@pytest.fixture
def reg(tmp_path: Path, audit: MemoryAudit) -> ConceptRegistry:
    return ConceptRegistry(
        ConceptStore(tmp_path / "c.sqlite"), audit, fields=fields, counter=lambda e, p: 7
    )


def approve_shared(reg: ConceptRegistry, d: ConceptDef, author: Actor = ANN) -> int:
    cv = reg.create_draft(author, d, "shared")
    reg.submit(author, d.id, cv.version)
    reg.approve(CAROL, d.id, cv.version)
    return cv.version


# ---- compiler -----------------------------------------------------------------------------


def test_seed_concepts_load_and_compile() -> None:
    w = load_seed("wholesale_customer")
    c = compile_concept(w, as_of=AS_OF, fields=fields)
    assert isinstance(c.predicate, And)
    assert c.predicate.args[0] == InList(field="segment_code", value=["W1", "W2"])
    assert c.predicate.args[1] == Cmp(op="ne", field="status", value="closed")
    r = compile_concept(load_seed("recent"), as_of=AS_OF, fields=fields)
    assert r.predicate == Between(field="ts", low="2026-05-31", high="2026-06-30")
    assert r.params == {"days": 30}


def test_relative_window_takes_parameters_and_bounds() -> None:
    r = load_seed("recent")
    c = compile_concept(r, as_of=AS_OF, params={"days": 90}, fields=fields)
    assert c.predicate == Between(field="ts", low="2026-04-01", high="2026-06-30")
    for bad in (0, 366, "x", True):
        with pytest.raises(ConceptError):
            compile_concept(r, as_of=AS_OF, params={"days": bad})
    with pytest.raises(ConceptError, match="unknown parameter"):
        compile_concept(r, as_of=AS_OF, params={"weeks": 2})


def test_compilation_is_deterministic() -> None:
    d = load_seed("wholesale_customer")
    a = compile_concept(d, as_of=AS_OF, fields=fields)
    b = compile_concept(d, as_of=AS_OF, fields=fields)
    assert a.predicate.model_dump_json() == b.predicate.model_dump_json() and a.text == b.text


def test_all_node_types_compile() -> None:
    d = definition(
        entity="customers",
        expr={
            "all": [
                {
                    "any": [
                        {"eq": {"field": "country", "value": "GB"}},
                        {"gt": {"field": "country", "value": "A"}},
                    ]
                },
                {"not": {"between": {"field": "country", "low": "A", "high": "C"}}},
                {
                    "related": {
                        "entity": "accounts",
                        "local": "customer_id",
                        "remote": "customer_id",
                        "where": {"eq": {"field": "account_id", "value": "ACC-0001"}},
                    }
                },
            ]
        },
    )
    c = compile_concept(d, as_of=AS_OF, fields=fields)
    assert isinstance(c.predicate, And)
    assert isinstance(c.predicate.args[1], Not) and isinstance(c.predicate.args[2], Related)


@pytest.mark.parametrize(
    "expr",
    [
        {"sql": "1=1"},
        {"eq": {"field": "country", "value": "GB", "extra": 1}},
        {"eq": {"field": "no_such_field", "value": 1}},
        {"eq": {"field": "country; DROP TABLE customers", "value": 1}},
        {"eq": {"field": "country", "value": ["a"]}},
        {"in": {"field": "country", "values": []}},
        {"all": []},
        {"all": [{"eq": {"field": "country", "value": "GB"}}], "any": []},
        {"within_last": {"field": "country", "days": {"param": "undeclared"}}},
        {
            "related": {
                "entity": "nowhere",
                "local": "customer_id",
                "remote": "x",
                "where": {"eq": {"field": "x", "value": 1}},
            }
        },
    ],
)
def test_bad_definitions_are_rejected(expr: dict[str, Any]) -> None:
    with pytest.raises(ConceptError):
        validate_definition(definition(expr=expr), fields)


def test_definition_depth_is_limited() -> None:
    expr: dict[str, Any] = {"eq": {"field": "country", "value": "GB"}}
    for _ in range(10):
        expr = {"not": expr}
    with pytest.raises(ConceptError, match="too large"):
        validate_definition(definition(expr=expr), fields)


def test_yaml_envelope_rejects_unknown_keys_and_raw_sql() -> None:
    with pytest.raises(ValueError, match="unknown keys"):
        concept_from_yaml("apiVersion: ella.concepts/v1\nkind: Concept\nid: x_y\nsql: select 1\n")
    with pytest.raises(ValueError, match="exactly one key"):
        concept_from_yaml(
            "apiVersion: ella.concepts/v1\nkind: Concept\nid: x_y\nentity: customers\n"
            'names: {preferred: x}\ndefinition: {where: "a = 1"}\n'
        )


# ---- governance ---------------------------------------------------------------------------


def test_shared_lifecycle_and_audit(reg: ConceptRegistry, audit: MemoryAudit) -> None:
    d = definition()
    cv = reg.create_draft(ANN, d, "shared")
    assert (cv.status, cv.basis) == ("draft", "draft")
    assert reg.submit(ANN, d.id, 1).status == "in_review"
    ok = reg.approve(CAROL, d.id, 1)
    assert ok.status == "approved" and ok.governed and ok.approved_by == "carol"
    assert {"concept.created", "concept.submitted", "concept.approved"} <= set(audit.kinds())


def test_the_author_cannot_approve_their_own_concept_even_as_admin(
    reg: ConceptRegistry, audit: MemoryAudit
) -> None:
    d = definition()
    reg.create_draft(ADMIN_AUTHOR, d, "shared")
    reg.submit(ADMIN_AUTHOR, d.id, 1)
    with pytest.raises(GovernanceError, match="author"):
        reg.approve(ADMIN_AUTHOR, d.id, 1)
    assert "concept.denied" in audit.kinds()
    assert reg.approve(ROOT, d.id, 1).status == "approved"  # a different admin may


def test_only_admin_or_approver_may_approve(reg: ConceptRegistry) -> None:
    d = definition()
    reg.create_draft(ANN, d, "shared")
    reg.submit(ANN, d.id, 1)
    with pytest.raises(GovernanceError, match="approver or admin"):
        reg.approve(BOB, d.id, 1)
    with pytest.raises(GovernanceError):
        reg.retire(BOB, d.id)


def test_draft_cannot_skip_review_and_personal_cannot_be_approved(reg: ConceptRegistry) -> None:
    d = definition()
    reg.create_draft(ANN, d, "shared")
    with pytest.raises(GovernanceError, match="in review"):
        reg.approve(CAROL, d.id, 1)
    reg.create_draft(ANN, definition(id="mine"), "personal")
    with pytest.raises(GovernanceError, match="no such shared"):
        reg.approve(CAROL, "mine", 1)


def test_shared_needs_owner_and_a_role(reg: ConceptRegistry) -> None:
    with pytest.raises(ConceptError, match="owner"):
        reg.create_draft(ANN, definition(owner=""), "shared")
    with pytest.raises(GovernanceError):
        reg.create_draft(Actor("v", frozenset({"viewer"})), definition(), "shared")


def test_promotion_copies_into_a_new_shared_draft(reg: ConceptRegistry) -> None:
    reg.create_draft(ANN, definition(), "personal")
    p = reg.promote(ANN, "vip_customer")
    assert (
        p.scope == "shared" and p.status == "draft" and p.promoted_from == "personal:vip_customer@1"
    )
    assert p.author == "ann"


def test_failing_tests_block_submit_and_approval(tmp_path: Path) -> None:
    r = ConceptRegistry(
        ConceptStore(tmp_path / "c.sqlite"), MemoryAudit(), fields=fields, counter=lambda e, p: 99
    )
    d = definition(tests=[{"kind": "count_range", "min": 1, "max": 10}])
    r.create_draft(ANN, d, "shared")
    with pytest.raises(GovernanceError, match="tests fail"):
        r.submit(ANN, d.id, 1)


def test_versions_are_immutable(reg: ConceptRegistry, tmp_path: Path) -> None:
    reg.create_draft(ANN, definition(), "shared")
    db = sqlite3.connect(tmp_path / "c.sqlite")
    with pytest.raises(sqlite3.DatabaseError, match="immutable"):
        db.execute("UPDATE concept_versions SET body='{}'")
    with pytest.raises(sqlite3.DatabaseError, match="never deleted"):
        db.execute("DELETE FROM concept_versions")


def test_new_approval_retires_the_previous_version(reg: ConceptRegistry) -> None:
    approve_shared(reg, definition())
    approve_shared(reg, definition(expr={"in": {"field": "segment_code", "values": ["W2"]}}))
    states = {c.version: c.status for c in reg.store.all()}
    assert states == {1: "retired", 2: "approved"}


def test_retire_and_effective_dates(reg: ConceptRegistry) -> None:
    approve_shared(reg, definition(effective_from=date(2026, 7, 1)))
    assert isinstance(reg.resolve("vip", ANN, as_of=AS_OF), Ambiguity)  # not yet in force
    assert isinstance(reg.resolve("vip", ANN, as_of=date(2026, 7, 2)), Resolved)
    reg.retire(CAROL, "vip_customer")
    assert isinstance(reg.resolve("vip", ANN, as_of=date(2026, 7, 2)), Ambiguity)


# ---- resolution ---------------------------------------------------------------------------


def test_exact_name_and_synonym_resolve(reg: ConceptRegistry) -> None:
    approve_shared(reg, definition())
    for term in ("VIP customer", "vip", "VIP customers", "vip  Customer"):
        r = reg.resolve(term, BOB, as_of=AS_OF)
        assert isinstance(r, Resolved) and not r.assumption and r.concept.governed


def test_unknown_term_is_an_ambiguity_with_no_candidates(reg: ConceptRegistry) -> None:
    approve_shared(reg, definition())
    r = reg.resolve("dormant", BOB, as_of=AS_OF)
    assert isinstance(r, Ambiguity) and r.reason == "unknown" and r.candidates == []


def test_several_exact_matches_ask_with_counts(reg: ConceptRegistry) -> None:
    approve_shared(reg, definition(id="wholesale_segment", label="wholesale", synonyms=[]))
    approve_shared(reg, definition(id="wholesale_booking", label="Wholesale", synonyms=["wb"]))
    r = reg.resolve("wholesale", BOB, as_of=AS_OF)
    assert isinstance(r, Ambiguity) and r.reason == "several"
    assert {c.concept_id for c in r.candidates} == {"wholesale_segment", "wholesale_booking"}
    assert all(c.count == 7 and c.definition_text for c in r.candidates)


def test_partial_and_listed_near_misses_never_resolve_silently(reg: ConceptRegistry) -> None:
    approve_shared(reg, definition(near_misses=["corporate customer"]))
    for term in ("corporate customer", "vip clients", "customer"):
        r = reg.resolve(term, BOB, as_of=AS_OF)
        assert isinstance(r, Ambiguity) and r.reason == "near_match" and r.candidates


def test_personal_concepts_are_private_and_carry_an_assumption(reg: ConceptRegistry) -> None:
    reg.create_draft(ANN, definition(id="mine", label="my segment", synonyms=[]), "personal")
    mine = reg.resolve("my segment", ANN, as_of=AS_OF)
    assert isinstance(mine, Resolved) and mine.assumption and mine.concept.basis == "personal"
    other = reg.resolve("my segment", BOB, as_of=AS_OF)
    assert isinstance(other, Ambiguity) and other.reason == "unknown"
    assert reg.get(BOB, "personal", "mine", 1) is None


def test_personal_shadows_shared_of_the_same_id_and_says_so(reg: ConceptRegistry) -> None:
    approve_shared(reg, definition())
    reg.create_draft(
        BOB, definition(expr={"in": {"field": "segment_code", "values": ["W2"]}}), "personal"
    )
    r = reg.resolve("vip", BOB, as_of=AS_OF)
    assert (
        isinstance(r, Resolved)
        and r.concept.scope == "personal"
        and r.assumption
        and "instead" in r.note
    )
    r2 = reg.resolve("vip", ANN, as_of=AS_OF)
    assert isinstance(r2, Resolved) and r2.concept.scope == "shared" and not r2.assumption


def test_triage_purpose_sees_only_approved_shared(reg: ConceptRegistry) -> None:
    approve_shared(reg, definition())
    reg.create_draft(BOB, definition(id="mine", label="my segment", synonyms=[]), "personal")
    assert isinstance(reg.resolve("vip", BOB, as_of=AS_OF, purpose="triage"), Resolved)
    r = reg.resolve("my segment", BOB, as_of=AS_OF, purpose="triage")
    assert isinstance(r, Ambiguity) and r.reason == "unknown"


def test_pins_resolve_an_old_version_for_replay(reg: ConceptRegistry) -> None:
    approve_shared(reg, definition())
    approve_shared(reg, definition(expr={"in": {"field": "segment_code", "values": ["W2"]}}))
    now = reg.resolve("vip", BOB, as_of=AS_OF)
    assert isinstance(now, Resolved) and now.concept.version == 2
    old = reg.resolve("vip", BOB, as_of=AS_OF, pins={"vip_customer": ("shared", 1)})
    assert isinstance(old, Resolved) and old.concept.version == 1


def test_drafts_are_visible_to_their_author_only(reg: ConceptRegistry) -> None:
    reg.create_draft(ANN, definition(), "shared")
    assert reg.get(ANN, "shared", "vip_customer", 1) is not None
    assert reg.get(BOB, "shared", "vip_customer", 1) is None
    assert reg.get(CAROL, "shared", "vip_customer", 1) is not None  # approvers can review


def test_preview_counts_without_storing(reg: ConceptRegistry) -> None:
    pv = reg.preview(definition(), as_of=AS_OF)
    assert pv.count == 7 and "segment_code" in pv.text
    assert reg.store.all() == []


# ---- the assumption guard -----------------------------------------------------------------


class Item:
    def __init__(self, assumption: bool) -> None:
        self.assumption = assumption


def test_assumption_guard() -> None:
    refuse_assumptions([Item(False)], use="export")
    with pytest.raises(AssumptionRefused, match="export"):
        refuse_assumptions([Item(False), Item(True)], use="export")
