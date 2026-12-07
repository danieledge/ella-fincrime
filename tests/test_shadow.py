"""Shadow mode: releases, the sampled comparison, the report, and who may promote.

The source is the synthetic world under other names, as in test_discovery_e2e. The oracle is the
canonical warehouse the ask path already reads, so a shadow report compares the mapped source
with it. One mapping is correct; another is deliberately wrong (amounts read with the wrong
divisor), which is what a shadow period exists to catch.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from ella_api import Settings, create_app
from ella_api.auth import hash_token
from ella_audit import AuditLog
from ella_discovery import MappedConnector, ShadowStore, from_yaml, sampled
from ella_discovery.shadow_compare import PathRun, compare
from ella_discovery.testing import make_variant, read_world, sql_connector, write_sqlite
from ella_synth import World
from ella_tools.query import QueryIR
from fastapi.testclient import TestClient

from conftest import SPEC, TOKENS, hdr

AS_OF = "2026-06-30"
DANA = "tok-dana"  # an administrator and approver who starts the discovery run: the author
SPEC2 = f"{SPEC},dana:admin+approver:{hash_token(DANA)}"


def h(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {DANA}"} if who == "dana" else hdr(who)


class Rig:
    def __init__(self, c: TestClient, v: Any, tmp: Path) -> None:
        self.c, self.v, self.tmp = c, v, tmp
        self.svc = c.app.state.services  # type: ignore[attr-defined]

    @property
    def shadow(self) -> Any:
        return self.svc.shadow

    def oracle(self, sql: str, *params: Any) -> list[tuple[Any, ...]]:
        db = sqlite3.connect(f"file:{self.tmp / 'synth' / 'warehouse.sqlite'}?mode=ro", uri=True)
        try:
            return db.execute(sql, params).fetchall()
        finally:
            db.close()

    def approved(self, *, wrong_amounts: bool = False, author: str = "root") -> str:
        """Discover, review and approve a mapping. Returns the version."""
        c, v = self.c, self.v
        run = c.post(
            "/discovery/runs",
            json={"connector_id": "renamed", "datasets": v.scope, "as_of": AS_OF, "wait": True},
            headers=h(author),
        ).json()
        rid = run["run_id"]
        c.post(
            f"/discovery/runs/{rid}/bulk-accept", json={"min_confidence": 0.85}, headers=hdr("ann")
        )
        c.post(f"/discovery/runs/{rid}/qa/confirm", headers=hdr("ann"))
        for p in c.get(f"/discovery/runs/{rid}/proposals", headers=hdr("ann")).json():
            if p["status"] != "pending" or not p["target"] or not p["entity"]:
                continue
            body: dict[str, Any] = {"key": p["key"], "action": "accept"}
            if wrong_amounts and p["target"] == "transactions.amount":
                body = {"key": p["key"], "action": "edit", "target": p["target"],
                        "transform": {"kind": "scale", "divisor": 10}}  # fmt: skip
            elif p["validation"] and not p["validation"]["ok"]:
                body = {"key": p["key"], "action": "edit", "target": p["target"],
                        "transform": {"kind": "code_map", "mapping": v.code_maps[p["target"]]}}  # fmt: skip
            r = c.post(f"/discovery/runs/{rid}/decisions", json=body, headers=hdr("ann"))
            assert r.status_code == 200, (p["key"], r.text)
        ok = c.post(
            f"/discovery/runs/{rid}/approve", json={"note": "checked"}, headers=hdr("carol")
        )
        assert ok.status_code == 200, ok.text
        return str(ok.json()["version"])

    def release(self, version: str = "1.0.0", rate: float | None = 1.0, **start: Any) -> str:
        r = self.c.post("/shadow/releases", json={"connector_id": "renamed", "version": version},
                        headers=hdr("root"))  # fmt: skip
        assert r.status_code == 201, r.text
        rid = str(r.json()["release_id"])
        if rate is not None:
            s = self.c.post(f"/shadow/releases/{rid}/start", json={"sample_rate": rate, **start},
                            headers=hdr("root"))  # fmt: skip
            assert s.status_code == 200, s.text
        return rid

    def questions(self) -> list[str]:
        best = self.oracle(
            "SELECT t.counterparty_id, COUNT(DISTINCT a.customer_id) n FROM transactions t JOIN accounts a "
            "ON a.account_id=t.account_id WHERE t.ts BETWEEN '2026-05-31' AND '2026-06-30' "
            "GROUP BY 1 ORDER BY n DESC, 1 LIMIT 1"
        )[0]
        cust = self.oracle(
            "SELECT a.customer_id FROM transactions t JOIN accounts a ON a.account_id=t.account_id "
            "WHERE t.ts BETWEEN '2026-06-01' AND '2026-06-30' AND t.direction='debit' "
            "GROUP BY 1 ORDER BY COUNT(*) DESC, 1 LIMIT 1"
        )[0][0]
        v = self.svc.vault
        return [
            f"show me 5 customers with recent transactions to {v.token('MERCHANT', best[0])}",
            f"where did {v.token('PERSON', cust)} money go recently",
            "show me 5 wholesale customers",
        ]

    def ask(self, q: str, who: str = "ann") -> dict[str, Any]:
        r = self.c.post("/ask", json={"question": q}, headers=hdr(who))
        assert r.status_code == 200, r.text
        out: dict[str, Any] = r.json()
        assert out["status"] == "done", out
        return out

    def drive(self, rounds: int = 1) -> None:
        for _ in range(rounds):
            for q in self.questions():
                self.ask(q)
        assert self.shadow.wait_idle(30)

    def report(self, rid: str) -> dict[str, Any]:
        r = self.c.get(f"/shadow/releases/{rid}/report", headers=hdr("ann"))
        assert r.status_code == 200, r.text
        out: dict[str, Any] = r.json()
        return out


@pytest.fixture()
def rig(tmp_path: Path, world: World) -> Rig:
    return make_rig(tmp_path, world)


def make_rig(tmp_path: Path, world: World, **settings: Any) -> Rig:
    kw: dict[str, Any] = {"shadow_min_compared": 3, "shadow_min_agreement": 0.99, **settings}
    c = TestClient(create_app(Settings(data_dir=tmp_path, auth_tokens=SPEC2, **kw)))
    svc = c.app.state.services  # type: ignore[attr-defined]
    v = make_variant(read_world(world.warehouse), 3, "sql", "dev", "clean", explicit_minor=True)
    write_sqlite(v, tmp_path / "renamed.sqlite")
    svc.connectors["renamed"] = sql_connector(v, svc.audit)
    return Rig(c, v, tmp_path)


# ---- the lifecycle ----------------------------------------------------------------------------
def test_a_correct_mapping_passes_shadow_and_goes_live(rig: Rig) -> None:
    ver = rig.approved()
    rid = rig.release(ver)
    before = rig.svc.sql
    rig.drive(2)
    assert rig.svc.sql is before  # shadow binds nothing
    rep = rig.report(rid)
    assert rep["reference"] == "oracle" and rep["passing"], rep["checks"]
    assert rep["queries"]["compared"] >= 6 and rep["queries"]["disagreed"] == 0
    assert rep["agreement"]["rate"] == 1.0 and rep["agreement"]["wilson_low"] < 1.0
    assert rep["cost"]["queries_ratio"] is not None and rep["latency_ms"]["shadow"]["p95"] >= 0
    assert rep["asks"]["seen"] == rep["asks"]["sampled"] == 6
    assert "customers.occupation" in rep["fields_not_mapped"]  # a gap, listed and not a mismatch

    r = rig.c.post(
        f"/shadow/releases/{rid}/promote", json={"note": "report read"}, headers=hdr("carol")
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["state"] == "live" and out["ask_bound"] is True
    assert out["promoted_by"] == "carol" and out["approved_by"] == "carol"
    assert out["author"] == "root" and out["reviewers"] == ["ann"]
    assert out["activated_by"] == "root" and out["privilege_snapshot"]["state"] == "ok"
    assert out["privilege_at_promotion"]["fingerprint"] == out["privilege_snapshot"]["fingerprint"]
    assert [x["to_state"] for x in out["history"]] == ["draft", "shadow", "live"]
    assert out["history"][-1]["report_id"]
    assert isinstance(rig.svc.sql, MappedConnector)
    versions = rig.c.get("/discovery/connectors/renamed/versions", headers=hdr("ann")).json()
    assert versions[0]["state"] == "active"
    assert rig.c.get("/shadow/releases", headers=hdr("ann")).json()[0]["state"] == "live"

    kinds = [e["kind"] for e in AuditLog(rig.tmp / "store" / "audit.sqlite").events()]
    for k in ("shadow.release_created", "shadow.started", "shadow.report_stored", "shadow.promoted",
              "discovery.activated"):  # fmt: skip
        assert k in kinds, k
    stored = rig.c.get(f"/shadow/releases/{rid}/reports", headers=hdr("ann")).json()
    assert len(stored) == 1 and stored[0]["passing"] and len(stored[0]["sha256"]) == 64

    gone = rig.c.post(f"/shadow/releases/{rid}/retire", json={"reason": "moving to a newer mapping"},
                      headers=hdr("root"))  # fmt: skip
    assert gone.status_code == 200 and gone.json()["state"] == "retired"
    assert rig.svc.sql is before  # unbound again
    assert rig.c.post(f"/shadow/releases/{rid}/retire", json={"reason": "twice over"},
                      headers=hdr("root")).status_code == 409  # fmt: skip


def test_the_author_cannot_promote_even_with_every_other_role(rig: Rig) -> None:
    ver = rig.approved(author="dana")  # dana starts the run: administrator and approver
    rid = rig.release(ver)
    rig.drive(2)
    assert rig.report(rid)["passing"]
    r = rig.c.post(f"/shadow/releases/{rid}/promote", json={}, headers=h("dana"))
    assert r.status_code == 403 and "author" in r.json()["detail"], r.text
    assert rig.c.get(f"/shadow/releases/{rid}", headers=hdr("ann")).json()["state"] == "shadow"
    # a reviewer without the approver role is refused on the role, and the log says so
    assert (
        rig.c.post(f"/shadow/releases/{rid}/promote", json={}, headers=hdr("ann")).status_code
        == 403
    )
    assert (
        rig.c.post(f"/shadow/releases/{rid}/promote", json={}, headers=hdr("root")).status_code
        == 403
    )
    assert (
        rig.c.post(f"/shadow/releases/{rid}/promote", json={}, headers=hdr("viewer")).status_code
        == 403
    )
    refused = AuditLog(rig.tmp / "store" / "audit.sqlite").events("shadow.promotion_refused")
    assert {e["payload"]["by"] for e in refused} >= {"dana", "root"}
    # someone who neither wrote nor reviewed it can
    assert (
        rig.c.post(f"/shadow/releases/{rid}/promote", json={}, headers=hdr("carol")).status_code
        == 200
    )


def test_a_reviewer_with_the_approver_role_cannot_promote_either(
    tmp_path: Path, world: World
) -> None:
    spec = f"{SPEC2},erin:investigator+approver:{hash_token('tok-erin')}"
    c = TestClient(create_app(Settings(data_dir=tmp_path, auth_tokens=spec, shadow_min_compared=3)))
    svc = c.app.state.services  # type: ignore[attr-defined]
    v = make_variant(read_world(world.warehouse), 3, "sql", "dev", "clean", explicit_minor=True)
    write_sqlite(v, tmp_path / "renamed.sqlite")
    svc.connectors["renamed"] = sql_connector(v, svc.audit)
    rig = Rig(c, v, tmp_path)
    rid_run = c.post("/discovery/runs", json={"connector_id": "renamed", "datasets": v.scope,
                     "as_of": AS_OF, "wait": True}, headers=hdr("root")).json()["run_id"]  # fmt: skip
    c.post(
        f"/discovery/runs/{rid_run}/bulk-accept",
        json={"min_confidence": 0.85},
        headers={"Authorization": "Bearer tok-erin"},
    )
    c.post(f"/discovery/runs/{rid_run}/qa/confirm", headers={"Authorization": "Bearer tok-erin"})
    for p in c.get(f"/discovery/runs/{rid_run}/proposals", headers=hdr("ann")).json():
        if p["status"] == "pending" and p["target"] and p["entity"]:
            body: dict[str, Any] = {"key": p["key"], "action": "accept"}
            if p["validation"] and not p["validation"]["ok"]:
                body = {"key": p["key"], "action": "edit", "target": p["target"],
                        "transform": {"kind": "code_map", "mapping": v.code_maps[p["target"]]}}  # fmt: skip
            c.post(
                f"/discovery/runs/{rid_run}/decisions",
                json=body,
                headers={"Authorization": "Bearer tok-erin"},
            )
    assert (
        c.post(f"/discovery/runs/{rid_run}/approve", json={}, headers=hdr("carol")).status_code
        == 200
    )
    rid = rig.release()
    rig.drive(2)
    r = c.post(
        f"/shadow/releases/{rid}/promote", json={}, headers={"Authorization": "Bearer tok-erin"}
    )
    assert r.status_code == 403 and "reviewed" in r.json()["detail"]


def test_a_failing_report_blocks_promotion_and_is_kept(rig: Rig) -> None:
    ver = rig.approved()
    rid = rig.release(ver)
    rig.ask(rig.questions()[0])  # one comparison, three are needed
    assert rig.shadow.wait_idle(10)
    r = rig.c.post(f"/shadow/releases/{rid}/promote", json={}, headers=hdr("carol"))
    assert r.status_code == 409 and "1 queries compared" in r.json()["detail"], r.text
    assert rig.c.get(f"/shadow/releases/{rid}", headers=hdr("ann")).json()["state"] == "shadow"
    kept = rig.c.get(f"/shadow/releases/{rid}/reports", headers=hdr("ann")).json()
    assert len(kept) == 1 and kept[0]["passing"] is False  # the failed attempt is on record
    assert rig.svc.sql is rig.svc.sql and not isinstance(rig.svc.sql, MappedConnector)
    assert AuditLog(rig.tmp / "store" / "audit.sqlite").events("shadow.promotion_refused")


def test_a_wrong_mapping_is_caught_with_masked_examples(rig: Rig) -> None:
    ver = rig.approved(wrong_amounts=True)
    rid = rig.release(ver)
    rig.drive(2)
    rep = rig.report(rid)
    assert not rep["passing"]
    assert rep["agreement"]["rate"] < 0.99 and rep["queries"]["disagreed"] >= 2
    assert "values" in rep["disagreement_kinds"]
    ex = [e for e in rep["examples"] if e["kind"] == "value_differs"]
    assert ex and "times the reference" in ex[0]["note"] and "10" in ex[0]["note"]
    text = str(rep) + str(
        rig.c.get(f"/shadow/releases/{rid}/comparisons", headers=hdr("ann")).json()
    )
    assert "CUST-" not in text and "ACC-" not in text  # identifiers appear only as shapes
    cells = [
        cell for e in ex for side in ("reference", "shadow") for cell in (e[side] or {}).values()
    ]
    assert any("{" in c or "9" in c for c in cells)  # a shape such as AAA-9{4}
    r = rig.c.post(f"/shadow/releases/{rid}/promote", json={}, headers=hdr("carol"))
    assert r.status_code == 409 and "agreement" in r.json()["detail"]
    only = rig.c.get(
        f"/shadow/releases/{rid}/comparisons?outcome=disagree", headers=hdr("ann")
    ).json()
    assert only and all(x["outcome"] == "disagree" for x in only)


# ---- users never see shadow output ---------------------------------------------------------------
def test_shadow_output_never_reaches_a_user_or_the_evidence(rig: Rig) -> None:
    ver = rig.approved(wrong_amounts=True)
    rid = rig.release(ver)
    q = rig.questions()[1]  # money out by country: a sum of amounts
    out = rig.ask(q)
    assert rig.shadow.wait_idle(10)

    # What the wrong mapping would have returned, computed here for the check.
    rel = rig.shadow.get(rid)
    cand = MappedConnector(rig.svc.connectors["renamed"], from_yaml(rel["yaml"]))
    rec = rig.svc.ask_runs.latest(out["run_id"])
    ir = QueryIR.model_validate(rec["output"]["queries"][0]["ir"])
    from ella_tools.query.tools import build_query_tools

    spec = next(s for s in build_query_tools(cand) if s.name == "query_aggregate")
    wrong = [r["total"] for r in cand.aggregate(spec.build(ir)).rows]
    right = [r["total"] for r in rig.svc.sql.aggregate(spec.build(ir)).rows]
    assert wrong and wrong != right
    leaks = [f"{x:.2f}" for x in wrong if f"{x:.2f}" not in {f"{y:.2f}" for y in right}]
    assert leaks

    surfaces = [
        rig.c.post("/ask", json={"question": q}, headers=hdr("ann")).text,
        rig.c.get(f"/ask/{out['run_id']}?view=raw", headers=hdr("ann")).text,
        rig.c.get(f"/handles/{out['handles'][0]['handle']}/rows?view=raw", headers=hdr("ann")).text,
        str(rec),
    ]
    assert rig.shadow.wait_idle(10)
    for text in surfaces:
        for v in leaks:
            assert v not in text, "shadow-only amount reached a user-facing surface"
    # the streaming path too
    stream = rig.c.post("/ask", json={"question": q, "stream": True}, headers=hdr("ann")).text
    assert all(v not in stream for v in leaks)

    # It made no handle and no evidence of its own: every handle belongs to the person who asked,
    # and the ledger holds one item per query the user's own path ran.
    rig.drive(1)
    with sqlite3.connect(rig.tmp / "store" / "handles.sqlite") as db:
        owners = {r[0] for r in db.execute("SELECT DISTINCT owner FROM handles")}
    assert owners == {"ann"}, "a handle exists that no user asked for"
    with sqlite3.connect(rig.tmp / "store" / "evidence.sqlite") as db:
        evidence_runs = {r[0] for r in db.execute("SELECT DISTINCT run_id FROM evidence")}
    with sqlite3.connect(rig.tmp / "store" / "ask.sqlite") as db:
        ask_runs = {r[0] for r in db.execute("SELECT DISTINCT run_id FROM ask_segments")}
    assert evidence_runs and evidence_runs <= ask_runs, "evidence exists that no ask produced"
    raw = (rig.tmp / "store" / "shadow.sqlite").read_bytes()
    for v in [f"{x:.2f}".encode() for x in right + wrong] + [b"CUST-", b"ACC-"]:
        assert v not in raw


def test_a_failing_or_slow_shadow_does_not_touch_the_answer(rig: Rig) -> None:
    ver = rig.approved()
    rid = rig.release(ver)
    q = rig.questions()[2]
    gate = threading.Event()
    real = rig.shadow._run_job

    def slow(job: Any) -> None:
        gate.wait(10)
        real(job)

    rig.shadow._run_job = slow  # the comparison is stuck while the user's answer must arrive
    t0 = time.monotonic()
    out = rig.ask(q)
    assert time.monotonic() - t0 < 5 and out["status"] == "done"
    assert rig.shadow._q.unfinished_tasks >= 1  # still waiting, and the user already has an answer
    gate.set()
    assert rig.shadow.wait_idle(10)

    def boom(job: Any) -> None:
        raise RuntimeError("the comparison fell over")

    rig.shadow._run_job = boom
    assert rig.ask(q)["status"] == "done"
    assert rig.shadow.wait_idle(10)
    assert rig.shadow.store.counters(rid).get("worker_errors", 0) == 1

    rig.shadow._run_job = real
    rig.shadow.observe = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("never seen"))  # type: ignore[method-assign]
    assert rig.ask(q)["status"] == "done"  # even a broken hook is only logged


def test_sampling_is_deterministic_and_follows_the_rate(rig: Rig) -> None:
    ids = [f"ask_{i:05d}" for i in range(4000)]
    a = [sampled("MR-x", i, 0.25) for i in ids]
    assert a == [sampled("MR-x", i, 0.25) for i in ids]
    assert 0.21 < sum(a) / len(ids) < 0.29
    assert not any(sampled("MR-x", i, 0) for i in ids) and all(sampled("MR-x", i, 1) for i in ids)
    assert a != [sampled("MR-y", i, 0.25) for i in ids]  # another release samples other asks

    ver = rig.approved()
    rid = rig.release(ver, rate=0.5)
    for _ in range(3):
        for q in rig.questions():
            rig.ask(q)
    assert rig.shadow.wait_idle(20)
    asks = rig.report(rid)["asks"]
    assert asks["seen"] == 9 and 0 < asks["sampled"] < 9
    assert (
        rig.c.post(
            f"/shadow/releases/{rid}/rate", json={"sample_rate": 0}, headers=hdr("root")
        ).status_code
        == 200
    )
    rig.ask(rig.questions()[0])
    assert rig.report(rid)["asks"]["sampled"] == asks["sampled"]  # paused: seen, not sampled
    assert (
        rig.c.post(
            f"/shadow/releases/{rid}/rate", json={"sample_rate": 2}, headers=hdr("root")
        ).status_code
        == 422
    )
    assert (
        rig.c.post(
            f"/shadow/releases/{rid}/rate", json={"sample_rate": 1}, headers=hdr("ann")
        ).status_code
        == 403
    )


# ---- rules around the release ----------------------------------------------------------------------
def test_roles_gate_the_release_routes(rig: Rig) -> None:
    ver = rig.approved()
    c = rig.c
    body = {"connector_id": "renamed", "version": ver}
    assert c.post("/shadow/releases", json=body).status_code in {401, 403}
    assert c.post("/shadow/releases", json=body, headers=hdr("ann")).status_code == 403
    assert c.post("/shadow/releases", json=body, headers=hdr("carol")).status_code == 403
    assert (
        c.post(
            "/shadow/releases", json={**body, "connector_id": "ghost"}, headers=hdr("root")
        ).status_code
        == 404
    )
    assert (
        c.post(
            "/shadow/releases", json={**body, "version": "9.9.9"}, headers=hdr("root")
        ).status_code
        == 404
    )
    assert c.get("/shadow/releases", headers=hdr("viewer")).status_code == 403
    assert c.get("/shadow/policy", headers=hdr("viewer")).status_code == 200
    rid = rig.release(ver, rate=None)
    assert (
        c.post("/shadow/releases", json=body, headers=hdr("root")).status_code == 409
    )  # one open release
    assert c.post(f"/shadow/releases/{rid}/start", json={}, headers=hdr("ann")).status_code == 403
    assert c.get(f"/shadow/releases/{rid}", headers=hdr("viewer")).status_code == 403
    assert c.get("/shadow/releases/MR-nope", headers=hdr("ann")).status_code == 404
    assert (
        c.post(f"/shadow/releases/{rid}/promote", json={}, headers=hdr("carol")).status_code == 409
    )  # a draft
    assert (
        c.post(
            f"/shadow/releases/{rid}/start", json={"sample_rate": 0}, headers=hdr("root")
        ).status_code
        == 422
    )
    # criteria cannot be looser than the deployment's floor
    assert (
        c.post(
            f"/shadow/releases/{rid}/start", json={"min_compared": 1}, headers=hdr("root")
        ).status_code
        == 422
    )
    assert (
        c.post(
            f"/shadow/releases/{rid}/start", json={"min_agreement": 0.9}, headers=hdr("root")
        ).status_code
        == 422
    )
    assert (
        c.post(
            f"/shadow/releases/{rid}/start", json={"max_cost_ratio": 50}, headers=hdr("root")
        ).status_code
        == 422
    )
    ok = c.post(
        f"/shadow/releases/{rid}/start",
        json={"min_compared": 5, "max_latency_ratio": 4},
        headers=hdr("root"),
    )
    assert ok.status_code == 200 and ok.json()["gates"]["min_compared"] == 5
    assert (
        c.post(f"/shadow/releases/{rid}/start", json={}, headers=hdr("root")).status_code == 409
    )  # already started


def test_a_privilege_change_during_shadow_blocks_promotion(rig: Rig) -> None:
    ver = rig.approved()
    rid = rig.release(ver)
    rig.drive(2)
    real = rig.shadow._privilege
    rig.shadow._privilege = lambda cid: {
        **real(cid),
        "fingerprint": "changed",
        "state": "acknowledged",
    }
    r = rig.c.post(f"/shadow/releases/{rid}/promote", json={}, headers=hdr("carol"))
    assert r.status_code == 409 and "privileges on the source changed" in r.json()["detail"]
    rig.shadow._privilege = lambda cid: {**real(cid), "state": "blocked"}
    r = rig.c.post(f"/shadow/releases/{rid}/promote", json={}, headers=hdr("carol"))
    assert r.status_code == 409 and "blocked" in r.json()["detail"]
    rig.shadow._privilege = real
    assert (
        rig.c.post(f"/shadow/releases/{rid}/promote", json={}, headers=hdr("carol")).status_code
        == 200
    )


def test_nothing_to_compare_with_cannot_pass(rig: Rig) -> None:
    from ella_discovery import Reference

    ver = rig.approved()
    rig.shadow._reference = lambda cid: Reference("none")
    rid = rig.release(ver)
    rig.drive(1)
    rep = rig.report(rid)
    assert rep["reference"] == "none" and not rep["passing"]
    assert rep["asks"]["without_reference"] >= 3 and rep["queries"]["compared"] == 0
    assert (
        rig.c.post(f"/shadow/releases/{rid}/promote", json={}, headers=hdr("carol")).status_code
        == 409
    )


def test_a_second_release_replaces_the_live_one_and_compares_with_it(rig: Rig) -> None:
    v1 = rig.approved()
    first = rig.release(v1)
    rig.drive(2)
    assert (
        rig.c.post(f"/shadow/releases/{first}/promote", json={}, headers=hdr("carol")).status_code
        == 200
    )
    # a second mapping, the same content, would be "no change"; make a real change by approving a run
    # that decides one more field differently
    assert (
        rig.c.post(
            "/shadow/releases", json={"connector_id": "renamed", "version": v1}, headers=hdr("root")
        ).status_code
        == 201
    )  # a draft of the live version is allowed
    rows = rig.c.get("/shadow/releases?connector_id=renamed", headers=hdr("ann")).json()
    assert {r["state"] for r in rows} == {"live", "draft"}
    second = next(r["release_id"] for r in rows if r["state"] == "draft")
    s = rig.c.post(f"/shadow/releases/{second}/start", json={"sample_rate": 1}, headers=hdr("root"))
    assert s.status_code == 200 and s.json()["reference"] if "reference" in s.json() else True
    rig.drive(2)
    rep = rig.report(second)
    assert rep["reference"] == "live" and rep["passing"]
    assert (
        rig.c.post(f"/shadow/releases/{second}/promote", json={}, headers=hdr("carol")).status_code
        == 200
    )
    states = {
        r["release_id"]: r["state"]
        for r in rig.c.get("/shadow/releases", headers=hdr("ann")).json()
    }
    assert states == {first: "retired", second: "live"}


def test_direct_activation_is_recorded_and_can_be_switched_off(
    tmp_path: Path, world: World
) -> None:
    rig = make_rig(tmp_path / "a", world)
    ver = rig.approved()
    act = rig.c.post(f"/discovery/connectors/renamed/versions/{ver}/activate", headers=hdr("root"))
    assert act.status_code == 200
    rows = rig.c.get("/shadow/releases", headers=hdr("ann")).json()
    assert len(rows) == 1 and rows[0]["state"] == "live" and rows[0]["shadow_skipped"] is True
    kinds = [e["kind"] for e in AuditLog(rig.tmp / "store" / "audit.sqlite").events()]
    assert "shadow.skipped" in kinds
    assert (
        rig.c.post("/discovery/connectors/renamed/deactivate", headers=hdr("root")).status_code
        == 200
    )
    assert rig.c.get("/shadow/releases", headers=hdr("ann")).json()[0]["state"] == "retired"

    strict = make_rig(tmp_path / "b", world, shadow_required=True)
    ver = strict.approved()
    r = strict.c.post(f"/discovery/connectors/renamed/versions/{ver}/activate", headers=hdr("root"))
    assert r.status_code == 409 and "shadow period" in r.json()["detail"]
    assert strict.c.get("/shadow/policy", headers=hdr("viewer")).json()["required"] is True


def test_state_survives_a_restart(rig: Rig, world: World) -> None:
    ver = rig.approved()
    rid = rig.release(ver)
    rig.drive(2)
    assert (
        rig.c.post(f"/shadow/releases/{rid}/promote", json={}, headers=hdr("carol")).status_code
        == 200
    )
    again = TestClient(
        create_app(Settings(data_dir=rig.tmp, auth_tokens=SPEC2, shadow_min_compared=3))
    )
    svc = again.app.state.services  # type: ignore[attr-defined]
    svc.connectors["renamed"] = sql_connector(rig.v, svc.audit)
    row = again.get(f"/shadow/releases/{rid}", headers=hdr("ann")).json()
    assert row["state"] == "live" and row["report"]["queries"]["compared"] >= 6


# ---- the store ---------------------------------------------------------------------------------------
def test_the_store_refuses_to_rewrite_history(tmp_path: Path) -> None:
    store = ShadowStore(tmp_path / "s.sqlite")
    store.add_release(
        {"release_id": "MR-1", "connector_id": "c", "version": "1.0.0", "content_hash": "h",
         "yaml": "x: 1", "run_id": "DR-1", "author": "a", "reviewers": ["r"], "approved_by": "p",
         "approved_at": "t", "created_by": "a", "created_at": "t", "shadow_skipped": False,
         "state": "draft"}
    )  # fmt: skip
    store.add_transition("MR-1", None, "draft", "a", "t")
    db = sqlite3.connect(tmp_path / "s.sqlite", isolation_level=None)
    for sql in (
        "UPDATE releases SET yaml='y: 2' WHERE release_id='MR-1'",
        "UPDATE releases SET approved_by='me' WHERE release_id='MR-1'",
        "UPDATE releases SET author='me' WHERE release_id='MR-1'",
        "UPDATE releases SET state='live' WHERE release_id='MR-1'",  # draft cannot jump to live
        "DELETE FROM releases WHERE release_id='MR-1'",
        "UPDATE transitions SET by='me'",
        "DELETE FROM transitions",
    ):
        with pytest.raises(sqlite3.DatabaseError):
            db.execute(sql)
    store.update_release("MR-1", state="shadow", gates={"min_compared": 3})
    with pytest.raises(sqlite3.DatabaseError):  # criteria are fixed once set
        store.update_release("MR-1", gates={"min_compared": 1})
    store.update_release("MR-1", state="live")
    with pytest.raises(
        sqlite3.DatabaseError
    ):  # and nothing comes back from retired or live to draft
        store.update_release("MR-1", state="draft")
    store.update_release("MR-1", privilege_snapshot={"fingerprint": "a"})
    with pytest.raises(sqlite3.DatabaseError):
        store.update_release("MR-1", privilege_snapshot={"fingerprint": "b"})
    assert store.release("MR-1")["yaml"] == "x: 1"  # type: ignore[index]


# ---- comparing and masking ----------------------------------------------------------------------------
def ir(**kw: Any) -> QueryIR:
    base: dict[str, Any] = {"entity": "customers", "limit": 50}
    return QueryIR.model_validate({**base, **kw})


def path(rows: list[dict[str, Any]], q: int = 1) -> PathRun:
    return PathRun(True, rows, "", q, len(rows), 1.0)


def test_examples_show_shapes_not_values() -> None:
    ref = path([{"customer_id": "CUST-1234", "name": "Juniper Quay", "country": "GB"}])
    cand = path([{"customer_id": "CUST-9999", "name": "Juniper Quay", "country": "FR"}])
    out = compare(ir(), "customers", ref, cand)
    assert out.outcome == "disagree" and out.kind == "values"
    flat = str(out.examples)
    assert "CUST-1234" not in flat and "CUST-9999" not in flat and "Juniper" not in flat
    cells = out.examples[0]["reference"]
    assert cells["customer_id"] == "AAAA-9{4}" or cells["customer_id"].startswith("A")
    assert cells["country"] == "GB"  # a plain non-personal category stays readable


def test_aggregates_compare_by_group_and_agree_within_rounding() -> None:
    q = ir(entity="transactions", group_by=["counterparty_country"],
           aggregates=[{"fn": "count", "field": "*", "alias": "n"}, {"fn": "sum", "field": "amount", "alias": "total"}])  # fmt: skip
    a = path([{"counterparty_country": "GB", "n": 2, "total": 10.0000001},
              {"counterparty_country": "FR", "n": 1, "total": 5.0}])  # fmt: skip
    b = path([{"counterparty_country": "FR", "n": 1, "total": 5.0},
              {"counterparty_country": "GB", "n": 2, "total": 10.0}])  # fmt: skip
    assert compare(q, "x", a, b).outcome == "agree"  # order and float noise do not matter
    c = path([{"counterparty_country": "GB", "n": 2, "total": 100.0},
              {"counterparty_country": "FR", "n": 1, "total": 5.0}])  # fmt: skip
    out = compare(q, "x", a, c)
    assert out.kind == "values" and "10 times" in out.examples[0]["note"]
    assert out.examples[0]["reference"]["n"] == "2"  # a count is not personal; shown as is
    assert out.examples[0]["reference"]["total"] != "10.0"  # a sum is shown as a shape
    d = path([{"counterparty_country": "GB", "n": 2, "total": 10.0}])
    assert compare(q, "x", a, d).kind == "row_count"


def test_an_error_on_one_path_is_not_a_disagreement_on_the_other() -> None:
    bad = PathRun(False, [], "UnknownDataset: nope", 1, 0, 1.0)
    good = path([{"customer_id": "c"}])
    assert compare(ir(), "x", bad, good).outcome == "reference_error"
    out = compare(ir(), "x", good, bad)
    assert out.outcome == "disagree" and out.kind == "shadow_error"
    assert "UnknownDataset" in out.examples[0]["note"]


def test_every_token_in_the_fixture_is_distinct() -> None:
    assert len(set(TOKENS.values()) | {DANA}) == len(TOKENS) + 1


def test_release_snapshot_holds_no_raw_grants_or_ack_reason() -> None:
    from ella_api.shadow_routes import privilege_view

    class Status:
        state = "acknowledged"
        write_access = True
        privileges = ("INSERT ON payroll.salaries", "GRANT UPDATE ON core.accounts")
        fingerprint = "f" * 64
        acknowledged_by = "root"
        acknowledged_at = None
        expires_at = None
        reason = "ticket 4411, payroll team account"
        verified = True

    class Conn:
        status = Status()

        def recheck(self) -> None:
            return None

    snap = privilege_view(Conn())  # type: ignore[arg-type]
    text = repr(snap)
    assert "privileges" not in snap and "reason" not in snap
    assert "payroll" not in text and "4411" not in text
    assert snap["grant_count"] == 2 and len(snap["grants"]) == 2
    assert snap["fingerprint"] == "f" * 64


def test_old_snapshots_with_raw_grants_are_redacted_on_read() -> None:
    from ella_discovery.shadow import ShadowService

    old = {
        "state": "acknowledged",
        "write_access": True,
        "privileges": ["INSERT on payroll.salaries"],
        "reason": "ticket 4411",
        "fingerprint": "abc",
    }
    safe = ShadowService._safe_priv(old)
    assert "privileges" not in safe and "reason" not in safe
    assert safe["grant_count"] == 1 and safe["fingerprint"] == "abc"
    assert "payroll" not in repr(safe) and "4411" not in repr(safe)
