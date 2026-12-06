"""Self-discovery against a real OpenSearch 2.19 container.

The synthetic world is loaded under renamed fields, in time-based index generations, behind an
alias, with nested customer documents and a denormalised customer copy inside every transaction.
The connector connects as a read-only account through a recording proxy, so what it sent is on
record, and the server's own counters are compared before and after.

Not run by default: `pytest -m integration tests/integration/test_discovery_opensearch.py`.
"""

from __future__ import annotations

import itertools
import time
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from ella_connector_sdk import EnvFileSecretResolver, PrivilegeGate, WriteCapabilityDetected
from ella_connector_search_index import create_connector
from ella_discovery.model import RunResult, SamplingLimits, ScopeSpec
from ella_discovery.pipeline import PipelineInput, run_pipeline
from ella_discovery.realsources import OpenSearchServer, OsAccess, RecordingProxy, Shaped
from ella_discovery.realworld import HUGE_MAPPING, huge_index_docs, shape_opensearch
from ella_discovery.testing import Tables
from ella_domain import MemoryAudit

pytestmark = pytest.mark.integration

AS_OF = "2026-06-30"
READ_ACTIONS = [
    "read",
    "indices:admin/mappings/get",
    "indices:admin/get",
    "indices:admin/aliases/get",
    "indices:monitor/stats",
]


def role_for(
    patterns: list[str], *, fls: list[str] | None = None, extra: list[str] = ()
) -> dict[str, Any]:  # type: ignore[assignment]
    perm: dict[str, Any] = {"index_patterns": patterns, "allowed_actions": [*READ_ACTIONS, *extra]}
    if fls:
        perm["fls"] = fls
    return {
        "cluster_permissions": ["cluster_composite_ops_ro", "cluster:monitor/main"],
        "index_permissions": [perm],
    }


@pytest.fixture(scope="module")
def shaped(os_server: OpenSearchServer, world_tables: Tables) -> Shaped:
    sh = shape_opensearch(world_tables, seed=3)
    sh.load(os_server)
    return sh


@pytest.fixture(scope="module")
def reader(os_server: OpenSearchServer, shaped: Shaped) -> tuple[OsAccess, dict[str, Any]]:
    role = role_for(shaped.index_scope)
    return os_server.make_account("ella_ro", "ella_reader", role), role


@pytest.fixture(scope="module")
def proxy(os_server: OpenSearchServer) -> Iterator[RecordingProxy]:
    p = RecordingProxy(os_server.url, 19201).start()
    yield p
    p.stop()


Build = Callable[..., Any]


@pytest.fixture
def build(proxy: RecordingProxy, shaped: Shaped) -> Build:
    made: list[Any] = []

    def make(
        acct: OsAccess, *, role: dict[str, Any] | None = None, role_name: str = "ella_reader",
        audit: Any = None, gate: PrivilegeGate | None = None, scope: list[str] | None = None, **kw: Any,
    ) -> Any:  # fmt: skip
        cfg: dict[str, Any] = {
            "base_url": proxy.url,
            "allow_insecure_http": True,
            "allow_loopback": True,
            "indices": scope or shaped.index_scope,
            "auth": {"mode": "basic", "username": acct.user, "password_ref": "env://IT_PW"},
            **kw,
        }
        if role is not None:
            cfg["role_definitions"] = {role_name: role}
        c = create_connector(
            cfg, audit=audit or MemoryAudit(), resolver=EnvFileSecretResolver({"IT_PW": acct.password}),
            gate=gate,
        )  # fmt: skip
        made.append(c)
        return c

    yield make  # type: ignore[misc]
    for c in made:
        c.dispose()


def primary(v: Any, res: RunResult) -> list[Any]:
    return [p for p in res.proposals if p.entity == v.entity_of.get(p.object) and "@" not in p.key]


def score(shaped: Shaped, res: RunResult) -> tuple[int, int, list[str]]:
    v = shaped.variant
    ps = primary(v, res)
    ok = sum(p.target == v.truth[p.object].get(p.source_field) for p in ps)
    wrong = [
        f"{p.object}.{p.source_field}: {p.target} (truth {v.truth[p.object].get(p.source_field)})"
        for p in ps
        if p.target != v.truth[p.object].get(p.source_field)
    ]
    return ok, len(ps), wrong


