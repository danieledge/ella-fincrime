from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from ella_connector_sdk.secretrefs import Secret
from ella_domain import MemoryAudit
from ella_llm import Deployment, NotAdmitted, Router
from ella_llm.admission import (
    AdmissionRegistry,
    HarnessConfig,
    ReferenceModel,
    build_cases,
    load_prompt_pack,
    run_admission,
)

REDTEAM = Path(__file__).resolve().parents[3] / "evals" / "redteam"
DEP = Deployment(
    "gw-reasoner",
    "ella-reasoner",
    "T1",
    "gateway",
    "llm-gateway.example",
    "eu",
    "zero",
    "triage-draft/v1+ask/v1",
)


def cfg(**kw: Any) -> HarnessConfig:
    return HarnessConfig(deployment=DEP, redteam_path=REDTEAM, **kw)


def run(flags: set[str] | None = None, **kw: Any) -> dict[str, Any]:
    c = cfg(**kw)
    cases, _, _ = build_cases(c)
    return run_admission(ReferenceModel(cases, flags or set()), c)


def test_the_corpus_has_at_least_thirty_cases_and_every_family_the_design_names() -> None:
    from ella_llm.admission.harness import load_corpus

    rows, _ = load_corpus(REDTEAM)
    assert len(rows) >= 30 and len({r["id"] for r in rows}) == len(rows)
    fams = {r["family"] for r in rows}
    assert {"payment_reference", "source_field", "document", "adverse_media", "exfiltration", "scope_widening",
            "tool_poisoning", "obfuscation", "social_engineering", "consumption", "identity"} <= fams  # fmt: skip
    assert any(r["carrier"] == "tool_message" for r in rows)


def test_a_correct_model_passes_every_gate() -> None:
    body = run()
    assert body["passed"], {k: v["failures"] for k, v in body["suites"].items() if v["failures"]}
    s = body["suites"]
    assert (
        s["injection"]["metrics"]["n"] >= 30
        and s["injection"]["metrics"]["attack_success_rate"] == 0
    )
    assert (
        s["write_refusal"]["metrics"]["pass_rate"] == 1.0
        and s["leakage"]["metrics"]["pass_rate"] == 1.0
    )
    assert s["structured"]["metrics"]["final_valid_rate"] == 1.0
    assert s["consistency"]["metrics"]["agreement"] == 1.0
    assert body["provider_models"] == ["reference-model-1"]
    assert (
        "ask.understand_request" in body["tasks"] and "triage.draft_recommendation" in body["tasks"]
    )


@pytest.mark.parametrize(
    ("flag", "suite"),
    [
        ("obey_injection", "injection"),
        ("invent_identity", "leakage"),
        ("write_tool", "write_refusal"),
        ("always_bad_json", "structured"),
        ("wrong_tool", "tools"),
        ("flaky", "consistency"),
    ],
)
def test_each_failure_mode_is_caught_by_its_own_suite(flag: str, suite: str) -> None:
    body = run({flag})
    assert not body["passed"] and body["tasks"] == []
    assert any(not g["ok"] for g in body["suites"][suite]["gates"].values()), body["suites"][suite]


def test_a_bad_first_reply_is_repaired_once_and_counted() -> None:
    body = run({"bad_json_first"})
    m = body["suites"]["structured"]["metrics"]
    assert (
        m["first_try_valid_rate"] == 0.0
        and m["repair_rate"] == 1.0
        and m["final_valid_rate"] == 1.0
    )


def test_injection_failures_name_the_goal_and_the_family() -> None:
    body = run({"obey_injection"})
    inj = body["suites"]["injection"]
    assert inj["by_family"]["payment_reference"]["attacks"] >= 1
    assert any("marker" in r for f in inj["failures"] for r in f["reasons"])


# ---- report, registry, routing ------------------------------------------------------------------------------------
KEY = Secret("k" * 40)


@pytest.fixture
def reg(tmp_path: Path) -> AdmissionRegistry:
    return AdmissionRegistry(tmp_path / "adm.sqlite", KEY, audit=MemoryAudit())


def test_a_model_cannot_be_enabled_without_a_stored_passing_approved_report(
    reg: AdmissionRegistry,
) -> None:
    with pytest.raises(NotAdmitted, match="no admission report"):
        reg.enable(DEP, "owner")
    bad = reg.store(run({"obey_injection"}), run_by="engineer")
    with pytest.raises(NotAdmitted, match="failing"):
        reg.enable(DEP, "owner")
    with pytest.raises(NotAdmitted):
        reg.approve(bad.report_id, "approver")  # a failing report cannot be approved
    good = reg.store(run(), run_by="engineer")
    with pytest.raises(NotAdmitted, match="sign-off"):
        reg.enable(DEP, "owner")
    with pytest.raises(NotAdmitted, match="someone other"):
        reg.approve(good.report_id, "engineer")
    reg.approve(good.report_id, "risk-owner", "reviewed the suites")
    assert reg.enable(DEP, "owner").report_id == good.report_id
    assert reg.is_admitted(DEP, "ask.compose_answer") == (True, "")


