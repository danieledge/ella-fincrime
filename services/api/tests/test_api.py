from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from ella_api import Settings, create_app
from ella_audit import AuditLog
from ella_llm import FakeChatModel
from fastapi.testclient import TestClient

from conftest import SPEC, file_sha256, hdr, make_client


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    return make_client(tmp_path)


def test_alerts_mirror_the_feed(client: TestClient) -> None:
    r = client.get("/alerts?view=raw")
    assert r.status_code == 200 and len(r.json()) == 23
    assert {"alert_id", "scenario", "customer_id", "window_start", "narrative"} <= set(r.json()[0])


def test_route_table_is_get_plus_one_post(client: TestClient) -> None:
    methods = {
        (m, r.path)  # type: ignore[attr-defined]
        for r in client.app.routes  # type: ignore[attr-defined]
        for m in getattr(r, "methods", set())
        if m not in {"HEAD", "OPTIONS"} and not r.path.startswith(("/docs", "/redoc", "/openapi"))  # type: ignore[attr-defined]
    }
    assert {m for m, _ in methods} == {"GET", "POST"}
    assert {p for m, p in methods if m == "POST"} == {
        "/triage/{alert_id}",
        "/connectors/{connector_id}/privilege-acknowledgement",
        "/connectors/{connector_id}/privilege-acknowledgement/revoke",
        # releases of an approved mapping: draft, shadow, live, retired (own store only)
        "/shadow/releases",
        "/shadow/releases/{release_id}/start",
        "/shadow/releases/{release_id}/rate",
        "/shadow/releases/{release_id}/promote",
        "/shadow/releases/{release_id}/retire",
        # exploration reads its source; runs, drafts and approvals go to the assistant's own stores
        "/explore/runs",
        "/explore/runs/{run_id}/findings/{finding_id}/promote",
        "/explore/concepts/{cid}/versions/{version}/submit",
        "/explore/concepts/{cid}/versions/{version}/approve",
        "/explore/concepts/{cid}/versions/{version}/request-changes",
        "/explore/hunts",
        # the ask path and concept governance write only to the assistant's own stores
        "/ask",
        "/ask/{run_id}/respond",
        "/concepts",
        "/concepts/preview",
        "/concepts/{cid}/versions/{version}/submit",
        "/concepts/{cid}/versions/{version}/approve",
        "/concepts/{cid}/versions/{version}/request-changes",
        "/concepts/{cid}/promote",
        "/concepts/{cid}/retire",
        # analyst feedback and notes go to the assistant's own store; neighbours is a read
        "/triage/{alert_id}/run",
        "/triage/{alert_id}/assessment",
        "/triage/{alert_id}/feedback",
        "/triage/{alert_id}/notes",
        "/handles/{handle_id}/neighbours",
        # triage extras and investigations write only to the assistant's own stores (or nothing, for
        # challenge and rationale, which are POST because they run a graph or record an audit event)
        "/triage/{alert_id}/challenge",
        "/triage/{alert_id}/rationale",
        "/triage/{alert_id}/promote",
        "/investigations",
        "/investigations/{inv_id}/items",
        "/investigations/{inv_id}/items/{item_id}/remove",
        "/investigations/{inv_id}/items/{item_id}/move",
        "/investigations/{inv_id}/annotations",
        "/investigations/{inv_id}/export",
        # knowledge bootstrap: uploads and review decisions go to its own store and the concept registry
        "/knowledge/runs",
        "/knowledge/items/{item_id}/accept",
        "/knowledge/items/{item_id}/edit",
        "/knowledge/items/{item_id}/reject",
        "/knowledge/batches/{batch_id}/sample",
        "/knowledge/batches/{batch_id}/qa",
        "/knowledge/batches/{batch_id}/accept",
        "/knowledge/conflicts/{conflict_id}/resolve",
        # source discovery: runs, review decisions and activation write only to its own store
        "/discovery/runs",
        "/discovery/runs/{run_id}/cancel",
        "/discovery/runs/{run_id}/decisions",
        "/discovery/runs/{run_id}/bulk-accept",
        "/discovery/runs/{run_id}/qa/confirm",
        "/discovery/runs/{run_id}/approve",
        "/discovery/connectors/{connector_id}/versions/{version}/activate",
        "/discovery/connectors/{connector_id}/deactivate",
        "/discovery/connectors/{connector_id}/drift",
    }
    assert client.put("/alerts").status_code == 405 and client.delete("/alerts").status_code == 405
    assert client.post("/alerts").status_code == 405


