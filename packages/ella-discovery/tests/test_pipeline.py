"""The pipeline over renamed sources and the awkward cases a real source has."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from ella_connector_sdk import PrivilegeGate, WriteCapabilityDetected
from ella_discovery import PipelineInput, SamplingLimits, ScopeSpec, run_pipeline
from ella_discovery.model import RunResult
from ella_discovery.privacy import LeakGate
from ella_discovery.testing import (
    Tables,
    Variant,
    discover,
    make_variant,
    search_connector,
    sql_connector,
    write_sqlite,
    write_tables,
)
from ella_domain import MemoryAudit
from ella_llm import FakeChatModel
from ella_vault import LeakBlocked


def field_of(v: Variant, entity: str, attr: str) -> tuple[str, str]:
    for obj, m in v.truth.items():
        for f, a in m.items():
            if a == f"{entity}.{attr}":
                return obj, f
    raise KeyError(attr)


def accuracy(v: Variant, res: RunResult) -> tuple[int, int]:
    ok = n = 0
    for p in res.proposals:
        t = v.truth[p.object].get(p.source_field)
        if p.entity == v.entity_of[p.object] and t:
            n += 1
            ok += p.target == t
    return ok, n


@pytest.mark.parametrize("kind", ["sql", "search"])
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_renamed_sources_are_mapped(tmp_path: Path, tables: Tables, kind: str, seed: int) -> None:
    v = make_variant(tables, seed, kind, "dev", "mixed")  # type: ignore[arg-type]
    res = discover(v, tmp_path)
    assert {e.object: e.entity for e in res.entities} == v.entity_of
    ok, n = accuracy(v, res)
    assert ok / n >= 0.85, (ok, n)
    # every wrong or missing mapping is something a person is asked about
    for p in res.proposals:
        t = v.truth[p.object].get(p.source_field)
        if p.entity == v.entity_of[p.object] and p.target != t and (t or p.target):
            assert p.needs_you, (p.object, p.source_field, p.target, t)
    assert all(p.alternatives is not None for p in res.proposals)
    assert res.coverage.items and res.dq.objects and res.volume.queries_planned > 0
    assert res.stats["rows_read"] > 0


def test_a_run_is_repeatable(tmp_path: Path, tables: Tables) -> None:
    v = make_variant(tables, 4, "sql", "held", "mixed")
    a, b = discover(v, tmp_path), discover(v, tmp_path)
    assert [(p.key, p.target, p.confidence) for p in a.proposals] == [
        (p.key, p.target, p.confidence) for p in b.proposals
    ]


# ---- read-only --------------------------------------------------------------------------------
def test_the_source_is_only_read(tmp_path: Path, tables: Tables) -> None:
    v = make_variant(tables, 5, "sql", "dev", "mixed")
    db = write_sqlite(v, tmp_path / "s.sqlite")
    before = hashlib.sha256(db.read_bytes()).hexdigest()
    audit = MemoryAudit()
    run_pipeline(
        PipelineInput(sql_connector(v, audit), "s", ScopeSpec(datasets=v.scope, as_of="2026-06-30"))
    )
    assert hashlib.sha256(db.read_bytes()).hexdigest() == before
    sv = make_variant(tables, 5, "search", "dev", "mixed")
    conn, cluster = search_connector(sv, audit, attest_read_only=True)
    run_pipeline(PipelineInput(conn, "i", ScopeSpec(datasets=sv.scope, as_of="2026-06-30")))
    assert cluster.methods() <= {"GET", "POST"}
    assert not any(
        any(w in r.url for w in ("_bulk", "_update", "_delete", "_doc")) for r in cluster.sent
    )


def test_a_writable_account_blocks_until_an_admin_acknowledges(
    tmp_path: Path, tables: Tables
) -> None:
    v = make_variant(tables, 6, "sql", "dev", "clean")
    db = write_sqlite(v, tmp_path / "w.sqlite", read_only=False)
    audit = MemoryAudit()
    gate = PrivilegeGate(audit=audit)
    with pytest.raises(WriteCapabilityDetected) as e:
        sql_connector(v, audit, db, gate)
    with pytest.raises(Exception, match="administrator"):
        gate.acknowledge(e.value.finding, actor="ann", roles=["investigator"], reason="x")
    gate.acknowledge(
        e.value.finding, actor="root", roles=["admin"], reason="the file is on a read-only share"
    )
    conn = sql_connector(v, audit, db, gate)
    res = run_pipeline(PipelineInput(conn, "w", ScopeSpec(datasets=v.scope, as_of="2026-06-30")))
    assert res.privilege["state"] == "acknowledged" and res.privilege["write_access"] is True
    assert res.privilege["acknowledged_by"] == "root"
    assert any("write capability" in i for i in res.open_items)


# ---- sampling limits --------------------------------------------------------------------------
def _big(tables: Tables, n: int) -> Tables:
    t = tables["transactions"]
    rows = []
    for i in range(n):
        r = dict(t[i % len(t)])
        r["txn_id"] = f"B{i:07d}"
        d = 1 + (i * 7919) % 180
        r["ts"] = f"2026-{1 + (d - 1) // 30:02d}-{(d - 1) % 28 + 1:02d}"
        rows.append(r)
    return {**tables, "transactions": rows}


def test_a_large_table_is_sampled_never_scanned(tmp_path: Path, tables: Tables) -> None:
    big = _big(tables, 30_000)
    db = write_tables(tmp_path / "big.sqlite", big)
    from ella_connector_sql_warehouse import SqlWarehouseConnector

    conn = SqlWarehouseConnector(db, audit=MemoryAudit())
    res = run_pipeline(
        PipelineInput(
            conn,
            "big",
            ScopeSpec(datasets=["transactions"], as_of="2026-06-30"),
            limits=SamplingLimits(rows_per_object=200),
        )
    )
    assert res.stats["rows_read"] <= 200 + 60 + 200 and res.stats["rows_read"] < 1000
    assert res.stats["queries"] < 30
    prof = res.profiles["transactions"]
    assert prof.row_estimate == 30_000 and prof.sampled_rows <= 260
    assert prof.strata[0]["slice"].startswith("recent by ts")
    assert prof.time_max == max(
        r["ts"] for r in big["transactions"]
    )  # the newest rows were preferred
    assert all(q.rows <= 200 for q in res.query_log if q.stage == "sample")


def test_budgets_stop_a_run_and_say_what_was_skipped(tmp_path: Path, tables: Tables) -> None:
    v = make_variant(tables, 7, "sql", "dev", "clean")
    res = discover(v, tmp_path, limits=SamplingLimits(max_queries=4))
    assert res.stats["queries"] <= 4 + 1
    assert any("not sampled" in g for g in res.gaps) and any(
        "stopped early" in i for i in res.open_items
    )


def test_throttle_and_run_timeout(tmp_path: Path, tables: Tables) -> None:
    v = make_variant(tables, 7, "sql", "dev", "clean")
    naps: list[float] = []
    now = [0.0]

    def tick() -> float:
        now[0] += 1.0
        return now[0]

    res = discover(
        v, tmp_path, limits=SamplingLimits(throttle_s=0.25), sleep=naps.append, clock=tick
    )
    assert naps and all(n == 0.25 for n in naps) and len(naps) >= res.stats["queries"] - 3
    res = discover(
        v, tmp_path, limits=SamplingLimits(timeout_s=12.0), sleep=naps.append, clock=tick
    )
    assert any("not sampled" in g for g in res.gaps)


# ---- awkward sources --------------------------------------------------------------------------
def test_unknown_enumerations_are_flagged_not_guessed(tmp_path: Path, tables: Tables) -> None:
    v = make_variant(tables, 8, "sql", "dev", "clean")
    obj, f = field_of(v, "transactions", "direction")
    for r in v.tables[obj]:
        r[f] = "ZQ" if r[f] in {"debit", "DR", "D", "OUT", "1"} else "ZR"
    res = discover(v, tmp_path)
    p = next(x for x in res.proposals if x.object == obj and x.source_field == f)
    assert p.target != "transactions.direction" or (p.needs_you and p.unmapped_share > 0.5)
    assert p.needs_you
    assert any(obj in i and f in i for i in res.open_items) or p.target is None


def test_multiple_currencies_and_minor_units(tmp_path: Path, tables: Tables) -> None:
    v = make_variant(tables, 9, "sql", "dev", "clean", multi_currency=True, explicit_minor=True)
    res = discover(v, tmp_path)
    obj, f = field_of(v, "transactions", "amount")
    p = next(x for x in res.proposals if x.object == obj and x.source_field == f)
    assert (
        p.target == "transactions.amount"
        and p.transform.kind == "scale_by_currency"
        and p.transform.currency_field
    )
    assert any("multiple currencies" in fl for fl in res.profiles[obj].flags)
    assert p.validation and p.validation.ok


def test_integer_amounts_that_may_be_minor_units_need_a_person(
    tmp_path: Path, tables: Tables
) -> None:
    for seed in range(1, 60):
        v = make_variant(tables, seed, "sql", "dev", "clean", minor=True)
        if "named: False" in v.notes[0]:
            break
    res = discover(v, tmp_path)
    obj, f = field_of(v, "transactions", "amount")
    p = next(x for x in res.proposals if x.object == obj and x.source_field == f)
    assert p.target == "transactions.amount" and p.transform.kind == "identity"
    assert (
        p.needs_you
        and any("minor units" in fl for fl in p.flags)
        and any("minor units" in i for i in res.open_items)
    )


def test_time_zones_are_assumed_or_read(tmp_path: Path, tables: Tables) -> None:
    v = make_variant(tables, 10, "sql", "dev", "clean")
    obj, f = field_of(v, "transactions", "ts")
    for r in v.tables[obj]:
        r[f] = f"{str(r[f])[:10]}T09:30:00"
    res = discover(v, tmp_path)
    assert any("without an offset" in fl for fl in res.profiles[obj].flags)
    assert any("no time zone stored" in a for a in res.assumptions)
    for r in v.tables[obj]:
        r[f] = f"{str(r[f])[:10]}T09:30:00+02:00"
    res = discover(v, tmp_path)
    assert any("carry offsets" in fl for fl in res.profiles[obj].flags)


def test_epoch_timestamps_are_read_as_utc(tmp_path: Path, tables: Tables) -> None:
    for seed in range(1, 40):
        v = make_variant(tables, seed, "sql", "dev", "clean")
        if "ts format: epoch" in v.notes[1]:
            break
    res = discover(v, tmp_path)
    obj, f = field_of(v, "transactions", "ts")
    p = next(x for x in res.proposals if x.object == obj and x.source_field == f)
    assert (
        p.target == "transactions.ts"
        and p.transform.kind == "epoch_s"
        and any("UTC" in fl for fl in p.flags)
    )


def test_denormalised_table_is_flagged_and_not_executable(tmp_path: Path, tables: Tables) -> None:
    cust = {c["customer_id"]: c for c in tables["customers"]}
    acct = {a["account_id"]: a for a in tables["accounts"]}
    rows = []
    for t in tables["transactions"][:300]:
        c = cust[acct[t["account_id"]]["customer_id"]]
        rows.append(
            {
                "txn_id": t["txn_id"],
                "acct": t["account_id"],
                "booked": t["ts"],
                "amt": t["amount"],
                "dc": t["direction"],
                "chnl": t["channel"],
                "cust_id": c["customer_id"],
                "cust_name": c["name"],
                "cust_country": c["country"],
                "cust_risk": c["risk_rating"],
                "cust_type": c["customer_type"],
                "cust_status": c["status"],
                "cust_since": c["onboarded"],
                "cust_segment": c["segment_code"],
            }
        )
    db = write_tables(tmp_path / "wide.sqlite", {"txn_wide": rows})
    from ella_connector_sql_warehouse import SqlWarehouseConnector

    conn = SqlWarehouseConnector(db, audit=MemoryAudit(), datasets={"txn_wide": "txn_id"})
    res = run_pipeline(
        PipelineInput(conn, "w", ScopeSpec(datasets=["txn_wide"], as_of="2026-06-30"))
    )
    e = res.entities[0]
    assert (
        e.entity == "transactions" and e.denormalised and "customers" in e.secondary and e.needs_you
    )
    emb = [o for o in res.objects if o.entity == "customers"]
    assert emb and not emb[0].executable and "denormalised" in emb[0].reason
    assert any("denormalised" in i for i in res.open_items)


def test_sql_views_are_flagged_and_sampled_lightly(tmp_path: Path, tables: Tables) -> None:
    db = write_tables(
        tmp_path / "v.sqlite",
        {"txn_base": tables["transactions"]},
        views={"vw_txn": "SELECT * FROM txn_base"},
    )
    from ella_connector_sql_warehouse import SqlWarehouseConnector

    conn = SqlWarehouseConnector(db, audit=MemoryAudit(), datasets={"vw_txn": "txn_id"})
    res = run_pipeline(
        PipelineInput(
            conn,
            "v",
            ScopeSpec(datasets=["vw_txn"], as_of="2026-06-30"),
            limits=SamplingLimits(rows_per_object=500),
        )
    )
    o = res.schema_snapshot.objects[0]
    assert o.kind == "view" and any(
        "view" in f and "base tables are not visible" in f for f in o.flags
    )
    assert res.profiles["vw_txn"].sampled_rows <= 260
    assert any("is a view" in a for a in res.assumptions)
    synonym = run_pipeline(
        PipelineInput(
            conn,
            "v",
            ScopeSpec(datasets=["vw_txn"], kinds={"vw_txn": "synonym"}, as_of="2026-06-30"),
        )
    )
    assert synonym.schema_snapshot.objects[0].kind == "synonym"


def test_a_wide_table_goes_to_the_model_in_batches(tmp_path: Path, tables: Tables) -> None:
    wide = []
    for c in tables["customers"]:
        r = dict(c)
        r.update({f"attr_{i:03d}": f"v{(i * 7 + len(wide)) % 13}" for i in range(140)})
        wide.append(r)
    db = write_tables(tmp_path / "wide.sqlite", {"party": wide})
    from ella_connector_sql_warehouse import SqlWarehouseConnector

    conn = SqlWarehouseConnector(db, audit=MemoryAudit(), datasets={"party": "customer_id"})
    model = FakeChatModel(responder=lambda req: json.dumps({"fields": []}))
    res = run_pipeline(
        PipelineInput(conn, "w", ScopeSpec(datasets=["party"], as_of="2026-06-30"), model=model)
    )
    assert len(res.schema_snapshot.objects[0].fields) == 150 and any(
        "wide:" in f for f in res.schema_snapshot.objects[0].flags
    )
    sizes = [len(json.loads(r.messages[1].content)["fields"]) for r in model.requests]
    assert len(sizes) >= 4 and max(sizes) <= 40 and sum(sizes) >= 150
    assert {e.entity for e in res.entities} == {"customers"}


def test_missing_permissions_are_reported_not_hidden(tmp_path: Path, tables: Tables) -> None:
    v = make_variant(tables, 11, "sql", "dev", "clean")
    scope = [*v.scope, "ghost_table"]
    audit = MemoryAudit()
    res = run_pipeline(
        PipelineInput(
            sql_connector(write_sqlite(v, tmp_path / "g.sqlite") and v, audit),
            "g",
            ScopeSpec(datasets=scope, as_of="2026-06-30"),
        )
    )
    ghost = next(o for o in res.schema_snapshot.objects if o.name == "ghost_table")
    assert not ghost.visible and ghost.missing_reason
    assert any("ghost_table" in g and "not visible" in g for g in res.gaps)
    assert any("ghost_table" in i for i in res.open_items)


def test_field_level_security_shows_as_a_hidden_field(tmp_path: Path, tables: Tables) -> None:
    v = make_variant(tables, 12, "search", "dev", "clean")
    obj, f = field_of(v, "customers", "risk_rating")
    top, _, leaf = f.partition(".")
    for d in v.indices[obj][
        "docs"
    ]:  # the credential's role hides this field: the mapping lists it, the documents do not
        (d[top] if leaf else d).pop(leaf or top, None)
    res = discover(v, tmp_path)
    cp = res.profiles[obj].columns.get(f)
    assert cp is not None and cp.possibly_masked and cp.inferred == "empty"
    assert any(f in g and "hidden from this credential" in g for g in res.gaps)
    assert not any(p.target == "customers.risk_rating" for p in res.proposals if p.object == obj)
    cov = {i.id: i for i in res.coverage.items}
    assert cov["Q-CUSTOMER-FILTER"].status in {"degraded", "supported"}


def test_index_patterns_and_time_based_rollover(tmp_path: Path, tables: Tables) -> None:
    from ella_connector_search_index import create_connector
    from ella_connector_search_index.testing import FakeCluster

    v = make_variant(tables, 13, "search", "dev", "clean")
    obj, ts = field_of(v, "transactions", "ts")
    docs = v.indices[obj]["docs"]
    by_month: dict[str, list[Any]] = {}
    for d in docs:
        m = str(d[ts])[:7] if isinstance(d[ts], str) else "1970-01"
        by_month.setdefault(m, []).append(d)
    months = sorted(by_month)[:3]
    indices = {
        f"txn-{m.replace('-', '.')}": {"mappings": v.indices[obj]["mappings"], "docs": by_month[m]}
        for m in months
    }
    cluster = FakeCluster(indices)
    conn = create_connector(
        {
            "base_url": "https://search.example.test:9200",
            "indices": ["txn-*"],
            "attest_read_only": True,
        },
        audit=MemoryAudit(),
        transport=cluster,
    )
    res = run_pipeline(PipelineInput(conn, "r", ScopeSpec(datasets=["txn-*"], as_of="2026-06-30")))
    o = res.schema_snapshot.objects[0]
    assert o.name == "txn-*" and len(o.backing) == len(months)
    assert any("time-based rollover" in fl for fl in o.flags)
    assert res.entities[0].entity == "transactions"
    from ella_discovery.draft import build_doc
    from ella_discovery.model import Decision

    dec = {
        p.key: Decision(key=p.key, action="accept", by="t", at="")
        for p in res.proposals
        if p.target
    }
    doc = build_doc("r", "run", res, dec, ["txn-*"])
    assert doc.objects[0].object == "txn-*" and not any("2026" in x.object for x in doc.objects)


def test_pattern_counts_and_type_conflicts() -> None:
    from types import SimpleNamespace as NS

    from ella_discovery.introspect import _enrich_search
    from ella_discovery.model import FieldSchema, ObjectSchema

    f = NS(
        path="a", type="keyword", nested=False, caps_types=[], searchable=True, aggregatable=False
    )
    schema = NS(
        indices=[
            NS(name="logs-000001", kind="index", aliases=["logs"], doc_count=5, fields=[f]),
            NS(
                name="logs-000002",
                kind="index",
                aliases=["logs"],
                doc_count=7,
                fields=[NS(**{**f.__dict__, "type": "text"})],
            ),
        ]
    )
    o = ObjectSchema(name="logs-*", kind="pattern", fields=[FieldSchema(path="a", type="keyword")])
    _enrich_search(o, schema)
    assert o.row_estimate == 12 and o.backing == ["logs-000001", "logs-000002"]
    assert (
        any("conflicting types" in x for x in o.flags) and "not aggregatable" in o.fields[0].notes
    )


# ---- privacy and the model --------------------------------------------------------------------
def _scripted(mode: str) -> FakeChatModel:
    def respond(req: Any) -> str:
        payload = json.loads(req.messages[1].content)
        out = []
        for fld in payload["fields"]:
            short = [s["target"] for s in fld["shortlist"] if s["target"]]
            if mode == "agree" and short:
                out.append(
                    {
                        "ref": fld["ref"],
                        "choice": short[0],
                        "confidence": 0.9,
                        "rationale": "agrees with the evidence",
                    }
                )
            elif mode == "invent":
                out.append(
                    {
                        "ref": fld["ref"],
                        "choice": "customers.shoe_size",
                        "confidence": 0.9,
                        "rationale": "made up",
                    }
                )
            elif mode == "disagree" and len(short) > 1:
                out.append(
                    {
                        "ref": fld["ref"],
                        "choice": short[1],
                        "confidence": 0.9,
                        "rationale": "prefers the second",
                    }
                )
        return json.dumps({"fields": out})

    return FakeChatModel(responder=respond)


def test_the_model_sees_no_sampled_value(tmp_path: Path, tables: Tables) -> None:
    v = make_variant(tables, 14, "sql", "dev", "mixed")
    model = _scripted("agree")
    discover(v, tmp_path, model=model)
    text = model.all_prompt_text()
    assert model.requests and "shortlist" in text
    secret: set[str] = set()
    for rows in tables.values():
        for r in rows:
            for k in (
                "customer_id",
                "name",
                "account_id",
                "txn_id",
                "counterparty_id",
                "counterparty_name",
                "description",
            ):
                if k in r:
                    secret.add(str(r[k]))
    leaked = sorted(s for s in secret if len(s) >= 5 and s in text)
    assert not leaked, leaked[:5]
    for o in v.scope:
        assert o in text or o.lower() in text.lower()


def test_sensitive_terms_in_names_are_tokenised(tmp_path: Path, tables: Tables) -> None:
    class Tok:
        def token(self, kind: str, raw: str) -> str:
            return f"{kind}_{hashlib.sha256(raw.encode()).hexdigest()[:6]}"

        def scrub(self, obj: Any) -> Any:
            return obj

    v = make_variant(tables, 15, "sql", "dev", "clean")
    term = v.scope[0][:4].lower()
    model = _scripted("agree")
    discover(v, tmp_path, model=model, sensitive_terms=[term], tokeniser=Tok())
    first = json.loads(model.requests[0].messages[1].content)
    assert term not in first["object"].lower() and first["object"].startswith("TERM_")


def test_the_leak_gate_blocks_a_raw_value_and_records_no_value() -> None:
    audit = MemoryAudit()
    g = LeakGate(audit, "run-1")
    g.learn(["CUST-0042", "Cleo Orsini"])
    g.check({"field": "customer_id", "masks": ["A{4}-9{4}"]})
    with pytest.raises(LeakBlocked):
        g.check({"note": "the value CUST-0042 looks unique"})
    with pytest.raises(LeakBlocked):
        g.check("write to cleo.orsini@example.test")
    blob = json.dumps([e for e in getattr(audit, "events", [])], default=str)
    assert "CUST-0042" not in blob and "example.test" not in blob


def test_the_model_cannot_invent_a_field_and_cannot_raise_confidence(
    tmp_path: Path, tables: Tables
) -> None:
    v = make_variant(tables, 16, "sql", "dev", "mixed")
    base = discover(v, tmp_path)
    inv = discover(v, tmp_path, model=_scripted("invent"))
    assert inv.llm["used"] and inv.llm["rejected"] > 0
    assert [(p.key, p.target, p.confidence) for p in inv.proposals] == [
        (p.key, p.target, p.confidence) for p in base.proposals
    ]
    agree = discover(v, tmp_path, model=_scripted("agree"))
    assert all(
        a.confidence <= b.confidence + 1e-9
        for a, b in zip(agree.proposals, base.proposals, strict=True)
    )
    dis = discover(v, tmp_path, model=_scripted("disagree"))
    moved = [p for p, b in zip(dis.proposals, base.proposals, strict=True) if p.target != b.target]
    assert all(p.needs_you and p.confidence <= 0.6 for p in moved)
    lowered = [
        p
        for p, b in zip(dis.proposals, base.proposals, strict=True)
        if p.llm and not p.llm["agrees"] and p.target
    ]
    assert lowered and all(p.needs_you for p in lowered)
    assert all(
        p.confidence <= b.confidence
        for p, b in zip(dis.proposals, base.proposals, strict=True)
        if p.target and p.target == b.target
    )


def test_a_stored_run_holds_no_sampled_value(tmp_path: Path, tables: Tables) -> None:
    v = make_variant(tables, 17, "sql", "dev", "clean")
    res = discover(v, tmp_path)
    blob = res.model_dump_json()
    secret = {
        str(r[k])
        for rows in tables.values()
        for r in rows
        for k in (
            "customer_id",
            "name",
            "account_id",
            "txn_id",
            "counterparty_id",
            "counterparty_name",
            "description",
        )
        if k in r
    }
    assert not [s for s in secret if len(s) >= 6 and s in blob]
    classes = {
        p.source_field: res.pii[p.object][p.source_field].data_class
        for p in res.proposals
        if p.target
    }
    nm = field_of(v, "customers", "name")[1]
    assert classes[nm] == "name" or res.pii[field_of(v, "customers", "name")[0]][nm].data_class in {
        "name",
        "unknown",
    }
    obj, nm = field_of(v, "customers", "name")
    assert (
        res.profiles[obj].columns[nm].top_values == [] and not res.profiles[obj].columns[nm].sketch
    )
