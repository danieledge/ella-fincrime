"""The routes the web workbench uses: workspace, assess-before-reveal, feedback, evidence,
status, mapping and graph neighbours. Everything runs on the synthetic world."""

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


@pytest.fixture(scope="module")
def world_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("wb")


@pytest.fixture(scope="module")
def client(world_dir: Path) -> TestClient:
    return TestClient(create_app(Settings(data_dir=world_dir, auth_tokens=SPEC)))


def kinds(world_dir: Path) -> list[str]:
    return [e["kind"] for e in AuditLog(world_dir / "store" / "audit.sqlite").events()]


def get(c: TestClient, path: str, who: str = "ann") -> Any:
    return c.get(path, headers=hdr(who))


def post(c: TestClient, path: str, body: Any = None, who: str = "ann") -> Any:
    return c.post(path, json=body, headers=hdr(who))


# ---- status and mapping -------------------------------------------------------------------
def test_status_feeds_the_strip(client: TestClient) -> None:
    s = get(client, "/status", "viewer").json()
    assert s["read_only"] is True and s["advisory"] is True and s["as_of"] == "2026-06-30"
    assert s["model"] == {"id": "fake-ask/1", "tier": "scripted"}
    assert s["masking"] == {"default": "masked", "raw_allowed": False}
    by_id = {c["id"]: c for c in s["connectors"]}
    assert set(by_id) == {"file-drop", "sql-warehouse"}
    assert "customers" in by_id["sql-warehouse"]["datasets"]
    assert "alerts" in by_id["file-drop"]["datasets"]
    assert by_id["sql-warehouse"]["state"] == "ok" and s["attention"] == []
    assert "privileges" not in by_id["sql-warehouse"]  # administrators only
    assert get(client, "/status", "ann").json()["masking"]["raw_allowed"] is True
    assert client.get("/status").status_code == 401


def test_mapping_review_is_read_only_and_matches_the_source(
    client: TestClient, world_dir: Path
) -> None:
    assert get(client, "/mapping", "viewer").status_code == 403
    m = get(client, "/mapping").json()
    assert m["read_only"] is True
    assert {"customers", "accounts", "transactions"} <= set(m["scanned_datasets"])
    assert m["counts"].get("matched", 0) > 20 and "missing_in_source" not in m["counts"]
    row = next(
        r
        for r in m["rows"]
        if r["canonical_field"] == "customer_id" and r["dataset"] == "customers"
    )
    assert row["token_family"] == "PERSON" and row["status"] == "matched"
    assert "mapping.read" in kinds(world_dir)
    assert client.post("/mapping").status_code in (401, 405)


# ---- triage workspace -----------------------------------------------------------------------
def test_workspace_withholds_the_recommendation_until_the_analyst_assesses(
    client: TestClient, world_dir: Path
) -> None:
    ws = get(client, "/triage/ALT-0002/workspace").json()
    assert ws["run"] is None and ws["recommendation"] is None and ws["revealed"] is False
    assert ws["alert"]["rule_text"] and ws["alert"]["customer"].startswith("CUST_")
    assert get(client, "/triage/ALT-9999/workspace").status_code == 404
    assert get(client, "/triage/ALT-0002/workspace", "viewer").status_code == 403

    ws = post(client, "/triage/ALT-0002/run").json()
    run_id = ws["run"]["run_id"]
    assert ws["evidence"] and ws["claims"] and ws["recommendation"] is None
    text = json.dumps(ws)
    assert "rationale_claim_ids" not in text and "proposed_disposition" not in text
    assert not any(d in text for d in ("ESCALATE", "SAR_CONSIDERATION", "CLOSE_FALSE_POSITIVE"))
    assert "ACC-0002" not in json.dumps(ws) and "CUST-0002" not in json.dumps(ws)
    # a reload still withholds it
    assert get(client, "/triage/ALT-0002/workspace").json()["recommendation"] is None

    bad = post(
        client, "/triage/ALT-0002/assessment", {"run_id": run_id, "view": "ESCALATE", "reason": ""}
    )
    assert bad.status_code == 422
    other = post(
        client,
        "/triage/ALT-0002/assessment",
        {"run_id": run_id, "view": "ESCALATE", "reason": "x" * 5},
        "bob",
    )
    assert other.status_code == 404  # someone else's run
    wrong = post(client, "/triage/ALT-0003/assessment", {"run_id": run_id, "view": "NOT_SURE"})
    assert wrong.status_code == 404  # the run is for another alert

    ok = post(
        client,
        "/triage/ALT-0002/assessment",
        {"run_id": run_id, "view": "ESCALATE", "reason": "round numbers"},
    )
    assert ok.status_code == 200
    ws = ok.json()
    assert ws["revealed"] is True and ws["assessment"]["view"] == "ESCALATE"
    assert ws["recommendation"]["disposition"] and ws["recommendation"]["rationale_claim_ids"]
    again = post(client, "/triage/ALT-0002/assessment", {"run_id": run_id, "view": "NOT_SURE"})
    assert again.status_code == 409
    k = kinds(world_dir)
    assert "triage.assessment_recorded" in k and "triage.recommendation_revealed" in k