def test_triage_run_replay_roundtrip(client: TestClient) -> None:
    r = client.post("/triage/ALT-0001")
    assert r.status_code == 200
    out = r.json()
    assert (
        out["status"] == "completed"
        and out["claims"]
        and all(c["evidence_ids"] for c in out["claims"])
    )

    stored = client.get(f"/runs/{out['run_id']}")
    assert stored.status_code == 200
    body = stored.json()
    notice = out.pop("free_text_notice")  # added to the response, not part of the stored record
    assert body["output"] == out and len(body["output_sha256"]) == 64
    assert body["free_text_notice"] == notice
    assert body["inputs"]["model_id"] == "fake-chat/1"

    rep = client.get(f"/runs/{out['run_id']}/replay")
    assert rep.status_code == 200
    assert rep.json() == {
        "run_id": out["run_id"],
        "match": True,
        "output_sha256": body["output_sha256"],
        "free_text_notice": notice,
    }


def test_unknown_alert_and_run(client: TestClient) -> None:
    assert client.post("/triage/ALT-9999").status_code == 404
    assert client.get("/runs/nope").status_code == 404
    assert client.get("/runs/nope/replay").status_code == 404


def test_all_alerts_triage_and_replay_over_http(client: TestClient) -> None:
    ids = [a["alert_id"] for a in client.get("/alerts").json()]
    runs = [client.post(f"/triage/{a}").json() for a in ids]
    assert all(r["status"] == "completed" for r in runs)
    assert all(client.get(f"/runs/{r['run_id']}/replay").json()["match"] for r in runs)


def test_replay_refuses_when_the_pinned_model_is_gone(tmp_path: Path) -> None:
    c = make_client(tmp_path)
    rid = c.post("/triage/ALT-0001").json()["run_id"]
    c2 = TestClient(
        create_app(
            Settings(data_dir=tmp_path, auth_tokens=SPEC),
            model=FakeChatModel(model_id="fake-chat/2"),
        )
    )
    c2.headers.update(hdr("ann"))
    r = c2.get(f"/runs/{rid}/replay")
    assert r.status_code == 409 and "pinned" in r.json()["detail"]


def test_replay_detects_a_tampered_evidence_snapshot(tmp_path: Path) -> None:
    c = make_client(tmp_path)
    rid = c.post("/triage/ALT-0001").json()["run_id"]
    db = sqlite3.connect(tmp_path / "store" / "evidence.sqlite", isolation_level=None)
    db.execute("DROP TRIGGER evidence_no_update")
    db.execute("UPDATE evidence SET snapshot = '[]' WHERE tool = 'search_transactions'")
    r = c.get(f"/runs/{rid}/replay")
    assert r.status_code == 409 and r.json()["detail"]["match"] is False


def test_runs_cannot_be_edited_in_the_store(tmp_path: Path) -> None:
    c = make_client(tmp_path)
    c.post("/triage/ALT-0001")
    db = sqlite3.connect(tmp_path / "store" / "runs.sqlite", isolation_level=None)
    with pytest.raises(sqlite3.DatabaseError, match="immutable"):
        db.execute("UPDATE runs SET status = 'x'")


def test_sources_untouched_and_audit_chain_intact_after_triage(tmp_path: Path) -> None:
    c = make_client(tmp_path)
    synth = tmp_path / "synth"
    watched = [synth / "warehouse.sqlite", *sorted((synth / "feed").iterdir())]
    before = [file_sha256(p) for p in watched]
    rid = c.post("/triage/ALT-0002").json()["run_id"]
    c.get(f"/runs/{rid}/replay")
    assert [file_sha256(p) for p in watched] == before
    log = AuditLog(tmp_path / "store" / "audit.sqlite")
    assert log.verify().ok
    kinds = [e["kind"] for e in log.events() if not e["kind"].startswith("concept.")]
    assert (
        kinds[0] == "triage.started" and "triage.finished" in kinds and kinds[-1] == "run.replayed"
    )
    assert log.events("run.replayed")[0]["payload"]["match"] is True


def test_settings_come_from_the_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("ELLA_DATA_DIR", str(tmp_path / "d"))
    monkeypatch.setenv("ELLA_SYNTH_SEED", "11")
    monkeypatch.setenv("ELLA_MAX_REPAIR_ROUNDS", "4")
    s = Settings.from_env()
    assert (s.data_dir, s.synth_seed, s.max_repair_rounds) == (tmp_path / "d", 11, 4)


def test_settings_hold_hashes_and_urls_never_credentials() -> None:
    import dataclasses

    names = {f.name for f in dataclasses.fields(Settings)}
    assert not {n for n in names if "password" in n or n.endswith(("_key", "_secret"))}
    assert {"data_dir", "auth_tokens", "jwt_jwks_url", "insecure_dev"} <= names
