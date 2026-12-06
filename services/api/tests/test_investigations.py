"""Investigation boards: pinning, order, annotations, the narrative export and its audit."""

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
    return tmp_path_factory.mktemp("inv")


@pytest.fixture(scope="module")
def client(world_dir: Path) -> TestClient:
    return TestClient(create_app(Settings(data_dir=world_dir, auth_tokens=SPEC)))


def audit(world_dir: Path, kind: str) -> list[dict[str, Any]]:
    return [e for e in AuditLog(world_dir / "store" / "audit.sqlite").events() if e["kind"] == kind]


def req(c: TestClient, method: str, path: str, body: Any = None, who: str = "ann") -> Any:
    return c.request(method, path, json=body, headers=hdr(who))


@pytest.fixture(scope="module")
def promoted(client: TestClient) -> dict[str, Any]:
    req(client, "POST", "/triage/ALT-0002/run")
    return req(client, "POST", "/triage/ALT-0002/promote").json()["investigation"]


def test_every_route_needs_the_investigator_role(
    client: TestClient, promoted: dict[str, Any]
) -> None:
    iid = promoted["investigation_id"]
    calls = [
        ("GET", "/investigations", None), ("POST", "/investigations", {"title": "abc"}),
        ("GET", f"/investigations/{iid}", None), ("POST", f"/investigations/{iid}/items", {"kind": "evidence", "evidence_id": "EV-x"}),
        ("POST", f"/investigations/{iid}/items/1/remove", None),
        ("POST", f"/investigations/{iid}/items/1/move", {"direction": "up"}),
        ("POST", f"/investigations/{iid}/annotations", {"text": "x"}),
        ("POST", f"/investigations/{iid}/export", None),
    ]  # fmt: skip
    for m, p, b in calls:
        assert req(client, m, p, b, "viewer").status_code == 403, (m, p)
        assert client.request(m, p, json=b).status_code == 401, (m, p)
        # someone else's investigation looks like a missing one
        if "{" not in p and iid in p:
            assert req(client, m, p, b, "bob").status_code == 404, (m, p)
    assert req(client, "GET", "/investigations", None, "bob").json() == []
    assert len(req(client, "GET", "/investigations", None, "root").json()) >= 1  # administrator


def test_board_order_pins_and_annotations(client: TestClient, world_dir: Path) -> None:
    inv = req(client, "POST", "/investigations", {"title": "Manual board"}).json()
    iid = inv["investigation_id"]
    assert inv["items"] == 0 and iid.startswith("INV-")
    ws = req(client, "GET", "/triage/ALT-0002/workspace").json()
    ev = [e["evidence_id"] for e in ws["evidence"]]
    a = req(
        client, "POST", f"/investigations/{iid}/items", {"kind": "evidence", "evidence_id": ev[0]}
    )
    assert a.status_code == 200 and a.json()["item_list"][0]["tool"] == "get_alert"
    b = req(
        client, "POST", f"/investigations/{iid}/items", {"kind": "evidence", "evidence_id": ev[1]}
    )
    assert [i["position"] for i in b.json()["item_list"]] == [1, 2]
    dup = req(
        client, "POST", f"/investigations/{iid}/items", {"kind": "evidence", "evidence_id": ev[0]}
    )
    assert dup.status_code == 409
    # evidence of someone else, or that does not exist, cannot be pinned
    assert (
        req(
            client,
            "POST",
            f"/investigations/{iid}/items",
            {"kind": "evidence", "evidence_id": "EV-0000000000000000"},
        ).status_code
        == 404
    )
    assert (
        req(client, "POST", f"/investigations/{iid}/items", {"kind": "evidence"}).status_code == 422
    )
    # order
    first, second = [i["item_id"] for i in b.json()["item_list"]]
    mv = req(
        client, "POST", f"/investigations/{iid}/items/{second}/move", {"direction": "up"}
    ).json()
    assert [i["item_id"] for i in mv["item_list"]] == [second, first]
    again = req(
        client, "POST", f"/investigations/{iid}/items/{second}/move", {"direction": "up"}
    ).json()
    assert [i["item_id"] for i in again["item_list"]] == [second, first]  # already first: no change
    assert (
        req(
            client, "POST", f"/investigations/{iid}/items/999/move", {"direction": "up"}
        ).status_code
        == 404
    )
    # annotations are kept as written, with initials and time, on the board or on an item
    n1 = req(
        client,
        "POST",
        f"/investigations/{iid}/annotations",
        {"text": "Ask ops about the payee.", "item_id": first},
    ).json()
    n2 = req(client, "POST", f"/investigations/{iid}/annotations", {"text": "General note."}).json()
    assert n2["annotations"] == 2
    note = n1["annotation_list"][0]
    assert note["initials"] == "AN" and note["author"] == "ann" and note["at"].endswith("+00:00")
    assert (
        req(
            client, "POST", f"/investigations/{iid}/annotations", {"text": "x", "item_id": 999}
        ).status_code
        == 404
    )
    with sqlite3.connect(world_dir / "store" / "investigations.sqlite") as db:
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            db.execute("UPDATE inv_annotations SET text='changed'")
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            db.execute("DELETE FROM inv_annotations")
    rm = req(client, "POST", f"/investigations/{iid}/items/{second}/remove").json()
    assert [i["item_id"] for i in rm["item_list"]] == [first]
    assert req(client, "POST", f"/investigations/{iid}/items/{second}/remove").status_code == 404
    k = {e["kind"] for e in AuditLog(world_dir / "store" / "audit.sqlite").events()}
    assert {"investigation.created", "investigation.item_pinned", "investigation.item_moved",
            "investigation.annotated", "investigation.item_removed"} <= k  # fmt: skip


