"""Knowledge bootstrap over HTTP: roles, audit, masking, and the end-to-end check with the ask graph."""

from __future__ import annotations

import base64
import io
import json
import sqlite3
import zipfile
from pathlib import Path
from typing import Any

from ella_api import Settings, create_app
from ella_audit import AuditLog
from ella_knowledge.synthetic import corpus
from fastapi.testclient import TestClient

from conftest import SPEC, hdr

ORACLE = (
    "SELECT customer_id FROM customers WHERE segment_code IN ('W1','W2') AND status='active' "
    "ORDER BY customer_id LIMIT 5"
)


def client(tmp: Path, who: str = "ann") -> TestClient:
    c = TestClient(create_app(Settings(data_dir=tmp, auth_tokens=SPEC)))
    c.headers.update(hdr(who))
    return c


def upload(c: TestClient, name: str = "agree", who: str = "ann", **extra: Any) -> dict[str, Any]:
    files = [
        {"path": p, "base64": base64.b64encode(b).decode()} for p, b in corpus(name).as_files()
    ]
    r = c.post("/knowledge/runs", json={"files": files, "source": name, **extra}, headers=hdr(who))
    assert r.status_code == 201, r.text
    out: dict[str, Any] = r.json()
    return out


def item_by_key(c: TestClient, run_id: str, key: str, who: str = "ann") -> dict[str, Any]:
    q = c.get(f"/knowledge/runs/{run_id}/queue?state=all", headers=hdr(who)).json()
    (it,) = [i for i in q["items"] if i["key"] == key]
    return it


def kinds(tmp: Path) -> list[str]:
    return [e["kind"] for e in AuditLog(tmp / "store" / "audit.sqlite").events()]


def oracle(tmp: Path) -> list[str]:
    db = sqlite3.connect(f"file:{tmp / 'synth' / 'warehouse.sqlite'}?mode=ro", uri=True)
    try:
        return [r[0] for r in db.execute(ORACLE).fetchall()]
    finally:
        db.close()


def test_upload_queue_item_with_citation_and_masked_samples(tmp_path: Path) -> None:
    c = client(tmp_path)
    run = upload(c)
    assert run["status"] == "done" and run["counts"]["items"] > 5
    it = item_by_key(c, run["id"], "concept|customers|wholesale_customer")
    assert it["tier"] == "A" and it["validation"] == "ok"
    d = c.get(f"/knowledge/items/{it['id']}").json()
    assert d["sources"][0]["path"] == "sql/customer_segments.sql"
    assert any("segment_code" in ln["text"] for ln in d["sources"][0]["lines"])
    assert len(d["sample_rows"]) == 5
    blob = json.dumps(d["sample_rows"])
    raw = oracle(tmp_path)
    assert all(cid not in blob for cid in raw)  # keys and names are tokens, not values
    assert "accept" in d["review_actions"]


def test_archive_upload_as_raw_body(tmp_path: Path) -> None:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for p, body in corpus("agree").as_files():
            z.writestr(p, body)
    c = client(tmp_path)
    r = c.post(
        "/knowledge/runs?source=zipped",
        content=b.getvalue(),
        headers={**hdr("ann"), "content-type": "application/zip"},
    )
    assert r.status_code == 201 and r.json()["counts"]["items"] > 5


def test_roles_and_ownership(tmp_path: Path) -> None:
    c = client(tmp_path)
    files = [{"path": "a.sql", "text": "select 1"}]
    assert (
        c.post("/knowledge/runs", json={"files": files}, headers=hdr("viewer")).status_code == 403
    )
    run = upload(c)
    # another investigator cannot see ann's run; an approver can
    assert c.get(f"/knowledge/runs/{run['id']}", headers=hdr("bob")).status_code == 404
    assert c.get(f"/knowledge/runs/{run['id']}", headers=hdr("carol")).status_code == 200
    it = item_by_key(c, run["id"], "concept|customers|wholesale_customer")
    assert (
        c.post(f"/knowledge/items/{it['id']}/accept", json={}, headers=hdr("viewer")).status_code
        == 403
    )
    assert (
        c.post(f"/knowledge/items/{it['id']}/accept", json={}, headers=hdr("bob")).status_code
        == 404
    )


def test_run_starter_cannot_approve_but_an_approver_can(tmp_path: Path) -> None:
    c = client(tmp_path)
    run = upload(c)
    it = item_by_key(c, run["id"], "concept|customers|wholesale_customer")
    r = c.post(f"/knowledge/items/{it['id']}/accept", json={"approve": True}, headers=hdr("ann"))
    assert r.status_code == 403
    r = c.post(f"/knowledge/items/{it['id']}/accept", json={"approve": True}, headers=hdr("carol"))
    assert r.status_code == 200, r.text
    assert "knowledge.item.accepted" in kinds(tmp_path)