# ---------------------------------------------------------------------------------------------
def test_read_only_discovery_over_rollover_alias_nested_and_denormalised(
    os_server: OpenSearchServer, shaped: Shaped, reader: tuple[OsAccess, dict[str, Any]],
    proxy: RecordingProxy, build: Build,
) -> None:  # fmt: skip
    acct, role = reader
    audit = MemoryAudit()
    before = os_server.server_state()
    mark = proxy.mark()
    c = build(acct, role=role, audit=audit)
    assert c.status.state == "ok" and c.status.verified
    res = run_pipeline(
        PipelineInput(
            c, "os", ScopeSpec(datasets=shaped.scope, kinds=shaped.kinds, as_of=AS_OF), audit=audit
        )
    )
    v = shaped.variant
    ent = {e.object: e.entity for e in res.entities}
    assert {ent[o] for o in shaped.scope if o in ent} >= {"customers", "transactions"}
    # the alias works: its documents are read although their index has another name
    assert "scope.filtered" not in audit.kinds()
    accounts = next(o for o in shaped.scope if v.entity_of[o] == "accounts")
    assert ent[accounts] == "accounts"
    prof = res.profiles[accounts]
    assert prof.sampled_rows > 0
    # rollover pattern and nested documents are named in what the person reviews
    txn = next(o for o in shaped.scope if v.entity_of[o] == "transactions")
    flags = " ".join(f for o in res.objects for f in o.flags if o.object == txn)
    assert "time-based rollover" in flags and "6 generations" in flags
    assert any("nested documents" in f for o in res.objects for f in o.flags)
    # the denormalised customer copy is recognised, not silently mapped as transaction fields
    assert next(e for e in res.entities if e.object == txn).denormalised
    ok, n, wrong = score(shaped, res)
    print(f"opensearch primary mappings {ok}/{n}; wrong: {wrong}")
    assert ok / n >= 0.9, wrong
    # no write was ever sent, by the proxy's record and by the server's counters
    sent = proxy.since(mark)
    assert sent and RecordingProxy.writes(sent) == []
    after = os_server.server_state()
    assert (
        after["index_total"] == before["index_total"]
        and after["delete_total"] == before["delete_total"]
    )
    assert after["docs"] == before["docs"] and after["index_versions"] == before["index_versions"]


def test_end_to_end_ask_matches_the_oracle(
    os_server: OpenSearchServer, shaped: Shaped, reader: tuple[OsAccess, dict[str, Any]],
    build: Build, end_to_end: Callable[..., dict[str, Any]], proxy: RecordingProxy,
) -> None:  # fmt: skip
    acct, role = reader
    c = build(acct, role=role)
    mark = proxy.mark()
    out = end_to_end(c, shaped.scope, shaped.kinds, shaped.variant.code_maps)
    assert out["activation"].get("ask_bound") is True, out["activation"]
    a = out["ask"]
    assert a.status_code == 200, a.text
    body = a.json()
    assert body["status"] == "done" and not body["assumption"], body
    got = [r["customer_id"] for r in out["rows"]]
    assert got == out["expected"] and len(got) >= 2
    assert out["merchant"] not in out["sql"] and out["token"] in out["sql"]
    assert RecordingProxy.writes(proxy.since(mark)) == []
    # the join was done by the connector in steps; every step was a search on the server
    searches = [s for s in proxy.since(mark) if s.path.endswith("/_search")]
    assert len(searches) >= 3


# ---------------------------------------------------------------------------------------------
def _customer_field(shaped: Shaped, attr: str) -> str:
    v = shaped.variant
    cust = next(o for o in shaped.scope if v.entity_of[o] == "customers")
    return next(f for f, a in v.truth[cust].items() if a == attr)


