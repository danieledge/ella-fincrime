"""What the write-access acknowledgement screens rely on: masked grants, revocation, who am I."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ella_api.grants import mask_object, masked_grants, split_grant
from ella_audit import AuditLog
from ella_synth import generate

from conftest import hdr, make_client

URL = "/connectors/file-drop/privilege-acknowledgement"
FINDING = ["write permission bits set on tm_alerts.json"]


def writable(tmp: Path) -> None:
    world = generate(tmp / "synth", 7)
    (world.feed_dir / "tm_alerts.json").chmod(0o666)


def row(app: Any, who: str) -> dict[str, Any]:
    rows = app.get("/connectors", headers=hdr(who)).json()
    return next(c for c in rows if c["id"] == "file-drop")


def test_grants_are_masked_and_only_administrators_get_them(tmp_path: Path) -> None:
    writable(tmp_path)
    app = make_client(tmp_path, "root")
    admin, viewer = row(app, "root"), row(app, "viewer")
    assert admin["privileges"] == FINDING
    assert admin["grants"] and "customers" not in str(admin["grants"])
    assert admin["fingerprint"] and admin["grant_count"] == 1
    assert viewer["grant_count"] == 1 and viewer["fingerprint"] == admin["fingerprint"]
    assert "grants" not in viewer and "privileges" not in viewer


def test_mask_helpers_keep_the_verb_and_hide_most_of_the_name() -> None:
    assert split_grant("INSERT on dbo.customers") == ("INSERT", "dbo.customers")
    assert split_grant("db_owner role") == ("db_owner role", "")
    assert mask_object("dbo.customers") == "d**.cu*******"
    assert masked_grants(["UPDATE on sales.orders", "EXECUTE"]) == [
        {"privilege": "UPDATE", "object": "s****.or****"},
        {"privilege": "EXECUTE", "object": ""},
    ]


def test_revoke_blocks_the_connector_again_and_is_audited(tmp_path: Path) -> None:
    writable(tmp_path)
    app = make_client(tmp_path, "root")
    body = {"reason": "the share is fixed, drop the exception", "privileges": FINDING}
    assert app.post(URL, json=body, headers=hdr("root")).status_code == 200
    assert app.post("/triage/ALT-0001", headers=hdr("ann")).status_code == 200

    revoke = URL + "/revoke"
    assert (
        app.post(revoke, json={"reason": "no longer needed"}, headers=hdr("ann")).status_code == 403
    )
    assert (
        app.post(revoke, json={"reason": "no longer needed"}, headers=hdr("viewer")).status_code
        == 403
    )
    assert app.post(revoke, json={"reason": "x"}, headers=hdr("root")).status_code == 422
    assert app.post(revoke, json={}, headers=hdr("root")).status_code == 422
    assert app.post("/connectors/nope/privilege-acknowledgement/revoke",
                    json={"reason": "no longer needed"}, headers=hdr("root")).status_code == 404  # fmt: skip
    r = app.post(revoke, json={"reason": "no longer needed"}, headers=hdr("root"))
    assert r.status_code == 200 and r.json()["state"] == "blocked"
    assert row(app, "viewer")["state"] == "blocked"
    assert app.post("/triage/ALT-0001", headers=hdr("ann")).status_code == 503  # fails closed
    assert app.post(revoke, json={"reason": "again"}, headers=hdr("root")).status_code == 409

    events = AuditLog(tmp_path / "store" / "audit.sqlite").events("connector.privilege_ack_revoked")
    assert len(events) == 1
    p = events[0]["payload"]
    assert p["by"] == "root" and p["reason"] == "no longer needed"
    assert p["was_acknowledged_by"] == "root" and p["privileges"] == FINDING
    denied = AuditLog(tmp_path / "store" / "audit.sqlite").events(
        "connector.privilege_revoke_denied"
    )
    assert denied == []  # the role check is in the route, before the gate sees the call

    assert app.post(URL, json=body, headers=hdr("root")).status_code == 200  # can be granted again
    assert row(app, "ann")["state"] == "acknowledged"


def test_whoami_reports_the_callers_role(tmp_path: Path) -> None:
    app = make_client(tmp_path, "root")
    assert app.get("/whoami").status_code == 200
    assert app.get("/whoami", headers={"Authorization": "Bearer nope"}).status_code == 401
    me = app.get("/whoami", headers=hdr("root")).json()
    assert me["is_admin"] and not me["is_approver"] and me["ack_default_days"] == 90
    viewer = app.get("/whoami", headers=hdr("viewer")).json()
    assert viewer["roles"] == ["viewer"] and not viewer["is_admin"]
    carol = app.get("/whoami", headers=hdr("carol")).json()
    assert carol["is_approver"] and not carol["is_admin"]
