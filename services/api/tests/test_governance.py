"""The governance summary: real counts where the stores have them, and a list of what is not measured."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from ella_api import Settings, create_app
from ella_audit import AuditLog
from ella_orchestration.viewspec import schema_errors
from fastapi.testclient import TestClient

from conftest import SPEC, hdr


@pytest.fixture(scope="module")
def world_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("gov")


@pytest.fixture(scope="module")
def client(world_dir: Path) -> TestClient:
    return TestClient(create_app(Settings(data_dir=world_dir, auth_tokens=SPEC)))


def gov(c: TestClient, who: str = "ann") -> Any:
    return c.get("/governance", headers=hdr(who))


def test_needs_a_role_and_starts_with_honest_zeroes(client: TestClient) -> None:
    assert client.get("/governance").status_code == 401
    assert gov(client, "viewer").status_code == 403
    g = gov(client).json()
    assert g["triage_runs"] == 0 and g["override_rate"] is None and g["abstention_rate"] is None
    assert g["assessed"] == 0 and g["leak_blocks"] == 0
    assert {m["role"] for m in g["models"]} == {"Triage recommendations", "Ask and explore"}
    assert all(m["tier"] == "scripted" and m["admission"] == "not_required" for m in g["models"])
    assert g["not_measured"] and any("admission" in n["measure"].lower() for n in g["not_measured"])


def test_counts_follow_what_analysts_do(client: TestClient, world_dir: Path) -> None:
    for alert, view in (("ALT-0002", "ESCALATE"), ("ALT-0003", "NOT_SURE")):
        ws = client.post(f"/triage/{alert}/run", headers=hdr("ann")).json()
        client.post(f"/triage/{alert}/assessment", headers=hdr("ann"),
                    json={"run_id": ws["run"]["run_id"], "view": view, "reason": "because"})  # fmt: skip
    ws = client.post("/triage/ALT-0004/run", headers=hdr("bob")).json()
    assert ws["run"]
    client.app.state.services.audit.record("leak.blocked", {"run_id": "r1"})  # type: ignore[attr-defined]
    g = gov(client).json()
    assert g["triage_runs"] == 3 and g["assessed"] == 2 and g["leak_blocks"] == 1
    assert g["overrides"] >= 1  # NOT_SURE never matches the suggestion
    assert g["override_rate"] == pytest.approx(g["overrides"] / 2)
    assert 0 <= g["abstention_rate"] <= 1
    conns = {c["id"]: c for c in g["connectors"]}
    assert set(conns) == {"file-drop", "sql-warehouse"} and conns["file-drop"]["state"] == "ok"
    assert "governance.viewed" in [
        e["kind"] for e in AuditLog(world_dir / "store" / "audit.sqlite").events()
    ]


def test_charts_are_valid_view_specs_with_their_rows_beside_them(client: TestClient) -> None:
    g = gov(client).json()
    kinds = [c["spec"]["kind"] for c in g["charts"]]
    assert kinds == ["stat-tiles", "timeseries", "table", "table"]
    for c in g["charts"]:
        assert schema_errors(c["spec"]) == []
        assert c["datasets"] and c["datasets"][0]["columns"]
    # no analyst has given a reason yet, so that table is empty, and says so by being empty
    assert all(d["rows"] for c in g["charts"][:3] for d in c["datasets"])
    assert g["charts"][3]["datasets"][0]["rows"] == []
    text = str(g)
    for raw in ("ACC-0002", "CUST-0002", "Cleo Orsini"):
        assert raw not in text
