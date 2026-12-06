"""A raw value typed into a question or a concept must not reach a viewer in any response.

The canary is a real counterparty identifier the vault knows. A person can type it, and the
planner turns the token back into it, so it lands in compiled SQL, the IR, the query spec, the
stored question and a concept preview. Only the raw view, for investigators, may show it, and
that read is audited.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from ella_api import Settings, create_app
from ella_audit import AuditLog
from ella_llm import ScriptedAskModel
from fastapi.testclient import TestClient

from conftest import SPEC, hdr


@pytest.fixture(scope="module")
def world_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("mask")


def teach_model(canary: str) -> ScriptedAskModel:
    """Reads the canary out of the question the way a model might, and teaches a concept with it."""

    def understand(p: dict[str, Any]) -> dict[str, Any]:
        if "means" in p["question"]:
            return {
                "kind": "concept_teaching",
                "teach": {
                    "id": "canary_group", "label": "canary group", "synonyms": ["canary"],
                    "entity": "customers",
                    "expr": {"in": {"field": "customer_id", "values": [canary]}},
                    "description": f"Customers {canary}.",
                },
            }  # fmt: skip
        return {"kind": "data_question", "terms": [{"text": "recent", "entity": "transactions"}]}

    return ScriptedAskModel(overrides={"understand_request": understand})


@pytest.fixture(scope="module")
def client(world_dir: Path) -> TestClient:
    c = TestClient(create_app(Settings(data_dir=world_dir, auth_tokens=SPEC)))
    return c


def audit_kinds(world_dir: Path) -> list[str]:
    return [e["kind"] for e in AuditLog(world_dir / "store" / "audit.sqlite").events()]


@pytest.fixture(scope="module")
def canary(client: TestClient, world_dir: Path) -> dict[str, str]:
    db = sqlite3.connect(f"file:{world_dir / 'synth' / 'warehouse.sqlite'}?mode=ro", uri=True)
    cp = db.execute(
        "SELECT counterparty_id FROM transactions GROUP BY 1 ORDER BY COUNT(*) DESC LIMIT 1"
    ).fetchone()[0]
    db.close()
    svc: Any = client.app.state.services  # type: ignore[attr-defined]
    return {"raw": cp, "token": svc.vault.token("MERCHANT", cp)}


def ask(client: TestClient, who: str, question: str, **kw: Any) -> dict[str, Any]:
    r = client.post("/ask", json={"question": question, **kw}, headers=hdr(who))
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


def has(obj: Any, needle: str) -> bool:
    return needle in json.dumps(obj, ensure_ascii=False)


def test_typed_raw_value_never_reaches_a_viewer(
    client: TestClient, canary: dict[str, str], world_dir: Path
) -> None:
    raw, tok = canary["raw"], canary["token"]
    # typed raw, as a person might paste it from the source system
    out = ask(client, "viewer", f"show me 5 customers with recent transactions to {raw}")
    assert out["status"] == "done"
    assert not has(out, raw) and has(out["queries"], tok)
    rid, h = out["run_id"], out["handles"][0]["handle"]

    for path in (
        f"/ask/{rid}",
        f"/ask/{rid}/replay",
        f"/handles/{h}",
        f"/handles/{h}/rows",
        f"/evidence/{out['handles'][0]['evidence_id']}",
    ):
        r = client.get(path, headers=hdr("viewer"))
        assert r.status_code in (200, 404), (path, r.text)
        assert raw not in r.text, path

    # the stream, from a fresh question
    r = client.post(
        "/ask",
        json={"question": f"show me 5 customers with recent transactions to {raw}"},
        headers={**hdr("viewer"), "Accept": "text/event-stream"},
    )
    assert r.status_code == 200 and "event: run_finished" in r.text
    assert raw not in r.text and tok in r.text

    # the raw form is refused to a viewer and audited
    for path in (f"/ask/{rid}?view=raw", f"/handles/{h}?view=raw"):
        assert client.get(path, headers=hdr("viewer")).status_code == 403
    kinds = audit_kinds(world_dir)
    assert "ask.raw_denied" in kinds and "handles.raw_denied" in kinds


def test_an_investigator_gets_the_raw_form_and_it_is_audited(
    client: TestClient, canary: dict[str, str], world_dir: Path
) -> None:
    raw, tok = canary["raw"], canary["token"]
    out = ask(client, "ann", f"show me 5 customers with recent transactions to {tok}")
    rid, h = out["run_id"], out["handles"][0]["handle"]
    assert not has(out, raw)  # the reply to the POST itself is masked for everyone
    masked = client.get(f"/handles/{h}", headers=hdr("ann")).json()
    assert masked["view"] == "masked" and raw not in json.dumps(masked)

    before = audit_kinds(world_dir).count("handles.raw_read")
    raw_meta = client.get(f"/handles/{h}?view=raw", headers=hdr("ann")).json()
    assert raw in raw_meta["provenance"]["compiled_sql"] and raw_meta["view"] == "raw"
    raw_run = client.get(f"/ask/{rid}?view=raw", headers=hdr("ann")).json()
    assert raw in raw_run["output"]["queries"][0]["sql"]
    kinds = audit_kinds(world_dir)
    assert kinds.count("handles.raw_read") == before + 1 and "ask.raw_read" in kinds
    ev = [
        e
        for e in AuditLog(world_dir / "store" / "audit.sqlite").events()
        if e["kind"] == "ask.raw_read"
    ]
    assert ev[-1]["payload"]["subject"] == "ann" and ev[-1]["payload"]["run_id"] == rid


@pytest.fixture(scope="module")
def teaching(world_dir: Path, canary: dict[str, str]) -> TestClient:
    """A second app on the same stores whose model teaches a concept from what was typed."""
    app = create_app(
        Settings(data_dir=world_dir, auth_tokens=SPEC), ask_model=teach_model(canary["raw"])
    )
    app.state.services.vault.token("PERSON", canary["raw"])  # also known as an identifier
    return TestClient(app)


def test_a_raw_value_in_a_concept_teaching_message_is_masked(
    teaching: TestClient, canary: dict[str, str]
) -> None:
    raw = canary["raw"]
    c = teaching
    out = ask(c, "viewer", f"canary means customer {raw}")
    assert out["status"] == "waiting" and out["interrupt"]
    assert not has(out, raw)
    r = c.get(f"/ask/{out['run_id']}", headers=hdr("viewer"))
    assert raw not in r.text
    r = c.post(
        f"/ask/{out['run_id']}/respond",
        json={"interrupt_id": out["interrupt"]["interrupt_id"], "choice": "yes", "stream": True},
        headers=hdr("viewer"),
    )
    assert r.status_code == 200 and raw not in r.text


def test_concept_endpoints_mask_definitions_for_everyone_but_raw_readers(
    teaching: TestClient, canary: dict[str, str], world_dir: Path
) -> None:
    raw = canary["raw"]
    client = teaching
    body = {
        "scope": "personal",
        "definition": {
            "id": "canary_set", "entity": "customers", "label": "canary set", "synonyms": [],
            "owner": "group:x",
            "expr": {"in": {"field": "customer_id", "values": [raw]}},
        },
    }  # fmt: skip
    r = client.post("/concepts", json=body, headers=hdr("ann"))
    assert r.status_code == 201, r.text
    assert raw not in r.text  # the echo is masked too
    masked = client.get("/concepts/canary_set?scope=personal", headers=hdr("ann"))
    assert masked.status_code == 200 and raw not in masked.text
    assert raw not in client.get("/concepts", headers=hdr("ann")).text
    pv = client.post("/concepts/preview", json=body, headers=hdr("ann"))
    assert pv.status_code == 200 and raw not in pv.text

    assert client.get("/concepts?view=raw", headers=hdr("viewer")).status_code == 403
    rawr = client.get("/concepts/canary_set?scope=personal&view=raw", headers=hdr("ann"))
    assert rawr.status_code == 200 and raw in rawr.text
    assert "concepts.raw_read" in audit_kinds(world_dir)
    assert "concepts.raw_denied" in audit_kinds(world_dir)