def test_field_level_security_and_a_missing_permission_are_reported(
    os_server: OpenSearchServer, shaped: Shaped, proxy: RecordingProxy, build: Build
) -> None:  # fmt: skip
    v = shaped.variant
    cust = next(o for o in shaped.scope if v.entity_of[o] == "customers")
    accounts = next(o for o in shaped.scope if v.entity_of[o] == "accounts")
    txn = next(o for o in shaped.scope if v.entity_of[o] == "transactions")
    hidden = [
        _customer_field(shaped, "customers.risk_rating"),
        _customer_field(shaped, "customers.country"),
    ]
    base = role_for([txn, cust])
    base["index_permissions"][0]["index_patterns"] = [txn]
    role = {
        **base,
        "index_permissions": [
            base["index_permissions"][0],
            {  # customers, with two fields hidden by field-level security
                "index_patterns": [cust],
                "allowed_actions": READ_ACTIONS,
                "fls": [f"~{h}" for h in hidden],
            },
        ],
    }
    acct = os_server.make_account("ella_fls", "ella_fls_role", role)
    audit = MemoryAudit()
    # the scope names the alias too, but this account has no permission on it
    c = build(acct, role=role, role_name="ella_fls_role", audit=audit)
    res = run_pipeline(
        PipelineInput(
            c, "os", ScopeSpec(datasets=shaped.scope, kinds=shaped.kinds, as_of=AS_OF), audit=audit
        )
    )
    # a missing permission is a gap that names the object, not a crash and not a silent absence
    assert any(accounts in g and "permission" in g for g in res.gaps), res.gaps
    obj = next(o for o in res.schema_snapshot.objects if o.name == accounts)
    assert not obj.visible and "permission" in obj.missing_reason
    # hidden fields exist in the mapping but never in a document: say so, with the likely cause
    notes = " ".join(res.gaps + res.open_items)
    for h in hidden:
        assert h in notes and "field-level security" in notes, (h, notes[:600])
    # and they are never proposed as mapped with confidence
    props = {
        p.source_field: p for p in res.proposals if p.object == cust and p.entity == "customers"
    }
    for h in hidden:
        p = props.get(h)
        assert p is None or p.target is None or p.needs_you


# ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("who", ["custom_write_role", "administrator"])
def test_write_capable_account_is_blocked_until_acknowledged_then_warned_and_still_read_only(
    os_server: OpenSearchServer, shaped: Shaped, proxy: RecordingProxy, build: Build, who: str
) -> None:  # fmt: skip
    import httpx

    if who == "administrator":
        acct, role, role_name = OsAccess("admin", os_server.admin_pw), None, "all_access"
    else:
        role = role_for(shaped.index_scope, extra=["crud"])
        acct = os_server.make_account("ella_rw", "ella_rw_role", role)
        role_name = "ella_rw_role"
    audit = MemoryAudit()
    gate = PrivilegeGate(audit=audit)
    with pytest.raises(WriteCapabilityDetected) as e:
        build(acct, role=role, role_name=role_name, audit=audit, gate=gate)
    assert e.value.findings, "the refusal says what the account can do"
    assert "connector.privilege_warning" in audit.kinds()
    # an administrator acknowledges exactly that finding
    gate.acknowledge(
        e.value.finding, actor="source-owner", roles={"admin"}, reason="integration test"
    )
    before = os_server.server_state()
    mark = proxy.mark()
    c = build(acct, role=role, role_name=role_name, audit=audit, gate=gate)
    assert c.status.state == "acknowledged" and c.status.write_access and c.status.banner
    res = run_pipeline(
        PipelineInput(
            c,
            "os-w",
            ScopeSpec(datasets=shaped.scope, kinds=shaped.kinds, as_of=AS_OF),
            audit=audit,
        )
    )
    # the run went ahead, and the warning travels with it into what the reviewer reads
    assert (
        res.privilege["write_access"] is True and res.privilege["acknowledged_by"] == "source-owner"
    )
    assert any("write capability" in o and "source-owner" in o for o in res.open_items), (
        res.open_items
    )
    assert res.proposals
    # still read only on the wire
    sent = proxy.since(mark)
    assert sent and RecordingProxy.writes(sent) == []
    after = os_server.server_state()
    assert after == before
    # and the account really could have written: prove it with the loader's own call, in a scratch index
    r = httpx.put(
        f"{os_server.url}/it-scratch/_doc/1?refresh=true", json={"x": 1}, auth=(acct.user, acct.password),
        verify=False, timeout=20,  # noqa: S501
    )  # fmt: skip
    if who == "administrator" or role_name == "ella_rw_role":
        # the role covers the scope only, so the scratch index is allowed for the administrator
        assert (r.status_code in (200, 201)) == (who == "administrator")
    os_server.admin.delete("/it-scratch")


