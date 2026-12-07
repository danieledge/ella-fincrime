"""The exploration routes on the synthetic unmodelled bank, with the scripted model.

The whole demo path through HTTP: a run and its stream, replay, promotion, a second person's
approval, the governed hunt, and the QA review. Most of the assertions are about what must not
happen: another person reading a run, a raw identifier in an event, a draft being used, an
exploratory result being exported.
"""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest
from ella_api import Settings, create_app
from ella_audit import AuditLog
from ella_explore.demo import build_demo_bank
from fastapi.testclient import TestClient

from conftest import SPEC, hdr


@pytest.fixture(scope="module")
def data_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("explore")


@pytest.fixture(scope="module")
def client(data_dir: Path) -> TestClient:
    return TestClient(create_app(Settings(data_dir=data_dir, auth_tokens=SPEC, explore_demo=True)))


def kinds(data_dir: Path) -> list[str]:
    return [e["kind"] for e in AuditLog(data_dir / "store" / "audit.sqlite").events()]


def sse(text: str) -> list[dict[str, Any]]:
    return [
        json.loads(line.removeprefix("data: "))
        for line in text.splitlines()
        if line.startswith("data: ")
    ]


def raw_identifiers(data_dir: Path) -> list[str]:
    bank = build_demo_bank(data_dir / "explore-demo")
    t, c = bank.key["tables"], bank.key["columns"]
    db = sqlite3.connect(f"file:{bank.db}?mode=ro", uri=True)
    out = [
        str(r[0])
        for table, col in (
            (t["customers"], c["customers.name"]),
            (t["accounts"], c["accounts.account_id"]),
            ("adj_log", "al_ref"),
        )
        for r in db.execute(f'SELECT DISTINCT "{col}" FROM "{table}"')
    ]
    db.close()
    return out