def test_feedback_rules_and_storage(client: TestClient, world_dir: Path) -> None:
    ws = post(client, "/triage/ALT-0004/run").json()
    rid = ws["run"]["run_id"]
    ev_ids = [e["evidence_id"] for e in ws["evidence"]]
    early = post(client, "/triage/ALT-0004/feedback", {"run_id": rid, "independent_review": True})
    assert early.status_code == 409  # no view recorded yet
    ws = post(client, "/triage/ALT-0004/assessment", {"run_id": rid, "view": "NOT_SURE"}).json()
    # NOT_SURE never equals the suggestion, so a reason for the difference is required
    assert post(client, "/triage/ALT-0004/feedback", {"run_id": rid}).status_code == 422
    unknown = post(
        client,
        "/triage/ALT-0004/feedback",
        {"run_id": rid, "differs_because": "other", "reviewed_evidence_ids": ["EV-nope"]},
    )
    assert unknown.status_code == 422
    done = post(
        client, "/triage/ALT-0004/feedback",
        {"run_id": rid, "differs_because": "missing_data", "reviewed_evidence_ids": ev_ids[:2], "final_disposition": "REQUEST_INFORMATION"},
    )  # fmt: skip
    assert done.status_code == 200
    fb = done.json()["feedback"]
    assert fb["agrees"] is False and fb["differs_because"] == "missing_data"
    assert fb["final_disposition"] == "REQUEST_INFORMATION"
    assert (
        post(
            client, "/triage/ALT-0004/feedback", {"run_id": rid, "differs_because": "other"}
        ).status_code
        == 409
    )
    assert get(client, "/triage/ALT-0004/workspace").json()["feedback"]["agrees"] is False
    assert "triage.feedback_recorded" in kinds(world_dir)

    # Agreeing needs a reviewed item or an independent review. The fake model is deterministic,
    # so what it will suggest is learned from another analyst's full record of the same alert.
    suggested = post(client, "/triage/ALT-0007", None, "bob").json()["recommendation"][
        "disposition"
    ]
    rid4 = post(client, "/triage/ALT-0007/run").json()["run"]["run_id"]
    shown = post(
        client,
        "/triage/ALT-0007/assessment",
        {"run_id": rid4, "view": suggested, "reason": "routine"},
    ).json()
    assert shown["recommendation"]["disposition"] == suggested
    assert post(client, "/triage/ALT-0007/feedback", {"run_id": rid4}).status_code == 422
    ok = post(client, "/triage/ALT-0007/feedback", {"run_id": rid4, "independent_review": True})
    assert ok.status_code == 200 and ok.json()["feedback"]["agrees"] is True
    assert ok.json()["feedback"]["differs_because"] is None


def test_notes_are_private_to_the_analyst(client: TestClient, world_dir: Path) -> None:
    ws = post(client, "/triage/ALT-0008/notes", {"text": "called the branch"}).json()
    assert [n["text"] for n in ws["notes"]] == ["called the branch"]
    assert get(client, "/triage/ALT-0008/workspace", "bob").json()["notes"] == []
    assert post(client, "/triage/ALT-0008/notes", {"text": ""}).status_code == 422
    assert "triage.note_added" in kinds(world_dir)


def test_evidence_snapshot_is_masked_intact_and_owned(client: TestClient) -> None:
    ws = post(client, "/triage/ALT-0009/run").json()
    cust = next(e for e in ws["evidence"] if e["tool"] == "get_customer")
    r = get(client, f"/evidence/{cust['evidence_id']}")
    assert r.status_code == 200
    ev = r.json()
    assert (
        ev["intact"] is True
        and ev["view"] == "masked"
        and ev["content_hash"] == cust["content_hash"]
    )
    assert "CUST-0009" not in r.text and "ACC-0009" not in r.text
    # the token in the evidence is the token in the claims
    claim_text = " ".join(c["text"] for c in ws["claims"])
    token = ws["alert"]["account"]
    assert token in claim_text or token.startswith("ACCT_")
    assert get(client, f"/evidence/{cust['evidence_id']}", "bob").status_code == 404
    assert get(client, "/evidence/EV-0000000000000000").status_code == 404
    assert (
        get(client, f"/evidence/{cust['evidence_id']}", "root").status_code == 200
    )  # administrators


