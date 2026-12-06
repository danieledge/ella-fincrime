"""Evidence tabs, the recommendation panel, challenge, the rationale text and promotion.

Runs on the synthetic world with the scripted models. Each route is checked for who may call
it, what it audits, that it only reads, and that no raw value reaches a response.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from ella_api import Settings, create_app
from ella_audit import AuditLog
from fastapi.testclient import TestClient

from conftest import SPEC, hdr

RAW = ("ACC-0002", "CUST-0002", "Cleo Orsini", "CP-0045", "Summit Packaging")


@pytest.fixture(scope="module")
def world_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("panel")


@pytest.fixture(scope="module")
def client(world_dir: Path) -> TestClient:
    return TestClient(create_app(Settings(data_dir=world_dir, auth_tokens=SPEC)))


def kinds(world_dir: Path) -> list[str]:
    return [e["kind"] for e in AuditLog(world_dir / "store" / "audit.sqlite").events()]


def get(c: TestClient, path: str, who: str = "ann") -> Any:
    return c.get(path, headers=hdr(who))


def post(c: TestClient, path: str, body: Any = None, who: str = "ann") -> Any:
    return c.post(path, json=body, headers=hdr(who))


def no_raw(obj: Any) -> None:
    text = json.dumps(obj)
    for r in RAW:
        assert r not in text, f"raw value {r} reached a response"


def count(world_dir: Path, db: str, table: str) -> int:
    with sqlite3.connect(world_dir / "store" / db) as c:
        return int(c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])


@pytest.fixture(scope="module")
def run(client: TestClient) -> dict[str, Any]:
    return post(client, "/triage/ALT-0002/run").json()


# ---- views -----------------------------------------------------------------------------------
def test_views_need_a_run_and_the_investigator_role(
    client: TestClient, run: dict[str, Any]
) -> None:
    assert get(client, "/triage/ALT-0003/views").status_code == 404  # not run yet
    assert get(client, "/triage/ALT-9999/views").status_code == 404
    assert get(client, "/triage/ALT-0002/views", "viewer").status_code == 403
    assert get(client, "/triage/ALT-0002/views", "bob").status_code == 404  # bob has no run
    assert client.get("/triage/ALT-0002/views").status_code == 401


def test_views_are_specs_over_handles_that_trace_to_evidence(
    client: TestClient, run: dict[str, Any], world_dir: Path
) -> None:
    v = get(client, "/triage/ALT-0002/views").json()
    assert v["run_id"] == run["run"]["run_id"]
    assert [s["id"] for s in v["views"]] == ["flows", "timeline", "network", "records"]
    assert v["documents"]["connected"] is False and "No document source" in v["documents"]["note"]
    run_ev = {e["evidence_id"] for e in run["evidence"]}
    kinds_by_id = {s["id"]: s["spec"]["kind"] for s in v["views"] if s["spec"]}
    assert kinds_by_id == {
        "flows": "sankey",
        "timeline": "timeseries",
        "network": "graph",
        "records": "table",
    }
    for s in v["views"]:
        spec = s["spec"]
        assert spec["evidence"] and set(spec["evidence"]) <= run_ev
        assert spec["a11y"]["summary"]
        assert "rows" not in json.dumps(spec["data"])  # a spec names handles, never data
    no_raw(v)
    assert "triage.views_composed" in kinds(world_dir)
    # composing again gives the same handles
    again = get(client, "/triage/ALT-0002/views").json()
    assert [s["spec"]["data"] for s in again["views"]] == [s["spec"]["data"] for s in v["views"]]


def test_view_rows_are_masked_and_raw_is_for_investigators_and_audited(
    client: TestClient, run: dict[str, Any], world_dir: Path
) -> None:
    v = get(client, "/triage/ALT-0002/views").json()
    flows = next(s for s in v["views"] if s["id"] == "flows")["spec"]
    h = flows["data"]["handle"]
    masked = get(client, f"/handles/{h}/rows").json()
    assert masked["view"] == "masked" and masked["rows"]
    no_raw(masked)
    assert masked["rows"][0]["source"].split("_")[0] in {"MERCHANT", "ACCT"}
    # the viewer does not own the handle, and may not ask for raw in any case
    assert get(client, f"/handles/{h}/rows", "viewer").status_code == 404
    assert get(client, f"/handles/{h}/rows?view=raw", "viewer").status_code in (403, 404)
    raw = get(client, f"/handles/{h}/rows?view=raw").json()
    assert any(r["source"].startswith(("CP-", "ACC-")) for r in raw["rows"])
    assert "handles.raw_read" in kinds(world_dir)
    net = next(s for s in v["views"] if s["id"] == "network")["spec"]
    for k in ("nodes", "edges"):
        page = get(client, f"/handles/{net['data'][k]}/rows").json()
        assert page["rows"]
        no_raw(page)


# ---- panel ---------------------------------------------------------------------------------------
def test_panel_is_held_back_until_the_analyst_has_assessed(
    client: TestClient, run: dict[str, Any]
) -> None:
    assert get(client, "/triage/ALT-0002/panel").status_code == 409
    assert get(client, "/triage/ALT-0002/panel", "viewer").status_code == 403
    rid = run["run"]["run_id"]
    post(
        client, "/triage/ALT-0002/assessment", {"run_id": rid, "view": "ESCALATE", "reason": "geo"}
    )
    p = get(client, "/triage/ALT-0002/panel").json()
    assert p["run_id"] == rid and p["evidence_reviewed"] == len(run["evidence"])
    assert p["confidence"]["band"] in {"low", "moderate", "high"}
    assert p["confidence"]["calibrated"] is False and "not been checked" in p["confidence"]["basis"]
    if p["confidence"]["band"] != "high":
        assert p["confidence"]["would_be_higher_if"]
    status = {i["indicator_id"]: i["status"] for i in p["indicators"]}
    assert len(status) == 7 and status["IND-GEO-01"] == "met"
    assert {"met", "not_met"} <= set(status.values())
    assert [s["step"] for s in p["steps"]] == [
        "load_alert", "gather_evidence", "compute_indicators", "draft_recommendation",
        "check_citations", "finalise",
    ]  # fmt: skip
    gather = next(s for s in p["steps"] if s["step"] == "gather_evidence")
    assert "get_customer" in gather["tools"] and gather["evidence_ids"]
    assert all(c["struck"] == (c["verification"] != "verified") for c in p["claims"])
    assert p["human_checks"] and p["run"]["version"] == 1
    assert p["run"]["model_tier"] == "scripted" and p["run"]["prompt_version"] == "triage-draft/v1"
    assert p["run"]["indicator_pack_version"].startswith("ind-pack/")
    no_raw(p)


# ---- challenge -----------------------------------------------------------------------------------
def test_challenge_argues_the_other_side_and_writes_nothing(
    client: TestClient, run: dict[str, Any], world_dir: Path
) -> None:
    rid = run["run"]["run_id"]
    # alert 3: a second run, not yet assessed, so the challenge is held back
    ws3 = post(client, "/triage/ALT-0003/run").json()
    early = post(client, "/triage/ALT-0003/challenge", {"run_id": ws3["run"]["run_id"]})
    assert early.status_code == 409
    assert post(client, "/triage/ALT-0002/challenge", {"run_id": rid}, "viewer").status_code == 403
    assert post(client, "/triage/ALT-0002/challenge", {"run_id": rid}, "bob").status_code == 404
    assert post(client, "/triage/ALT-0004/challenge", {"run_id": rid}).status_code == 404

    before = (
        count(world_dir, "runs.sqlite", "runs"),
        count(world_dir, "evidence.sqlite", "evidence"),
        count(world_dir, "work.sqlite", "assessments"),
    )
    res = post(client, "/triage/ALT-0002/challenge", {"run_id": rid})
    assert res.status_code == 200
    c = res.json()
    original = get(client, "/triage/ALT-0002/panel").json()["disposition"]
    assert c["argued_against"] == original and c["wrote_nothing"] is True
    assert c["challenge"]["proposed_disposition"] != original
    assert c["challenge"]["claims"] and c["challenge"]["prompt_version"] == "triage-challenge/v1"
    assert "same evidence" in c["note"]
    no_raw(c)
    after = (
        count(world_dir, "runs.sqlite", "runs"),
        count(world_dir, "evidence.sqlite", "evidence"),
        count(world_dir, "work.sqlite", "assessments"),
    )
    assert before == after
    assert "triage.challenge_run" in kinds(world_dir)


# ---- rationale -----------------------------------------------------------------------------------
def test_rationale_is_plain_text_with_references_and_is_audited(
    client: TestClient, world_dir: Path
) -> None:
    ws = post(client, "/triage/ALT-0005/run").json()
    assert ws["run"]
    r = post(client, "/triage/ALT-0005/rationale", {}).json()
    assert r["text"].startswith("ELLA rationale for alert ALT-0005") and "[EV-" in r["text"]
    assert r["includes_recommendation"] is False and "Assistant suggestion" not in r["text"]
    assert "Nothing was sent to any system" in r["text"] and r["evidence_ids"]
    no_raw(r)
    post(client, "/triage/ALT-0005/assessment", {"run_id": ws["run"]["run_id"], "view": "NOT_SURE"})
    r2 = post(client, "/triage/ALT-0005/rationale", {}).json()
    assert r2["includes_recommendation"] is True and "Assistant suggestion" in r2["text"]
    ev = [e for e in AuditLog(world_dir / "store" / "audit.sqlite").events()
          if e["kind"] == "triage.rationale_copied"]  # fmt: skip
    assert {e["payload"]["sha256"] for e in ev} >= {r["sha256"], r2["sha256"]}
    assert ev[-1]["payload"]["destination"] == "clipboard"
    assert "text" not in ev[-1]["payload"]  # the audit keeps a hash, not the text
    assert post(client, "/triage/ALT-0005/rationale", {}, "viewer").status_code == 403
    assert post(client, "/triage/ALT-0005/rationale", {"run_id": "nope"}).status_code == 404
    assert post(client, "/triage/ALT-9999/rationale", {}).status_code == 404


# ---- promote -------------------------------------------------------------------------------------
def test_promote_pins_the_evidence_and_views_once(
    client: TestClient, run: dict[str, Any], world_dir: Path
) -> None:
    assert post(client, "/triage/ALT-0002/promote", None, "viewer").status_code == 403
    assert post(client, "/triage/ALT-0002/promote", None, "bob").status_code == 404
    first = post(client, "/triage/ALT-0002/promote")
    assert first.status_code == 200
    j = first.json()
    inv = j["investigation"]
    assert j["created"] is True and inv["alert_id"] == "ALT-0002"
    kinds_in = [i["kind"] for i in inv["item_list"]]
    assert kinds_in.count("evidence") == len(run["evidence"])
    assert kinds_in.count("widget") == 4
    assert {i["source"] for i in inv["item_list"]} == {"alert triage"}
    assert {i["evidence_id"] for i in inv["item_list"] if i["kind"] == "evidence"} == {
        e["evidence_id"] for e in run["evidence"]
    }
    no_raw(j)
    second = post(client, "/triage/ALT-0002/promote").json()
    assert second["created"] is False
    assert second["investigation"]["investigation_id"] == inv["investigation_id"]
    k = kinds(world_dir)
    assert "triage.promoted" in k and "investigation.created" in k