def run_to_end(client: TestClient, use_case: str, who: str = "ann") -> list[dict[str, Any]]:
    r = client.post(
        "/explore/runs",
        json={"source": "bank", "use_case": use_case},
        headers={**hdr(who), "Accept": "text/event-stream"},
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/event-stream")
    events = sse(r.text)
    assert events[-1]["event"] == "run_finished", events[-3:]
    assert events[-1]["run_id"] == r.headers["x-run-id"]
    for _ in range(100):  # the status is written just after the last event
        if (
            client.get(f"/explore/runs/{events[-1]['run_id']}", headers=hdr(who)).json()["run"][
                "status"
            ]
            != "running"
        ):
            break
        time.sleep(0.05)
    return events


@pytest.fixture(scope="module")
def explored(client: TestClient) -> list[dict[str, Any]]:
    return run_to_end(client, "explore")


def test_only_an_investigator_can_explore(client: TestClient) -> None:
    assert client.get("/explore/sources").status_code == 401
    assert client.get("/explore/sources", headers=hdr("viewer")).status_code == 403
    body = {"source": "bank"}
    assert client.post("/explore/runs", json=body, headers=hdr("viewer")).status_code == 403
    src = client.get("/explore/sources", headers=hdr("ann")).json()
    assert src == [
        {
            "name": "bank", "kind": "sql", "modelled": False, "state": "read_only",
            "detail": "opened read-only; no write access was found", "objects": src[0]["objects"],
        }
    ]  # fmt: skip
    cases = client.get("/explore/use-cases", headers=hdr("ann")).json()
    assert {c["id"] for c in cases} == {"explore", "qa_review"}
    assert (
        client.post("/explore/runs", json={"source": "other"}, headers=hdr("ann")).status_code
        == 404
    )


def test_the_stream_carries_the_run_and_nothing_raw(
    client: TestClient, data_dir: Path, explored: list[dict[str, Any]]
) -> None:
    seen = [e["event"] for e in explored]
    for kind in ("run_started", "plan", "schema", "schema_object", "query", "view", "finding",
                 "refusal", "budget", "tool_result", "run_finished"):  # fmt: skip
        assert kind in seen, kind
    assert [e["seq"] for e in explored] == list(range(len(explored)))
    assert all(e["basis"] == "exploratory" for e in explored if e["event"] == "query")
    blob = json.dumps(explored)
    assert [v for v in raw_identifiers(data_dir) if v in blob] == []
    assert "explore.requested" in kinds(data_dir)


def test_a_run_replays_from_the_store_and_only_for_its_owner(
    client: TestClient, explored: list[dict[str, Any]]
) -> None:
    run_id = explored[-1]["run_id"]
    r = client.get(f"/explore/runs/{run_id}", headers=hdr("ann")).json()
    assert r["events"] == explored and r["run"]["status"] == "done"
    assert r["run"]["basis"] == "exploratory" and r["run"]["model_id"] == "scripted/explore"
    tail = client.get(f"/explore/runs/{run_id}/stream?after=3", headers=hdr("ann"))
    assert sse(tail.text) == explored[4:]
    for path in (f"/explore/runs/{run_id}", f"/explore/runs/{run_id}/stream"):
        assert client.get(path, headers=hdr("bob")).status_code == 404
    assert client.get("/explore/runs", headers=hdr("bob")).json() == []


def test_exploratory_handles_are_labelled_and_cannot_be_exported_or_used(
    client: TestClient, explored: list[dict[str, Any]]
) -> None:
    handle = next(e["handle"] for e in explored if e["event"] == "query")
    meta = client.get(f"/handles/{handle}", headers=hdr("ann")).json()
    assert meta["assumption"] is True
    assert client.get(f"/handles/{handle}/rows", headers=hdr("ann")).status_code == 200
    assert client.get(f"/handles/{handle}/export", headers=hdr("ann")).status_code == 409
    assert client.get(f"/handles/{handle}", headers=hdr("bob")).status_code == 404
    r = client.post(f"/triage/ALT-0002?from_handle={handle}", headers=hdr("ann"))
    assert r.status_code == 409


def test_promote_approve_and_hunt(
    client: TestClient, data_dir: Path, explored: list[dict[str, Any]]
) -> None:
    run_id = explored[-1]["run_id"]
    finding = next(e["finding"] for e in explored if e["event"] == "finding")
    url = f"/explore/runs/{run_id}/findings/{finding['id']}/promote"
    assert client.post(url, json={}, headers=hdr("bob")).status_code == 404
    r = client.post(url, json={}, headers=hdr("ann"))
    assert r.status_code == 201, r.text
    concept = r.json()
    assert concept["status"] == "draft" and concept["origin"] == "model"
    assert concept["preview_rows"] > 0 and concept["min_count"] == 5
    assert concept["promoted_from"] == f"explore:{run_id}/{finding['id']}"
    cid, v = concept["id"], concept["version"]

    def hunt(who: str = "ann") -> Any:
        return client.post("/explore/hunts", json={"concept_id": cid}, headers=hdr(who))

    refused = hunt()
    assert refused.status_code == 409 and "approve" in refused.json()["detail"]
    base = f"/explore/concepts/{cid}/versions/{v}"
    assert client.post(f"{base}/submit", headers=hdr("ann")).json()["status"] == "in_review"
    assert client.post(f"{base}/approve", headers=hdr("ann")).status_code == 403
    assert hunt().status_code == 409
    approved = client.post(f"{base}/approve", headers=hdr("carol"))
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved" and approved.json()["approved_by"] == "carol"

    out = hunt()
    assert out.status_code == 200, out.text
    h = out.json()
    assert h["basis"] == "governed" and h["lead_count"] == len(h["leads"]) > 0
    assert h["population"]["rows"] > 1000 and h["population"]["subjects"] > h["lead_count"]
    counts = [x["matches"] for x in h["leads"]]
    assert counts == sorted(counts, reverse=True) and min(counts) >= 5
    blob = json.dumps(h)
    assert [x for x in raw_identifiers(data_dir) if x in blob] == []
    meta = client.get(f"/handles/{h['handle']}", headers=hdr("ann")).json()
    assert meta["assumption"] is False
    assert client.get(f"/handles/{h['handle']}/export", headers=hdr("ann")).status_code == 200
    assert {"explore.finding_promoted", "concept.approved", "explore.hunt"} <= set(kinds(data_dir))


def test_a_personal_concept_is_never_hunted(
    client: TestClient, explored: list[dict[str, Any]]
) -> None:
    run_id = explored[-1]["run_id"]
    finding = [e["finding"] for e in explored if e["event"] == "finding"][1]
    r = client.post(
        f"/explore/runs/{run_id}/findings/{finding['id']}/promote",
        json={"scope": "personal"},
        headers=hdr("ann"),
    )
    assert r.status_code == 201 and r.json()["scope"] == "personal"
    h = client.post(
        "/explore/hunts",
        json={"concept_id": r.json()["id"], "scope": "personal"},
        headers=hdr("ann"),
    )
    assert h.status_code == 409


def test_the_review_of_decided_alerts_runs_on_the_same_routes(
    client: TestClient, data_dir: Path
) -> None:
    events = run_to_end(client, "qa_review")
    findings = [e["finding"] for e in events if e["event"] == "finding"]
    planted = build_demo_bank(data_dir / "explore-demo").key["planted_errors"]
    assert len(findings) == len(planted)
    assert all(f["handles"] and f["basis"] == "exploratory" for f in findings)


def test_exploration_off_answers_503(tmp_path: Path) -> None:
    c = TestClient(create_app(Settings(data_dir=tmp_path, auth_tokens=SPEC)))
    assert c.get("/explore/sources", headers=hdr("ann")).status_code == 503
    assert c.post("/explore/runs", json={"source": "bank"}, headers=hdr("ann")).status_code == 503