def test_pinning_a_view_checks_the_spec_and_the_handles(
    client: TestClient, promoted: dict[str, Any]
) -> None:
    iid = req(client, "POST", "/investigations", {"title": "Widgets"}).json()["investigation_id"]
    spec = next(i["spec"] for i in promoted["item_list"] if i["kind"] == "widget")
    ok = req(client, "POST", f"/investigations/{iid}/items", {"kind": "widget", "spec": spec})
    assert ok.status_code == 200 and ok.json()["item_list"][0]["spec"]["id"] == spec["id"]
    assert (
        req(
            client, "POST", f"/investigations/{iid}/items", {"kind": "widget", "spec": spec}
        ).status_code
        == 409
    )
    bad = req(
        client,
        "POST",
        f"/investigations/{iid}/items",
        {"kind": "widget", "spec": {**spec, "kind": "nonsense"}},
    )
    assert bad.status_code == 422
    foreign = req(
        client, "POST", f"/investigations/{iid}/items", {"kind": "widget", "spec": spec}, "bob"
    )
    assert foreign.status_code == 404  # not bob's investigation
    bobs = req(client, "POST", "/investigations", {"title": "Bob's board"}, "bob").json()[
        "investigation_id"
    ]
    stolen = req(
        client, "POST", f"/investigations/{bobs}/items", {"kind": "widget", "spec": spec}, "bob"
    )
    assert stolen.status_code == 422  # the handles belong to ann
    inline = json.loads(json.dumps(spec))
    inline["data"] = {"handle": "h_notahandle1"}
    assert (
        req(
            client, "POST", f"/investigations/{iid}/items", {"kind": "widget", "spec": inline}
        ).status_code
        == 422
    )


def test_export_is_a_draft_with_citations_a_hash_and_an_audit_record(
    client: TestClient, promoted: dict[str, Any], world_dir: Path
) -> None:
    iid = promoted["investigation_id"]
    req(
        client,
        "POST",
        f"/investigations/{iid}/annotations",
        {"text": "Counterparty CP-0045 looks routine. A suspicious activity report is not needed."},
    )
    out = req(client, "POST", f"/investigations/{iid}/export").json()
    text = out["text"]
    assert text.startswith("DRAFT, ADVISORY. Generated with AI assistance. Not filed.")
    assert "Nothing here has been sent to any system" in text
    assert "[EV-" in text and "get_customer" in text and "(AN, " in text
    assert "CP-0045" not in text and "Summit Packaging" not in text  # masked
    assert out["filename"].endswith("-draft-advisory.txt") and out["linter_is_stub"] is True
    by_id = {c["id"]: c for c in out["checks"]}
    assert by_id["tipping-off-phrases"]["status"] == "warn"
    assert "suspicious activity report" in by_id["tipping-off-phrases"]["text"]
    assert by_id["citations"]["status"] == "ok"
    ev = audit(world_dir, "investigation.exported")
    assert ev[-1]["payload"]["sha256"] == out["sha256"] and "text" not in ev[-1]["payload"]
    assert ev[-1]["payload"]["warnings"] == 1
    # the stored board is unchanged by exporting
    again = req(client, "GET", f"/investigations/{iid}").json()
    assert again["items"] == promoted["items"]