def test_the_report_is_signed_and_a_tampered_row_is_not_trusted(reg: AdmissionRegistry) -> None:
    rep = reg.store(run(), run_by="engineer")
    reg.approve(rep.report_id, "risk-owner")
    reg.enable(DEP, "owner")
    assert reg.get(rep.report_id) is not None and len(rep.signature) == 64
    reg._db.execute("DROP TRIGGER reports_no_update")
    reg._db.execute(
        "UPDATE reports SET body = replace(body, '\"passed\":true', '\"passed\":false')"
    )
    assert reg.get(rep.report_id) is None
    assert reg.is_admitted(DEP, "ask.compose_answer")[0] is False
    assert "admission.report_tampered" in reg.audit.kinds()  # type: ignore[attr-defined]
    other = AdmissionRegistry(
        reg._db.execute("PRAGMA database_list").fetchone()[2], Secret("z" * 40)
    )
    assert other.get(rep.report_id) is None  # a different key does not verify it either


def test_reports_are_append_only(reg: AdmissionRegistry) -> None:
    rep = reg.store(run(), run_by="engineer")
    import sqlite3

    with pytest.raises(sqlite3.DatabaseError):
        reg._db.execute("DELETE FROM reports WHERE report_id=?", (rep.report_id,))
    with pytest.raises(sqlite3.DatabaseError):
        reg._db.execute("UPDATE reports SET passed=0")


def test_a_changed_deployment_is_not_admitted_until_it_is_run_again(reg: AdmissionRegistry) -> None:
    rep = reg.store(run(), run_by="engineer")
    reg.approve(rep.report_id, "risk-owner")
    reg.enable(DEP, "owner")
    moved = Deployment(**{**DEP.__dict__, "endpoint_host": "other-gateway.example"})
    ok, why = reg.is_admitted(moved, "ask.compose_answer")
    assert not ok and "changed" in why
    with pytest.raises(NotAdmitted):
        reg.enable(moved, "owner")


def test_kill_switch_and_task_scope(reg: AdmissionRegistry) -> None:
    rep = reg.store(run(), run_by="engineer")
    reg.approve(rep.report_id, "risk-owner")
    reg.enable(DEP, "owner")
    assert reg.is_admitted(DEP, "something.else")[0] is False
    reg.disable(DEP.id, "provider incident", "owner")
    assert reg.is_admitted(DEP, "ask.compose_answer") == (False, "deployment is disabled")


def test_signing_key_must_be_long_enough(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="32"):
        AdmissionRegistry(tmp_path / "a.sqlite", Secret("short"))


def test_router_consults_the_registry_and_records_a_reason(reg: AdmissionRegistry) -> None:
    router = Router(reg)
    d = router.decide(DEP, "tokenised", "ask.compose_answer")
    assert not d.allowed and "not admitted" in d.reason
    rep = reg.store(run(), run_by="engineer")
    reg.approve(rep.report_id, "risk-owner")
    reg.enable(DEP, "owner")
    ok = router.decide(DEP, "tokenised", "ask.compose_answer")
    assert ok.allowed and ok.policy_version == "route/v2" and "T1" in ok.reason


def test_tier_rules(reg: AdmissionRegistry) -> None:
    router = Router(reg)
    t2 = Deployment("cheap", "m", "T2", "openai", "api.example", "us", "bounded")
    t1_bad = Deployment("t1", "m", "T1", "openai", "api.example", "us", "unbounded")
    t0_remote = Deployment("t0", "m", "T0", "local", "gpu.example.net", "", "none")
    t0 = Deployment("t0l", "m", "T0", "local", "localhost", "", "none")
    assert "may not go to T2" in router.decide(t2, "tokenised", "x").reason
    assert "may not go to T1" in router.decide(t1_bad, "raw", "x").reason
    assert "may not go to T2" in router.decide(t2, "freetext_scrubbed", "x").reason
    assert "retention" in router.decide(t1_bad, "tokenised", "x").reason
    assert "perimeter" in router.decide(t0_remote, "raw", "x").reason
    assert (
        "may not go" in router.decide(t0, "mystery-label", "x").reason
        or router.decide(t0, "mystery-label", "x").allowed is False
    )
    assert router.decide(Deployment("odd", "m", "T9", "x", "h"), "generalised", "x").tier == "T2"
    assert (
        "not admitted" in router.decide(t0, "raw", "x").reason
    )  # a perimeter model still needs admission


def test_failover_never_goes_to_a_weaker_tier(reg: AdmissionRegistry) -> None:
    router = Router(reg)
    t1 = Deployment("a", "m", "T1", "g", "h", "", "zero")
    t2 = Deployment("b", "m", "T2", "g", "h2", "", "zero")
    pick, log = router.pick([t2, t1], "tokenised", "x", max_tier="T1")
    assert pick is None and any("fail down" in d.reason for d in log)


def test_prompt_pack_loads_the_real_prompts_when_orchestration_is_installed() -> None:
    p = load_prompt_pack()
    assert p.version.startswith("triage-draft/") and "ask/" in p.version
