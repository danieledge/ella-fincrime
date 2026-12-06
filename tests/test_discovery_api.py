"""The review API: who may do what, waiting runs, downloads, and the audit trail."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any

import pytest
from ella_api import Settings, create_app
from ella_audit import AuditLog
from ella_discovery.testing import make_variant, read_world, sql_connector, write_tables
from ella_synth import World
from fastapi.testclient import TestClient

from conftest import SPEC, hdr

AS_OF = "2026-06-30"
HOSTILE = "=HYPERLINK(x_example_go)"


@pytest.fixture()
def api(tmp_path: Path, world: World) -> tuple[TestClient, Any, Any]:
    c = TestClient(create_app(Settings(data_dir=tmp_path, auth_tokens=SPEC)))
    svc = c.app.state.services  # type: ignore[attr-defined]
    v = make_variant(read_world(world.warehouse), 3, "sql", "dev", "clean", explicit_minor=True)
    obj = next(o for o, e in v.entity_of.items() if e == "customers")
    for r in v.tables[obj]:  # a column whose name is a spreadsheet formula
        r[HOSTILE] = "x"
    write_tables(tmp_path / "r.sqlite", v.tables)
    svc.connectors["renamed"] = sql_connector(v, svc.audit, tmp_path / "r.sqlite")
    return c, v, tmp_path


def start(c: TestClient, v: Any, who: str = "root") -> Any:
    return c.post(
        "/discovery/runs",
        json={"connector_id": "renamed", "datasets": v.scope, "as_of": AS_OF, "wait": True},
        headers=hdr(who),
    )


def test_roles_gate_every_route(api: tuple[TestClient, Any, Path]) -> None:
    c, v, _ = api
    assert c.get("/discovery/runs").status_code in {401, 403}
    assert c.get("/discovery/runs", headers=hdr("viewer")).status_code == 403
    assert start(c, v, "ann").status_code == 403  # an investigator cannot start a run
    assert start(c, v, "viewer").status_code == 403
    run = start(c, v).json()
    rid = run["run_id"]
    for path in ("overview", "proposals", "draft", "coverage", "dictionary", "dq", "diff"):
        assert c.get(f"/discovery/runs/{rid}/{path}", headers=hdr("viewer")).status_code == 403, (
            path
        )
        assert c.get(f"/discovery/runs/{rid}/{path}", headers=hdr("ann")).status_code == 200, path
    assert (
        c.post(f"/discovery/runs/{rid}/bulk-accept", json={}, headers=hdr("viewer")).status_code
        == 403
    )
    assert (
        c.post(f"/discovery/runs/{rid}/approve", json={}, headers=hdr("bob")).status_code == 403
    )  # not an approver
    for path in ("versions/1.0.0/activate", "deactivate", "drift"):
        assert (
            c.post(f"/discovery/connectors/renamed/{path}", headers=hdr("carol")).status_code == 403
        ), path
    assert c.get(f"/discovery/runs/{rid}", headers=hdr("ann")).json()["status"] == "done"


def test_unknown_things_are_404_not_500(api: tuple[TestClient, Any, Path]) -> None:
    c, v, _ = api
    assert (
        c.post(
            "/discovery/runs",
            json={"connector_id": "ghost", "datasets": ["a"], "wait": True},
            headers=hdr("root"),
        ).status_code
        == 404
    )
    assert c.get("/discovery/runs/DR-nope", headers=hdr("ann")).status_code == 404
    rid = start(c, v).json()["run_id"]
    assert (
        c.post(
            f"/discovery/runs/{rid}/decisions",
            json={"key": "x::y", "action": "accept"},
            headers=hdr("ann"),
        ).status_code
        == 404
    )
    assert (
        c.post(
            f"/discovery/runs/{rid}/decisions",
            json={"key": "x::y", "action": "delete"},
            headers=hdr("ann"),
        ).status_code
        == 422
    )
    assert (
        c.post(
            "/discovery/connectors/renamed/versions/9.9.9/activate", headers=hdr("root")
        ).status_code
        == 404
    )
    assert (
        c.post("/discovery/connectors/renamed/deactivate", headers=hdr("root")).status_code == 404
    )


def test_downloads_neutralise_formulas_and_carry_no_values(
    api: tuple[TestClient, Any, Path],
) -> None:
    c, v, _ = api
    rid = start(c, v).json()["run_id"]
    r = c.get(f"/discovery/runs/{rid}/dictionary?format=csv", headers=hdr("ann"))
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(r.text)))
    cell = next(x["source_field"] for x in rows if "HYPERLINK" in x["source_field"])
    assert cell.startswith("'=")  # a quote in front, so a spreadsheet shows text
    assert all(not x["source_field"].startswith("=") for x in rows)
    assert "CUST-0001" not in r.text and "Juniper" not in r.text
    j = c.get(f"/discovery/runs/{rid}/dictionary", headers=hdr("ann")).json()
    assert {"object", "source_field", "canonical_target", "personal_data_class"} <= set(
        j["rows"][0]
    )
    d = c.get(f"/discovery/runs/{rid}/dq?format=csv", headers=hdr("ann"))
    assert d.status_code == 200 and "dimension" in d.text.splitlines()[0]
    cov = c.get(f"/discovery/runs/{rid}/coverage", headers=hdr("ann")).json()
    assert cov["items"] and {i["status"] for i in cov["items"]} <= {
        "supported",
        "degraded",
        "not_supported",
    }


def test_overview_states_what_was_read_and_what_was_not(api: tuple[TestClient, Any, Path]) -> None:
    c, v, _ = api
    rid = start(c, v).json()["run_id"]
    o = c.get(f"/discovery/runs/{rid}/overview", headers=hdr("ann")).json()
    assert (
        o["entities"]
        and o["volume"]["queries_planned"] > 0
        and "assumptions" in o
        and "open_items" in o
    )


def test_full_review_flow_and_audit_trail(api: tuple[TestClient, Any, Path]) -> None:
    c, v, tmp = api
    rid = start(c, v).json()["run_id"]
    assert (
        c.post(
            f"/discovery/runs/{rid}/bulk-accept", json={"min_confidence": 0.85}, headers=hdr("ann")
        ).json()["accepted"]
        > 0
    )
    c.post(f"/discovery/runs/{rid}/qa/confirm", headers=hdr("ann"))
    for p in c.get(f"/discovery/runs/{rid}/proposals", headers=hdr("ann")).json():
        if p["status"] == "pending" and p["target"] and p["entity"]:
            body: dict[str, Any] = {"key": p["key"], "action": "accept"}
            if p["validation"] and not p["validation"]["ok"]:
                body = {
                    "key": p["key"],
                    "action": "edit",
                    "target": p["target"],
                    "transform": {"kind": "code_map", "mapping": v.code_maps[p["target"]]},
                }
            assert (
                c.post(
                    f"/discovery/runs/{rid}/decisions", json=body, headers=hdr("ann")
                ).status_code
                == 200
            )
    assert c.post(f"/discovery/runs/{rid}/approve", json={}, headers=hdr("ann")).status_code == 403
    assert (
        c.post(f"/discovery/runs/{rid}/approve", json={}, headers=hdr("carol")).status_code == 200
    )
    ver = c.get("/discovery/connectors/renamed/versions", headers=hdr("ann")).json()
    assert [x["version"] for x in ver] == ["1.0.0"] and ver[0]["state"] == "approved"
    assert (
        "apiVersion: ella/v1"
        in c.get("/discovery/connectors/renamed/versions/1.0.0", headers=hdr("ann")).text
    )
    assert (
        c.post(
            "/discovery/connectors/renamed/versions/1.0.0/activate", headers=hdr("root")
        ).status_code
        == 200
    )
    drift = c.post("/discovery/connectors/renamed/drift", headers=hdr("root"))
    assert drift.status_code == 200 and "not changed" in drift.json()["note"]
    assert c.get("/discovery/connectors/renamed/drift", headers=hdr("ann")).json()
    assert (
        c.post("/discovery/connectors/renamed/deactivate", headers=hdr("root")).status_code == 200
    )
    kinds = [e["kind"] for e in AuditLog(tmp / "store" / "audit.sqlite").events()]
    for k in (
        "discovery.run_created",
        "discovery.run_done",
        "discovery.decision",
        "discovery.bulk_accept",
        "discovery.qa_confirmed",
        "discovery.approved",
        "discovery.activated",
        "discovery.drift_checked",
        "discovery.deactivated",
    ):
        assert k in kinds, k
    # no sampled value reached the audit log
    blob = str([e for e in AuditLog(tmp / "store" / "audit.sqlite").events()])
    assert "CUST-0001" not in blob and "Juniper" not in blob
