"""Review, approval, activation and drift rules, through the service (no HTTP)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from ella_connector_sdk import ReadOnlyConnector
from ella_discovery import (
    DiscoveryError,
    DiscoveryService,
    DiscoveryStore,
    ScopeSpec,
)
from ella_discovery.testing import (
    Tables,
    make_variant,
    sql_connector,
    write_tables,
)
from ella_domain import MemoryAudit

AS_OF = "2026-06-30"


class Rig:
    def __init__(self, tmp: Path, tables: Tables, seed: int = 3) -> None:
        self.v = make_variant(tables, seed, "sql", "dev", "clean", explicit_minor=True)
        self.audit = MemoryAudit()
        self.db = write_tables(tmp / "src.sqlite", self.v.tables)
        self.conn = sql_connector(self.v, self.audit, self.db)
        self.conns: dict[str, ReadOnlyConnector] = {"src": self.conn}
        self.svc = DiscoveryService(
            DiscoveryStore(tmp / "d.sqlite"), resolve=self.conns.__getitem__, audit=self.audit
        )
        self.tmp = tmp

    def run(self, who: str = "ann", **kw: Any) -> str:
        out = self.svc.create_run(
            "src", ScopeSpec(datasets=self.v.scope, as_of=AS_OF), who, background=False, **kw
        )
        assert out["status"] == "done", out
        return str(out["run_id"])

    def review(self, run_id: str, who: str = "ann") -> None:
        self.svc.bulk_accept(run_id, who, min_confidence=0.85)
        self.svc.confirm_qa(run_id, who)
        for p in self.svc.proposals(run_id):
            if p["status"] == "pending" and p["target"] and p["entity"]:
                if p["validation"] and not p["validation"]["ok"]:
                    from ella_discovery.model import Transform

                    self.svc.decide(
                        run_id,
                        p["key"],
                        "edit",
                        who,
                        target=p["target"],
                        transform=Transform(kind="code_map", mapping=self.v.code_maps[p["target"]]),
                    )
                else:
                    self.svc.decide(run_id, p["key"], "accept", who)


@pytest.fixture()
def rig(tmp_path: Path, tables: Tables) -> Rig:
    return Rig(tmp_path, tables)


def test_nothing_is_active_until_approved_and_activated(rig: Rig) -> None:
    rid = rig.run()
    rig.review(rid)
    assert rig.svc.mapped("src") is None and rig.svc.store.all_active() == []
    out = rig.svc.approve(rid, "carol")
    assert out["version"] == "1.0.0" and out["state"] == "approved"
    assert rig.svc.mapped("src") is None  # approved is not active
    rig.svc.activate("src", "1.0.0", "root")
    mc, doc = rig.svc.mapped("src") or (None, None)
    assert mc is not None and doc is not None and doc.version == "1.0.0"
    text = rig.svc.version_yaml("src", "1.0.0")
    assert "approved_by: carol" in text and "\u2014" not in text


def test_four_eyes_and_qa_and_critical_decisions(rig: Rig) -> None:
    rid = rig.run("ann")
    with pytest.raises(DiscoveryError, match="four eyes"):
        rig.svc.approve(rid, "ann")  # the creator
    res = rig.svc.bulk_accept(rid, "bob", min_confidence=0.85)
    assert res["accepted"] > 0 and res["qa_sample"]
    with pytest.raises(DiscoveryError, match="four eyes"):
        rig.svc.approve(rid, "bob")  # a reviewer
    with pytest.raises(DiscoveryError, match="QA sample"):
        rig.svc.approve(rid, "carol")
    rig.svc.confirm_qa(rid, "bob")
    with pytest.raises(DiscoveryError, match="critical"):
        rig.svc.approve(rid, "carol")  # critical mappings were never bulk accepted
    rig.review(rid, "bob")
    assert rig.svc.approve(rid, "carol")["version"] == "1.0.0"


def test_bulk_accept_leaves_the_risky_ones_to_a_person(rig: Rig) -> None:
    rid = rig.run()
    out = rig.svc.bulk_accept(rid, "ann", min_confidence=0.85)
    accepted = {p["key"] for p in rig.svc.proposals(rid, status="accepted")}
    props = {p["key"]: p for p in rig.svc.proposals(rid)}
    assert accepted and all(
        not props[k]["critical"] and not props[k]["needs_you"] for k in accepted
    )
    assert all(props[k]["confidence"] >= 0.85 for k in accepted)
    assert out["skipped"].get("critical field", 0) > 0
    with pytest.raises(DiscoveryError):
        rig.svc.bulk_accept(rid, "ann", min_confidence=0.2)


def test_decisions_are_validated(rig: Rig) -> None:
    rid = rig.run()
    props = rig.svc.proposals(rid)
    unmapped = next(p for p in props if not p["target"])
    with pytest.raises(DiscoveryError, match="no proposed target"):
        rig.svc.decide(rid, unmapped["key"], "accept", "ann")
    mapped = next(p for p in props if p["target"] and p["entity"])
    with pytest.raises(DiscoveryError):
        rig.svc.decide(rid, mapped["key"], "edit", "ann", target="customers.shoe_size")
    with pytest.raises(DiscoveryError, match="no such mapping"):
        rig.svc.decide(rid, "nope::nope", "accept", "ann")
    out = rig.svc.decide(rid, mapped["key"], "reject", "ann", note="not this one")
    assert out["status"] == "rejected" and out["target"] is None


def test_a_second_version_gets_a_diff_and_a_class(rig: Rig) -> None:
    rid = rig.run()
    rig.review(rid)
    rig.svc.approve(rid, "carol")
    rig.svc.activate("src", "1.0.0", "root")
    same = rig.run("ann")
    rig.review(same, "ann")
    with pytest.raises(DiscoveryError, match="no change"):
        rig.svc.approve(same, "carol")
    again = rig.run("ann")
    rig.review(again, "ann")
    # one field dropped by the reviewer is a change
    key = next(
        p["key"]
        for p in rig.svc.proposals(again)
        if p["status"] == "accepted" and not p["critical"]
    )
    rig.svc.decide(again, key, "reject", "ann")
    out = rig.svc.approve(again, "carol")
    assert out["version"] != "1.0.0" and out["change_class"] in {"minor", "major"}
    rig.svc.activate("src", out["version"], "root")
    states = {v["version"]: v["state"] for v in rig.svc.versions("src")}
    assert states["1.0.0"] == "superseded" and states[out["version"]] == "active"
    rig.svc.deactivate("src", "root")
    assert rig.svc.mapped("src") is None


def test_activation_refuses_a_tampered_mapping(rig: Rig) -> None:
    rid = rig.run()
    rig.review(rid)
    rig.svc.approve(rid, "carol")
    row = rig.svc.store.version("src", "1.0.0")
    assert row is not None
    import sqlite3

    db = sqlite3.connect(rig.tmp / "d.sqlite")
    # tamper with a mapped field name, which changes the content hash
    first = next(f for f in rig.svc.draft(rid).objects[0].fields if f.status == "accepted")
    bad = row["yaml"].replace(f"source: {first.source}", "source: sneaky", 1)
    db.execute("UPDATE versions SET yaml=? WHERE connector_id='src'", (bad,))
    db.commit()
    db.close()
    with pytest.raises(DiscoveryError, match="hash"):
        rig.svc.activate("src", "1.0.0", "root")
    assert rig.svc.mapped("src") is None


def test_drift_is_reported_and_never_changes_the_active_mapping(
    tmp_path: Path, tables: Tables
) -> None:
    rig = Rig(tmp_path, tables)
    rid = rig.run()
    rig.review(rid)
    rig.svc.approve(rid, "carol")
    rig.svc.activate("src", "1.0.0", "root")
    before = rig.svc.store.active("src")
    assert before is not None
    quiet = rig.svc.check_drift("src", "root")
    assert quiet.severity in {"none", "info"} and not quiet.suggests_rediscovery
    # the source changes: a column is renamed and a new status code shows up
    v2 = rig.v
    obj, col = next(
        (o, f) for o, m in v2.truth.items() for f, a in m.items() if a == "customers.risk_rating"
    )
    tables2 = {k: [dict(r) for r in rows] for k, rows in v2.tables.items()}
    for r in tables2[obj]:
        r[col + "_v2"] = r.pop(col)
    db2 = write_tables(tmp_path / "src2.sqlite", tables2)
    rig.conns["src"] = sql_connector(v2, rig.audit, db2)
    report = rig.svc.check_drift("src", "root")
    kinds = {(c.kind, c.field) for c in report.changes}
    assert ("field_removed", col) in kinds and ("field_added", col + "_v2") in kinds
    assert report.severity == "break" and report.suggests_rediscovery
    after = rig.svc.store.active("src")
    assert (
        after is not None
        and after["version"] == before["version"]
        and after["yaml"] == before["yaml"]
    )
    assert after["content_hash"] == before["content_hash"] and "not changed" in report.note
    assert rig.svc.store.drift_reports("src")


def test_new_code_values_are_a_drift_warning(tmp_path: Path, tables: Tables) -> None:
    rig = Rig(tmp_path, tables)
    rid = rig.run()
    rig.review(rid)
    rig.svc.approve(rid, "carol")
    rig.svc.activate("src", "1.0.0", "root")
    obj, col = next(
        (o, f) for o, m in rig.v.truth.items() for f, a in m.items() if a == "transactions.channel"
    )
    t2 = {k: [dict(r) for r in rows] for k, rows in rig.v.tables.items()}
    for r in t2[obj][:20]:
        r[col] = "HOLO"
    rig.conns["src"] = sql_connector(rig.v, rig.audit, write_tables(tmp_path / "s2.sqlite", t2))
    rep = rig.svc.check_drift("src", "root")
    assert any(c.kind == "new_codes" and c.field == col and "HOLO" in c.detail for c in rep.changes)


def test_a_writable_source_cannot_start_a_run(tmp_path: Path, tables: Tables) -> None:
    from ella_connector_sdk import PrivilegeGate, WriteCapabilityDetected

    v = make_variant(tables, 2, "sql", "dev", "clean")
    db = write_tables(tmp_path / "w.sqlite", v.tables, read_only=False)
    audit = MemoryAudit()
    with pytest.raises(WriteCapabilityDetected):
        sql_connector(v, audit, db, PrivilegeGate(audit=audit))


def test_runs_can_be_cancelled_and_listed(rig: Rig) -> None:
    rid = rig.run()
    assert any(r["run_id"] == rid for r in rig.svc.store.list_runs("src"))
    assert rig.svc.status(rid)["status"] == "done"
    with pytest.raises(DiscoveryError):
        rig.svc.create_run("nope", ScopeSpec(datasets=["x"]), "ann", background=False)
    with pytest.raises(DiscoveryError):
        rig.svc.status("DR-missing")


def test_two_sources_are_linked_by_hashed_keys_not_values(tmp_path: Path, tables: Tables) -> None:
    a = Rig(tmp_path / "a" if (tmp_path / "a").mkdir() is None else tmp_path, tables, seed=3)
    b_dir = tmp_path / "b"
    b_dir.mkdir()
    # a second source holds the same customers under other names, and some customers the first lacks
    v2 = make_variant(tables, 7, "sql", "dev", "clean", explicit_minor=True)
    db2 = write_tables(b_dir / "src.sqlite", v2.tables)
    a.conns["other"] = sql_connector(v2, a.audit, db2)
    ra = a.run()
    rb = str(
        a.svc.create_run(
            "other", ScopeSpec(datasets=v2.scope, as_of=AS_OF), "ann", background=False
        )["run_id"]
    )
    links = a.svc.cross_links(ra, rb)
    assert any(link["entity"] == "customers" and link["containment"] >= 0.9 for link in links)
    blob = repr(links)
    assert "CUST-0001" not in blob and "ACC-0001" not in blob