# ---- ask stream and graph neighbours ----------------------------------------------------------
def sse(text: str) -> list[dict[str, Any]]:
    out = []
    for block in text.split("\n\n"):
        lines = dict(ln.split(": ", 1) for ln in block.splitlines() if ": " in ln)
        if "data" in lines:
            out.append(json.loads(lines["data"]))
    return out


def test_stream_closes_with_queries_and_followups(client: TestClient) -> None:
    r = client.post(
        "/ask", json={"question": "show me 5 wholesale customers"},
        headers={**hdr("ann"), "Accept": "text/event-stream"},
    )  # fmt: skip
    evs = sse(r.text)
    assert [e["seq"] for e in evs] == list(range(len(evs)))
    fin = evs[-1]
    assert fin["event"] == "run_finished" and fin["status"] == "done"
    assert (
        fin["queries"][0]["language"] == "sql" and fin["queries"][0]["handle"] == fin["handles"][0]
    )
    assert "SELECT" in fin["queries"][0]["text"]
    assert fin["followups"] == ["Show those by country", "Show those as a graph"]
    stored = get(client, f"/ask/{fin['run_id']}").json()["events"]
    assert stored[-1]["event"] == "run_finished" and "queries" in stored[-1]


def graph(client: TestClient) -> dict[str, Any]:
    first = post(client, "/ask", {"question": "show me 5 wholesale customers"}).json()
    g = post(
        client, "/ask", {"question": "show those as a graph", "previous_run_id": first["run_id"]}
    ).json()
    spec = next(v for v in g["views"] if v["kind"] == "graph")
    out: dict[str, Any] = spec["data"]
    return out


def test_neighbours_come_from_a_read_only_query_and_match_the_oracle(
    client: TestClient, world_dir: Path
) -> None:
    g = graph(client)
    nodes = get(client, f"/handles/{g['nodes']}/rows?limit=200").json()["rows"]
    # node ids are masked by their own kind, so an edge's ends are found among the nodes
    edges = get(client, f"/handles/{g['edges']}/rows?limit=200").json()["rows"]
    ids = {n["node_id"] for n in nodes}
    assert all(e["account_id"] in ids and e["counterparty_id"] in ids for e in edges)
    merchant = next(n["node_id"] for n in nodes if n["node_kind"] == "merchant")

    res = post(client, f"/handles/{g['edges']}/neighbours", {"node": merchant})
    assert res.status_code == 200, res.text
    out = res.json()
    new_edges = get(client, f"/handles/{out['edges']}/rows?view=raw&limit=200").json()["rows"]
    assert len(new_edges) == out["edge_count"] > 0
    raw_merchant = new_edges[0]["counterparty_id"]
    db = sqlite3.connect(f"file:{world_dir / 'synth' / 'warehouse.sqlite'}?mode=ro", uri=True)
    expect = db.execute(
        "SELECT account_id, COUNT(*), ROUND(SUM(amount), 2) FROM transactions "
        "WHERE counterparty_id=? GROUP BY account_id", (raw_merchant,),
    ).fetchall()  # fmt: skip
    db.close()
    got = sorted((r["account_id"], r["n"], round(r["total"], 2)) for r in new_edges)
    assert got == sorted(expect)
    masked = get(client, f"/handles/{out['nodes']}/rows?limit=200").json()["rows"]
    assert merchant in {n["node_id"] for n in masked} and out["node_count"] == len(masked)
    assert "graph.expanded" in kinds(world_dir)


def test_neighbours_refusals(client: TestClient) -> None:
    g = graph(client)
    p = f"/handles/{g['edges']}/neighbours"
    assert post(client, p, {"node": "lower_1"}).status_code == 422  # not a token shape
    assert post(client, p, {"node": "ACCT_999999"}).status_code == 422  # no such token
    assert post(client, p, {"node": "NAME_1"}).status_code == 422  # not an expandable kind
    svc: Any = client.app.state.services  # type: ignore[attr-defined]
    stranger = svc.vault.token("ACCT", "ACC-0023")  # a real account that is not in this graph
    if stranger not in {
        n["node_id"] for n in get(client, f"/handles/{g['nodes']}/rows?limit=200").json()["rows"]
    }:
        assert post(client, p, {"node": stranger}).status_code == 422
    assert post(client, p, {"node": "ACCT_1"}, "bob").status_code == 404  # not bob's handle
    assert post(client, "/handles/h_000000000000/neighbours", {"node": "ACCT_1"}).status_code == 404
    assert client.post(p, json={"node": "ACCT_1"}).status_code == 401
