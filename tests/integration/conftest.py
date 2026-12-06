"""Shared set-up for the integration tests that run self-discovery against real servers.

Run with `pytest -m integration tests/integration`. They need docker and the two images named in
`ella_discovery.realsources`. Servers start once per test module and are removed afterwards.
Set ELLA_IT_REUSE=1 to attach to containers that are already running (named ella-it-os and
ella-it-mssql) instead of starting and removing them; the test data in them is wiped and
reloaded either way. Passwords are made up per run and never printed.
"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from ella_discovery.realsources import (
    MS_IMAGE,
    OS_IMAGE,
    MssqlServer,
    OpenSearchServer,
    docker_available,
    image_present,
)
from ella_discovery.realworld import DB as MS_DB
from ella_discovery.testing import Tables, read_world
from ella_synth import World

from conftest import SPEC, hdr

REUSE = os.environ.get("ELLA_IT_REUSE") == "1"
AS_OF = "2026-06-30"


@pytest.fixture(scope="session")
def docker_ok() -> None:
    if not docker_available():
        pytest.skip("docker is not available")


@pytest.fixture(scope="module")
def os_server(docker_ok: None) -> Iterator[OpenSearchServer]:
    if not image_present(OS_IMAGE):
        pytest.skip(f"image {OS_IMAGE} is not present")
    srv = OpenSearchServer()
    if not (REUSE and srv.attach()):
        srv.start()
    try:
        yield srv
    finally:
        if not REUSE:
            srv.stop()


@pytest.fixture(scope="module")
def mssql_server(docker_ok: None) -> Iterator[MssqlServer]:
    if not image_present(MS_IMAGE):
        pytest.skip(f"image {MS_IMAGE} is not present")
    srv = MssqlServer()
    logins = ("ella_ro", "ella_rw", "ella_cols", "ella_blind", "ella_base_writer")
    if not (REUSE and srv.attach(MS_DB, logins)):
        srv.start()
    try:
        yield srv
    finally:
        if not REUSE:
            srv.stop()


@pytest.fixture(scope="session")
def world_tables(world: World) -> Tables:
    return read_world(world.warehouse)


def review_everything(c: Any, run_id: str, code_maps: dict[str, dict[str, str]]) -> dict[str, Any]:
    """What a reviewer does: bulk accept the easy ones, decide the rest one by one. A code list
    discovery could not read the meaning of is filled in by the reviewer from the data owner."""
    b = c.post(
        f"/discovery/runs/{run_id}/bulk-accept", json={"min_confidence": 0.85}, headers=hdr("ann")
    )
    assert b.status_code == 200, b.text
    assert c.post(f"/discovery/runs/{run_id}/qa/confirm", headers=hdr("ann")).status_code == 200
    props = c.get(f"/discovery/runs/{run_id}/proposals", headers=hdr("ann")).json()
    for p in props:
        if p["status"] == "pending" and p["target"] and p["entity"]:
            body: dict[str, Any] = {"key": p["key"], "action": "accept"}
            if p["validation"] and not p["validation"]["ok"]:
                body = {
                    "key": p["key"],
                    "action": "edit",
                    "target": p["target"],
                    "transform": {"kind": "code_map", "mapping": code_maps[p["target"]]},
                }
            r = c.post(f"/discovery/runs/{run_id}/decisions", json=body, headers=hdr("ann"))
            assert r.status_code == 200, (p["key"], r.text)
    return dict(b.json())


def _oracle(db: Path, sql: str, *params: Any) -> list[tuple[Any, ...]]:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return con.execute(sql, params).fetchall()
    finally:
        con.close()


EndToEnd = Callable[..., dict[str, Any]]


@pytest.fixture
def end_to_end(tmp_path: Path) -> EndToEnd:
    """Discover, review, approve, activate and ask, over a connector the test built.

    Returns what the test needs to assert on. The oracle is the canonical warehouse the API
    generated for itself, queried directly, so a pass means the real backend and the mapping
    return the same customers.
    """

    def run(
        connector: Any,
        scope: list[str],
        kinds: dict[str, str],
        code_maps: dict[str, dict[str, str]],
    ) -> dict[str, Any]:
        from ella_api import Settings, create_app
        from fastapi.testclient import TestClient

        c = TestClient(create_app(Settings(data_dir=tmp_path, auth_tokens=SPEC)))
        svc = c.app.state.services  # type: ignore[attr-defined]
        svc.connectors["real"] = connector
        before = svc.sql
        r = c.post(
            "/discovery/runs",
            json={
                "connector_id": "real", "datasets": scope, "kinds": kinds, "as_of": AS_OF,
                "wait": True,
            },
            headers=hdr("root"),
        )  # fmt: skip
        assert r.status_code == 202, r.text
        run_doc = r.json()
        assert run_doc["status"] == "done", run_doc
        run_id = run_doc["run_id"]
        assert svc.sql is before  # nothing is bound before approval
        review_everything(c, run_id, code_maps)
        ok = c.post(
            f"/discovery/runs/{run_id}/approve", json={"note": "integration test"},
            headers=hdr("carol"),
        )  # fmt: skip
        assert ok.status_code == 200, ok.text
        act = c.post("/discovery/connectors/real/versions/1.0.0/activate", headers=hdr("root"))
        assert act.status_code == 200, act.text
        out: dict[str, Any] = {"client": c, "svc": svc, "run_id": run_id, "activation": act.json()}
        if not act.json().get("ask_bound"):
            return out
        wh = tmp_path / "synth" / "warehouse.sqlite"
        win = "t.ts BETWEEN '2026-05-31' AND '2026-06-30'"
        best = _oracle(
            wh,
            "SELECT t.counterparty_id, COUNT(DISTINCT a.customer_id) n FROM transactions t "
            "JOIN accounts a ON a.account_id=t.account_id "
            f"WHERE {win} GROUP BY 1 ORDER BY n DESC, 1 LIMIT 1",
        )[0]
        token = svc.vault.token("MERCHANT", best[0])
        a = c.post(
            "/ask",
            json={"question": f"show me 5 customers with recent transactions to {token}"},
            headers=hdr("ann"),
        )
        out["ask"] = a
        out["token"] = token
        out["expected"] = [
            r[0]
            for r in _oracle(
                wh,
                "SELECT DISTINCT a.customer_id FROM transactions t JOIN accounts a "
                f"ON a.account_id=t.account_id WHERE t.counterparty_id=? AND {win} "
                "ORDER BY a.customer_id LIMIT 5",
                best[0],
            )
        ]
        if a.status_code == 200 and a.json().get("handles"):
            body = a.json()
            out["rows"] = c.get(
                f"/handles/{body['handles'][0]['handle']}/rows?view=raw&limit=200",
                headers=hdr("ann"),
            ).json()["rows"]
            out["sql"] = body["queries"][0]["sql"]
            out["merchant"] = best[0]
        return out

    return run
