"""Discover a renamed source, approve its mapping, then ask a question through the ask graph.

The source is the synthetic world under other table and field names, other code spellings,
epoch-or-text dates and amounts in minor units. The oracle is computed on the canonical
warehouse, so a pass means the mapping and the translation layer return the same customers.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest
from ella_api import Settings, create_app
from ella_audit import AuditLog
from ella_discovery.testing import make_variant, read_world, sql_connector, write_sqlite
from ella_synth import World
from fastapi.testclient import TestClient

from conftest import SPEC, hdr

AS_OF = "2026-06-30"


def make_client(tmp: Path) -> TestClient:
    return TestClient(create_app(Settings(data_dir=tmp, auth_tokens=SPEC)))


def oracle(tmp: Path, sql: str, *params: Any) -> list[tuple[Any, ...]]:
    db = sqlite3.connect(f"file:{tmp / 'synth' / 'warehouse.sqlite'}?mode=ro", uri=True)
    try:
        return db.execute(sql, params).fetchall()
    finally:
        db.close()


def review_everything(c: TestClient, run_id: str, v: Any = None) -> dict[str, Any]:
    """What a reviewer does: bulk accept the easy ones, decide the critical ones one by one."""
    b = c.post(
        f"/discovery/runs/{run_id}/bulk-accept", json={"min_confidence": 0.85}, headers=hdr("ann")
    )
    assert b.status_code == 200, b.text
    assert c.post(f"/discovery/runs/{run_id}/qa/confirm", headers=hdr("ann")).status_code == 200
    props = c.get(f"/discovery/runs/{run_id}/proposals", headers=hdr("ann")).json()
    for p in props:
        if p["status"] == "pending" and p["target"] and p["entity"]:
            body: dict[str, Any] = {"key": p["key"], "action": "accept"}
            if p["validation"] and not p["validation"]["ok"] and v is not None:
                # the reviewer supplies the code meanings that discovery could not guess
                body = {
                    "key": p["key"],
                    "action": "edit",
                    "target": p["target"],
                    "transform": {"kind": "code_map", "mapping": v.code_maps[p["target"]]},
                }
            r = c.post(f"/discovery/runs/{run_id}/decisions", json=body, headers=hdr("ann"))
            assert r.status_code == 200, (p["key"], r.text)
    return b.json()


@pytest.mark.parametrize("seed", [3, 5])
def test_discover_approve_activate_and_ask(tmp_path: Path, world: World, seed: int) -> None:
    c = make_client(tmp_path)
    svc = c.app.state.services  # type: ignore[attr-defined]
    v = make_variant(read_world(world.warehouse), seed, "sql", "dev", "clean", explicit_minor=True)
    db = tmp_path / "renamed.sqlite"
    write_sqlite(v, db)
    svc.connectors["renamed"] = sql_connector(v, svc.audit)

    # nothing is bound before approval
    before = svc.sql
    r = c.post(
        "/discovery/runs",
        json={"connector_id": "renamed", "datasets": v.scope, "as_of": AS_OF, "wait": True},
        headers=hdr("root"),
    )
    assert r.status_code == 202, r.text
    run = r.json()
    assert run["status"] == "done", run
    run_id = run["run_id"]
    assert svc.sql is before

    bulk = review_everything(c, run_id, v)
    assert bulk["accepted"] > 0 and bulk["qa_sample"]
    assert c.get(f"/discovery/runs/{run_id}/proposals", headers=hdr("ann")).status_code == 200

    # the creator and the reviewer cannot approve; an approver who did neither can
    assert (
        c.post(f"/discovery/runs/{run_id}/approve", json={}, headers=hdr("ann")).status_code == 403
    )
    ok = c.post(
        f"/discovery/runs/{run_id}/approve",
        json={"note": "checked against the data owner's list"},
        headers=hdr("carol"),
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["version"] == "1.0.0"
    assert svc.sql is before  # approved is not active

    act = c.post("/discovery/connectors/renamed/versions/1.0.0/activate", headers=hdr("root"))
    assert act.status_code == 200, act.text
    assert act.json()["ask_bound"] is True, act.json()

    best = oracle(
        tmp_path,
        "SELECT t.counterparty_id, COUNT(DISTINCT a.customer_id) n FROM transactions t JOIN accounts a "
        "ON a.account_id=t.account_id WHERE t.ts BETWEEN '2026-05-31' AND '2026-06-30' "
        "GROUP BY 1 ORDER BY n DESC, 1 LIMIT 1",
    )[0]
    token = svc.vault.token("MERCHANT", best[0])
    a = c.post(
        "/ask",
        json={"question": f"show me 5 customers with recent transactions to {token}"},
        headers=hdr("ann"),
    )
    assert a.status_code == 200, a.text
    out = a.json()
    assert out["status"] == "done" and not out["assumption"], out
    expect = oracle(
        tmp_path,
        "SELECT DISTINCT a.customer_id FROM transactions t JOIN accounts a ON a.account_id=t.account_id "
        "WHERE t.counterparty_id=? AND t.ts BETWEEN '2026-05-31' AND '2026-06-30' ORDER BY a.customer_id LIMIT 5",
        best[0],
    )
    rows = c.get(
        f"/handles/{out['handles'][0]['handle']}/rows?view=raw&limit=200", headers=hdr("ann")
    ).json()["rows"]
    assert [r["customer_id"] for r in rows] == [e[0] for e in expect] and len(rows) >= 2
    sql = out["queries"][0]["sql"]
    assert best[0] not in sql and token in sql

    # the audit trail names who did what
    kinds = [e["kind"] for e in AuditLog(tmp_path / "store" / "audit.sqlite").events()]
    for k in (
        "discovery.run_created",
        "discovery.run_done",
        "discovery.bulk_accept",
        "discovery.approved",
        "discovery.activated",
    ):
        assert k in kinds, k