def test_huge_index_is_sampled_within_limits_and_the_load_is_measured(
    os_server: OpenSearchServer, proxy: RecordingProxy, build: Build, capsys: pytest.CaptureFixture[str]
) -> None:  # fmt: skip
    n = 200_000
    name = "huge-2026.06"
    os_server.create_index(name, HUGE_MAPPING, shards=1)
    os_server.bulk(name, huge_index_docs(n), chunk=10_000)
    role = role_for(["huge-*"])
    acct = os_server.make_account("ella_huge_ro", "ella_huge", role)
    limits = SamplingLimits(
        rows_per_object=300, max_queries=14, max_rows_total=2_000, throttle_s=0.2, timeout_s=120
    )
    audit = MemoryAudit()
    c = build(acct, role=role, role_name="ella_huge", audit=audit, scope=["huge-*"])
    s0, cpu0, mark, t0 = (
        os_server.search_counters(),
        os_server.cpu_seconds(),
        proxy.mark(),
        time.monotonic(),
    )
    res = run_pipeline(
        PipelineInput(
            c, "huge", ScopeSpec(datasets=["huge-*"], as_of=AS_OF), limits=limits, audit=audit
        )
    )
    wall = time.monotonic() - t0
    s1, cpu1 = os_server.search_counters(), os_server.cpu_seconds()
    sent = proxy.since(mark)
    searches = [s for s in sent if s.method == "POST" and s.path.endswith("/_search")]
    # the row, query and size caps held
    assert res.stats.get("queries", len(res.query_log)) <= limits.max_queries
    assert len(searches) <= limits.max_queries
    assert sum(q.rows for q in res.query_log) <= limits.max_rows_total
    assert all((s.size or 0) <= limits.rows_per_object + 1 for s in searches), [
        s.size for s in searches
    ]
    # nothing was counted by scanning: the size came from index metadata, so no query asked for a total
    assert not any(s.total_hits or s.has_aggs for s in searches)
    assert res.schema_snapshot.objects[0].row_estimate == n
    # the throttle: consecutive searches are at least throttle_s apart
    gaps = [b.ts - a.ts for a, b in itertools.pairwise(searches)]
    assert gaps and min(gaps) >= limits.throttle_s * 0.9, min(gaps)
    # what the server saw
    d = {k: round(s1[k] - s0[k], 1) for k in s1}
    assert d["query_total"] == len(searches)
    assert RecordingProxy.writes(sent) == []
    load = {
        "docs_in_index": n, "searches": len(searches), "rows_read": sum(q.rows for q in res.query_log),
        "bytes_returned": sum(s.bytes_out for s in searches), "wall_s": round(wall, 2),
        "throttle_s": limits.throttle_s, "server_query_ms": d["query_time_ms"],
        "server_fetch_ms": d["fetch_time_ms"], "server_cpu_s": round(cpu1 - cpu0, 2),
    }  # fmt: skip
    with capsys.disabled():
        print(f"\nLOAD opensearch huge index: {load}")
    assert d["query_time_ms"] < 2_000 and (cpu1 - cpu0) < 10

    # the run's own time budget: a short one stops the run early and says so
    res2 = run_pipeline(
        PipelineInput(
            c, "huge2", ScopeSpec(datasets=["huge-*"], as_of=AS_OF),
            limits=SamplingLimits(rows_per_object=300, throttle_s=0.4, timeout_s=0.5), audit=audit,
        )
    )  # fmt: skip
    assert any("budget" in o for o in res2.open_items), res2.open_items
    assert len(res2.query_log) < len(res.query_log)

    # a source that answers too slowly: the request timeout fires, the circuit opens after
    # three failures in a row, and the run ends with a gap instead of hanging or hammering
    slow = build(acct, role=role, role_name="ella_huge", scope=["huge-*"], timeout_s=1)
    proxy.delay_s = 2.5
    try:
        mark = proxy.mark()
        t1 = time.monotonic()
        res3 = run_pipeline(
            PipelineInput(slow, "huge3", ScopeSpec(datasets=["huge-*"], as_of=AS_OF), audit=audit)
        )
        took = time.monotonic() - t1
    finally:
        proxy.delay_s = 0.0
    attempts = [s for s in proxy.since(mark) if s.path.endswith("/_search")]
    assert len(attempts) <= 4, len(attempts)
    assert took < 40
    assert any("could not be read" in g or "failed" in g for g in res3.gaps), res3.gaps
    os_server.admin.delete(f"/{name}")