def test_conflict_blocks_approval_until_the_owner_resolves(tmp_path: Path) -> None:
    c = client(tmp_path)
    run = upload(c, "conflict", who="carol")
    it = item_by_key(c, run["id"], "concept|customers|wholesale_customer", "carol")
    assert it["conflicts"] == 1
    r = c.post(f"/knowledge/items/{it['id']}/accept", json={"approve": True}, headers=hdr("carol"))
    assert r.status_code == 409 and "conflict" in r.json()["detail"]
    (cf,) = c.get(f"/knowledge/runs/{run['id']}/conflicts", headers=hdr("carol")).json()
    body = {"decision": "code", "note": "segment code is the rule of record"}
    assert (
        c.post(
            f"/knowledge/conflicts/{cf['id']}/resolve", json=body, headers=hdr("carol")
        ).status_code
        == 200
    )
    assert "knowledge.conflict.resolved" in kinds(tmp_path)
    cov = c.get(f"/knowledge/runs/{run['id']}/coverage", headers=hdr("carol")).json()
    assert cov["conflicts"]["open"] == 0


def test_resolving_a_conflict_needs_the_approver_role(tmp_path: Path) -> None:
    c = client(tmp_path)
    run = upload(c, "conflict")
    (cf,) = c.get(f"/knowledge/runs/{run['id']}/conflicts").json()
    r = c.post(f"/knowledge/conflicts/{cf['id']}/resolve", json={"decision": "code", "note": "x"})
    assert r.status_code == 403


def test_bulk_accept_over_http(tmp_path: Path) -> None:
    c = client(tmp_path)
    run = upload(c)
    bs = [b for b in c.get(f"/knowledge/runs/{run['id']}/batches").json() if b["size"] >= 2]
    b = bs[0]
    assert c.post(f"/knowledge/batches/{b['id']}/accept").status_code == 409
    b = c.post(f"/knowledge/batches/{b['id']}/sample").json()
    assert b["sample_size"] >= 1 and b["seed"] is not None
    reviews = [
        {"item_id": i, "verdict": "ok"} for i in b["sample"] and [s["id"] for s in b["sample"]]
    ]
    b = c.post(f"/knowledge/batches/{b['id']}/qa", json={"reviews": reviews}).json()
    assert b["status"] == "passed"
    b = c.post(f"/knowledge/batches/{b['id']}/accept").json()
    assert b["status"] == "accepted"
    assert "knowledge.batch.accepted" in kinds(tmp_path)


def test_secrets_never_appear_in_any_response(tmp_path: Path) -> None:
    c = client(tmp_path)
    cp = corpus("messy")
    run = upload(c, "messy")
    assert run["secret_findings"] >= 3
    pages = [
        c.get(f"/knowledge/runs/{run['id']}").text,
        c.get(f"/knowledge/runs/{run['id']}/queue?state=all").text,
        c.get(f"/knowledge/runs/{run['id']}/coverage").text,
    ]
    for it in c.get(f"/knowledge/runs/{run['id']}/queue?state=all").json()["items"]:
        pages.append(c.get(f"/knowledge/items/{it['id']}").text)
    for page in pages:
        assert all(s not in page for s in cp.secrets)


def test_diff_endpoint(tmp_path: Path) -> None:
    c = client(tmp_path)
    first = upload(c, "agree")
    assert c.get(f"/knowledge/runs/{first['id']}/diff").json()["baseline_run"] is None
    second = upload(c, "agree")
    d = c.get(f"/knowledge/runs/{second['id']}/diff").json()
    assert d["baseline_run"] == first["id"] and d["items"]["changed"] == []


def test_end_to_end_extracted_concept_answers_the_question(tmp_path: Path) -> None:
    c = client(tmp_path)
    run = upload(c)
    it = item_by_key(c, run["id"], "concept|customers|wholesale_customer")
    r = c.post(f"/knowledge/items/{it['id']}/accept", json={}, headers=hdr("ann"))
    assert r.status_code == 200
    ref = r.json()["accepted_ref"]
    assert ref == "shared:wholesale_customer@2"  # the seed concept is v1; this is a new version
    # the registry holds it as a version in review; a different person approves it there
    assert (
        c.post("/concepts/wholesale_customer/versions/2/approve", headers=hdr("ann")).status_code
        == 403
    )
    assert (
        c.post("/concepts/wholesale_customer/versions/2/approve", headers=hdr("carol")).status_code
        == 200
    )
    out = c.post(
        "/ask", json={"question": "show me 5 wholesale customers"}, headers=hdr("ann")
    ).json()
    assert out["pins"] == {"wholesale_customer": ["shared", 2]}
    (h,) = out["handles"]
    rows = c.get(f"/handles/{h['handle']}/rows?view=raw&limit=200", headers=hdr("ann")).json()[
        "rows"
    ]
    assert [r["customer_id"] for r in rows] == oracle(tmp_path)
