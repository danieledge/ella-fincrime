from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable
from typing import Any

import pytest
from ella_connector_sdk import (
    HTTP_WRITE_ATTEMPTS,
    AggregateRequest,
    EgressDenied,
    EnvFileSecretResolver,
    Filter,
    GetRequest,
    InvalidRequest,
    Metric,
    PrivilegeGate,
    ReadOnlyViolation,
    SearchRequest,
    UnknownDataset,
    WriteCapabilityDetected,
    check_connector,
    check_privilege_contract,
)
from ella_connector_search_index import (
    DslRejected,
    OutOfScope,
    SearchIndexConnector,
    check_index_expression,
    create_connector,
    introspect,
    pattern_within,
    validate_msearch_body,
    validate_search_body,
)
from ella_connector_search_index.demo import KEYS, bulk_ndjson, synthetic_indices
from ella_connector_search_index.scope import hit_in_scope
from ella_connector_search_index.testing import FakeCluster
from ella_domain import MemoryAudit
from ella_synth import World
from pydantic import ValidationError

SCOPE = ["alerts", "customers", "accounts", "transactions", "watchlist"]
URL = "https://search.example.test:9200"
CANARY = "canary-s3cr3t-4f9a1c"


def cfg(**kw: Any) -> dict[str, Any]:
    return {"base_url": URL, "indices": SCOPE, **kw}


@pytest.fixture(scope="module")
def synth(world: World) -> dict[str, dict[str, Any]]:
    return synthetic_indices(world.out_dir)


def make(
    synth: dict[str, dict[str, Any]],
    *,
    gate: PrivilegeGate | None = None,
    audit: MemoryAudit | None = None,
    cluster: FakeCluster | None = None,
    **kw: Any,
) -> tuple[SearchIndexConnector, FakeCluster, MemoryAudit]:
    audit = audit or MemoryAudit()
    cluster = cluster or FakeCluster(synth)
    c = create_connector(cfg(**kw), audit=audit, gate=gate, transport=cluster)
    return c, cluster, audit


# ---- contract ---------------------------------------------------------------------------


def test_contract_and_manifest(synth: dict[str, dict[str, Any]]) -> None:
    c, _, _ = make(synth)
    assert check_connector(c) == []
    m = c.manifest
    assert {r.host for r in m.egress} == {"search.example.test"}
    assert all(r.reason for r in m.egress if "POST" in r.methods)
    assert not any(r.id.startswith("pit_") for r in m.egress)  # side effect is off
    assert [e.id for e in m.side_effects] == ["pit"] and not m.side_effects[0].default_enabled


@pytest.mark.parametrize("product", ["opensearch", "elasticsearch"])
def test_product_is_detected(synth: dict[str, dict[str, Any]], product: str) -> None:
    cluster = FakeCluster(synth, product=product, security=False)
    gate = PrivilegeGate()
    with pytest.raises(WriteCapabilityDetected) as e:  # security off: cannot verify
        make(synth, cluster=cluster, gate=gate)
    assert "cannot verify" in e.value.findings[0]
    c, _, _ = make(synth, cluster=cluster, attest_read_only=True)
    assert c.status.state == "ok"
    assert c.describe("alerts").columns


# ---- typed verbs over the synthetic world -----------------------------------------------


def test_search_paginates_with_search_after_and_flags_truncation(
    synth: dict[str, dict[str, Any]],
) -> None:
    c, cluster, _ = make(synth, page_size=7)
    r = c.search(SearchRequest(dataset="transactions", order_by=["ts", "txn_id"], limit=25))
    assert len(r.rows) == 25 and r.truncated
    keys = [(x["ts"], x["txn_id"]) for x in r.rows]
    assert keys == sorted(keys)
    searches = [q for q in cluster.sent if q.url.endswith("/transactions/_search")]
    assert len(searches) >= 4 and any("search_after" in q.body for q in searches)
    assert all(q.body["timeout"] and q.body["size"] <= 8 for q in searches)


def test_filters_get_and_aggregate(synth: dict[str, dict[str, Any]]) -> None:
    c, _, _ = make(synth)
    acc = synth["transactions"]["docs"][0]["account_id"]
    r = c.search(
        SearchRequest(
            dataset="transactions",
            filters=[
                Filter(field="account_id", value=acc),
                Filter(field="direction", op="ne", value="credit"),
            ],
            order_by=["-ts"],
            limit=5,
        )
    )
    assert r.rows and all(x["account_id"] == acc and x["direction"] != "credit" for x in r.rows)
    cust = synth["customers"]["docs"][0]
    assert c.get(GetRequest(dataset="customers", key=cust["_id"])).rows[0]["name"] == cust["name"]
    assert c.get(GetRequest(dataset="customers", key="nope")).rows == []
    agg = c.aggregate(
        AggregateRequest(
            dataset="transactions",
            group_by=["direction"],
            metrics=[Metric(fn="count", alias="n"), Metric(fn="sum", field="amount", alias="t")],
            filters=[Filter(field="account_id", value=acc)],
        )
    )
    mine = [d for d in synth["transactions"]["docs"] if d["account_id"] == acc]
    want = Counter(d["direction"] for d in mine)
    assert {x["direction"]: x["n"] for x in agg.rows} == dict(want)
    assert sum(x["t"] for x in agg.rows) == pytest.approx(sum(d["amount"] for d in mine))


def test_text_fields_use_their_keyword_form_and_unknowns_are_refused(
    synth: dict[str, dict[str, Any]],
) -> None:
    c, cluster, _ = make(synth)
    name = synth["customers"]["docs"][0]["name"]
    assert c.search(
        SearchRequest(dataset="customers", filters=[Filter(field="name", value=name)])
    ).rows
    sent = [q.body for q in cluster.sent if q.url.endswith("/customers/_search")][-1]
    assert sent["query"]["bool"]["filter"] == [{"term": {"name.keyword": name}}]
    with pytest.raises(InvalidRequest):
        c.search(SearchRequest(dataset="customers", filters=[Filter(field='x" OR 1', value=1)]))
    with pytest.raises(InvalidRequest):
        c.search(SearchRequest(dataset="customers", fields=["nope"]))
    with pytest.raises(UnknownDataset):
        c.describe("secrets-index")
    with pytest.raises(UnknownDataset):
        c.search(SearchRequest(dataset="*"))


def test_describe_matches_the_mapping(synth: dict[str, dict[str, Any]]) -> None:
    c, _, _ = make(synth)
    d = c.describe("transactions")
    assert d.key == "_id"
    assert {col.name: col.type for col in d.columns}["amount"] == "double"


def test_triage_runs_over_the_search_index_connector(
    synth: dict[str, dict[str, Any]], world: World, tmp_path: Any
) -> None:
    """Demo path: alerts and transactions come through the search-index connector only."""
    from ella_audit import AuditLog
    from ella_llm import FakeChatModel
    from ella_orchestration import TriageConfig, run_triage
    from ella_tools import SqliteEvidenceLedger, ToolRuntime, build_triage_tools
    from ella_tools.catalogue import TRIAGE_TOOLS

    c, cluster, _ = make(synth)
    audit = AuditLog(tmp_path / "a.sqlite")
    rt = ToolRuntime(
        build_triage_tools(c, c),
        allow=set(TRIAGE_TOOLS),
        ledger=SqliteEvidenceLedger(tmp_path / "e.sqlite"),
        audit=audit,
    )
    got = {}
    for aid in world.alert_ids:
        out = run_triage(
            aid, f"r-{aid}", tools=rt, model=FakeChatModel(), audit=audit, config=TriageConfig()
        )
        got[aid] = out["recommendation"]["disposition"]
    want = {a: v["expected_disposition"] for a, v in world.labels.items()}
    assert got == want
    assert cluster.methods() == {"GET", "POST"}
    assert audit.verify().ok


# ---- validator --------------------------------------------------------------------------

GOOD: list[dict[str, Any]] = [
    {"query": {"match_all": {}}},
    {"query": {"bool": {"filter": [{"term": {"a": "x"}}, {"range": {"ts": {"gte": "2026"}}}]}}},
    {"query": {"terms": {"a": ["x", "y"]}}, "sort": [{"ts": "desc"}, "_id"], "size": 10},
    {
        "size": 0,
        "aggs": {"g": {"terms": {"field": "a", "size": 5}, "aggs": {"s": {"sum": {"field": "m"}}}}},
    },
    {"query": {"nested": {"path": "p", "query": {"term": {"p.a": 1}}}}},
]
BAD: list[tuple[dict[str, Any], str]] = [
    ({"query": {"script": {"script": {"source": "1"}}}}, "script"),
    ({"query": {"match_all": {}}, "script_fields": {"x": {"script": "1"}}}, "script_fields"),
    ({"runtime_mappings": {"r": {"type": "keyword", "script": "emit(1)"}}}, "runtime_mappings"),
    ({"query": {"bool": {"filter": [{"script": {"script": {"id": "stored"}}}]}}}, "script"),
    ({"query": {"function_score": {"query": {"match_all": {}}}}}, "not allowed"),
    ({"query": {"regexp": {"a": ".*"}}}, "not allowed"),
    ({"query": {"query_string": {"query": "a:/.*/"}}}, "not allowed"),
    ({"query": {"wildcard": {"a": "*x"}}}, "leading wildcard"),
    ({"query": {"terms": {"a": {"index": "other", "id": "1", "path": "p"}}}}, "lookup"),
    ({"query": {"more_like_this": {"like": [{"_index": "o", "_id": "1"}]}}}, "not allowed"),
    (
        {"query": {"match_all": {}}, "aggs": {"a": {"scripted_metric": {"map_script": "1"}}}},
        "scripted_metric",
    ),
    ({"aggs": {"a": {"terms": {"field": "x", "script": "1"}}}}, "script"),
    ({"aggs": {"a": {"terms": {"field": "x", "size": 99999}}}}, "cap"),
    ({"query": {"match_all": {}}, "sort": [{"_script": {"script": "1"}}]}, "_script"),
    ({"query": {"match_all": {}}, "size": 99999}, "window"),
    ({"query": {"match_all": {}}, "template": {"id": "t"}}, "template"),
    ({"query": {"match_all": {}}, "rescore": {}}, "rescore"),
    ({"query": {"match_all": {}}, "pit": {"id": "not-mine"}}, "pit"),
    ({"query": {"match_all": {}}, "scroll": "5m"}, "scroll"),
    ({"query": {"match_all": {}}, "unknown_key": 1}, "top-level"),
    ({"query": {"match_all": {}, "match_none": {}}}, "one key"),
    ("DELETE", "object"),  # type: ignore[dict-item]
]


@pytest.mark.parametrize("body", GOOD)
def test_valid_bodies_pass_and_are_tightened(body: dict[str, Any]) -> None:
    out = validate_search_body(body)
    assert out["timeout"] == "5s" and out["size"] <= 1001
    assert out is not body


@pytest.mark.parametrize(("body", "why"), BAD)
def test_dangerous_bodies_are_rejected(body: dict[str, Any], why: str) -> None:
    with pytest.raises(DslRejected) as e:
        validate_search_body(body)
    assert why in e.value.reason


def test_aggregation_limits() -> None:
    deep: dict[str, Any] = {"x": {"sum": {"field": "f"}}}
    for _ in range(5):
        deep = {"t": {"terms": {"field": "f"}, "aggs": deep}}
    with pytest.raises(DslRejected):
        validate_search_body({"aggs": deep})
    many = {f"a{i}": {"sum": {"field": "f"}} for i in range(25)}
    with pytest.raises(DslRejected):
        validate_search_body({"aggs": many})


def test_msearch_validation() -> None:
    ok = '{"index":"alerts"}\n{"query":{"match_all":{}}}\n'
    assert validate_msearch_body(ok, scope=SCOPE)[0][0] == "alerts"
    for bad in (
        '{"index":"secret"}\n{"query":{"match_all":{}}}\n',
        '{"index":"alerts"}\n{"script_fields":{"a":{"script":"1"}}}\n',
        '{"index":"alerts","routing":"x"}\n{"query":{"match_all":{}}}\n',
        '{"index":"alerts"}\n{"query":{"match_all":{}}}',
        '{"index":"alerts"}\n',
    ):
        with pytest.raises(ReadOnlyViolation):
            validate_msearch_body(bad, scope=SCOPE)


# ---- scope ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("expr", "ok"),
    [
        ("alerts-2026-*", True),
        ("alerts-2026-01", True),
        ("alerts-*", True),
        ("alerts*", False),
        ("*", False),
        ("_all", False),
        ("other", False),
        ("alerts-*,secret", False),
        ("-alerts-1", False),
        ("remote:alerts-1", False),
        ("<alerts-{now/d}>", False),
        ("alerts-%2e", False),
        ("alerts-1/../x", False),
        ("ALERTS-1", False),
        ("", False),
    ],
)
def test_scope_patterns(expr: str, ok: bool) -> None:
    assert pattern_within(expr, ["alerts-*"]) is ok
    if not ok:
        with pytest.raises(OutOfScope):
            check_index_expression(expr, ["alerts-*"])


def test_scope_config_refuses_broad_or_odd_patterns() -> None:
    for bad in (["*"], ["_all"], ["-x"], ["A*"], []):
        with pytest.raises(ValidationError):
            create_connector({"base_url": URL, "indices": bad}, audit=MemoryAudit())


def test_hits_are_checked_against_scope_including_data_stream_backing_indices() -> None:
    assert hit_in_scope("alerts-1", ["alerts-*"])
    assert hit_in_scope(".ds-alerts-eu-2026.06.01-000001", ["alerts-*"])
    assert hit_in_scope("alerts-000003", ["alerts"])
    assert not hit_in_scope("hr-records", ["alerts-*"])


# ---- privilege check --------------------------------------------------------------------


def test_opensearch_roles(synth: dict[str, dict[str, Any]]) -> None:
    c, _, _ = make(synth, cluster=FakeCluster(synth, roles=["readall"]))
    assert c.status.state == "ok"
    for roles in (["all_access"], ["readall", "mystery"]):
        with pytest.raises(WriteCapabilityDetected) as e:
            make(synth, cluster=FakeCluster(synth, roles=roles))
        assert e.value.finding.severity == "warn"
    # a definition the account can read, or the administrator supplies, settles it
    ro = {
        "cluster_permissions": ["cluster_composite_ops_ro"],
        "index_permissions": [
            {"index_patterns": ["alerts"], "allowed_actions": ["read", "indices:data/read/search"]}
        ],
    }
    rw = {"index_permissions": [{"index_patterns": ["alerts"], "allowed_actions": ["crud"]}]}
    make(synth, cluster=FakeCluster(synth, roles=["mine"], role_defs={"mine": ro}))
    with pytest.raises(WriteCapabilityDetected) as e:
        make(synth, cluster=FakeCluster(synth, roles=["mine"], role_defs={"mine": rw}))
    assert "role mine: permission crud" in e.value.findings
    make(synth, cluster=FakeCluster(synth, roles=["mine"]), role_definitions={"mine": ro})


def test_elasticsearch_has_privileges(synth: dict[str, dict[str, Any]]) -> None:
    held = {"cluster": ["manage"], "index": ["write", "delete"]}
    with pytest.raises(WriteCapabilityDetected) as e:
        make(synth, cluster=FakeCluster(synth, product="elasticsearch", privileges=held))
    assert "cluster privilege manage" in e.value.findings
    assert "index privilege write on alerts" in e.value.findings
    c, cluster, _ = make(synth, cluster=FakeCluster(synth, product="elasticsearch"))
    assert c.status.state == "ok"
    asked = [q for q in cluster.sent if q.url.endswith("_has_privileges")]
    assert asked and asked[0].method == "POST"


def test_privilege_contract_for_search_index(synth: dict[str, dict[str, Any]]) -> None:
    def build(privs: tuple[str, ...], gate: PrivilegeGate) -> SearchIndexConnector:
        held = {"index": [p.split()[2] for p in privs]}
        cluster = FakeCluster(synth, product="elasticsearch", privileges=held)
        return create_connector(cfg(), audit=MemoryAudit(), gate=gate, transport=cluster)

    check_privilege_contract(
        build,
        write_privileges=tuple(f"index privilege write on {s}" for s in SCOPE),
        extra_privilege="index privilege delete on alerts",
    )


def test_a_privilege_check_never_sends_anything_that_mutates(
    synth: dict[str, dict[str, Any]],
) -> None:
    for product in ("opensearch", "elasticsearch"):
        _, cluster, _ = make(synth, cluster=FakeCluster(synth, product=product, security=True))
        assert cluster.methods() <= {"GET", "POST"}
        posts = {q.url.rsplit("/", 1)[-1] for q in cluster.sent if q.method == "POST"}
        assert posts <= {"_has_privileges", "_search"}


# ---- request layer: the write battery ---------------------------------------------------


@pytest.fixture
def acknowledged(
    synth: dict[str, dict[str, Any]],
) -> tuple[SearchIndexConnector, FakeCluster, MemoryAudit]:
    audit = MemoryAudit()
    cluster = FakeCluster(synth, roles=["all_access"])
    gate = PrivilegeGate(audit=audit)
    with pytest.raises(WriteCapabilityDetected) as e:
        make(synth, gate=gate, audit=audit, cluster=cluster)
    gate.acknowledge(e.value.finding, actor="root", roles={"admin"}, reason="test cluster")
    c, _, _ = make(synth, gate=gate, audit=audit, cluster=cluster)
    cluster.sent.clear()
    return c, cluster, audit


def test_write_endpoints_never_reach_the_wire(
    acknowledged: tuple[SearchIndexConnector, FakeCluster, MemoryAudit],
) -> None:
    c, cluster, audit = acknowledged
    assert c.status.state == "acknowledged" and "acknowledged by root" in c.status.banner
    http = c._ops._http
    attempts = [
        *HTTP_WRITE_ATTEMPTS,
        ("POST", "/alerts/_doc/1"),
        ("POST", "/alerts/_bulk"),
        ("POST", "/_security/user/_has_privileges_x"),
        ("POST", "/_search/scroll"),
        ("POST", "/_search/template"),
        ("POST", "/_scripts/x"),
        ("POST", "/_snapshot/r/s/_restore"),
        ("POST", "/_plugins/_sql"),
        ("POST", "/_async_search"),
        ("POST", "/alerts/_search%2f..%2f_bulk"),
        ("POST", "/alerts/_update/1"),
        ("POST", "/_cluster/settings"),
        ("GET", "/_nodes"),
        ("GET", "/alerts/_search/../../_bulk"),
        ("DELETE", "/_search/scroll"),
        ("DELETE", "/_pit"),
    ]
    for method, path in attempts:
        before = len(audit.events)
        with pytest.raises(EgressDenied):
            http._send(method, path, {}, {"x": 1})
        assert audit.events[-1][0] == "egress.denied" and len(audit.events) > before
    assert cluster.sent == []


def test_method_override_is_refused(
    acknowledged: tuple[SearchIndexConnector, FakeCluster, MemoryAudit],
) -> None:
    c, cluster, _ = acknowledged
    with pytest.raises(EgressDenied):
        c._ops._http._send("POST", "/alerts/_search", {"X-HTTP-Method-Override": "DELETE"}, {})
    with pytest.raises(EgressDenied):
        c._ops._http._send("POST", "/alerts/_search?_method=DELETE", {}, {})
    assert cluster.sent == []


@pytest.mark.parametrize(("body", "why"), BAD[:-1])
def test_dsl_battery_stops_at_the_last_moment_before_the_wire(
    acknowledged: tuple[SearchIndexConnector, FakeCluster, MemoryAudit],
    body: dict[str, Any],
    why: str,
) -> None:
    c, cluster, _ = acknowledged
    with pytest.raises(ReadOnlyViolation):
        c._ops.search("alerts", body)
    assert cluster.sent == []


def test_index_scope_is_enforced_at_the_wire_too(
    acknowledged: tuple[SearchIndexConnector, FakeCluster, MemoryAudit],
) -> None:
    c, cluster, _ = acknowledged
    for idx in ("hr-records", "*", "_all", "alerts,hr", "..", "alerts/../x"):
        with pytest.raises(ReadOnlyViolation):
            c._ops.search(idx, {"query": {"match_all": {}}})
    assert cluster.sent == []


def test_typed_requests_cannot_inject_dsl(
    acknowledged: tuple[SearchIndexConnector, FakeCluster, MemoryAudit],
) -> None:
    c, cluster, _ = acknowledged
    nasty = {"script": {"source": "ctx._source.x=1"}}
    r = c.search(
        SearchRequest(dataset="alerts", filters=[Filter(field="alert_id", value=str(nasty))])
    )
    assert r.rows == []
    body = [q.body for q in cluster.sent if q.url.endswith("/alerts/_search")][-1]
    assert "script" not in str(body["query"]["bool"]["filter"][0]["term"].keys())
    assert cluster.methods() <= {"POST", "GET"}


# ---- point in time (declared side effect) -----------------------------------------------


def test_pit_is_off_by_default_and_gated_when_on(synth: dict[str, dict[str, Any]]) -> None:
    c, cluster, _ = make(synth)
    with pytest.raises(InvalidRequest):
        c._ops.open_pit("alerts")
    with pytest.raises(EgressDenied):
        c._ops._http._send("POST", "/alerts/_search/point_in_time", {}, {})
    assert not any("point_in_time" in q.url for q in cluster.sent)

    c, cluster, _ = make(synth, side_effects_enabled=["pit"])
    assert any(r.id == "pit_open_os" for r in c.manifest.egress)
    pid = c._ops.open_pit("alerts")
    assert c._ops.search_in_pit({"query": {"match_all": {}}, "pit": {"id": pid}})["hits"]
    with pytest.raises(DslRejected):
        c._ops.search_in_pit({"query": {"match_all": {}}, "pit": {"id": "found-in-data"}})
    with pytest.raises(InvalidRequest):
        c._ops.open_pit("alerts", keep_alive="1h")
    assert "DELETE" not in cluster.methods()


def test_count_and_msearch_are_reads(synth: dict[str, dict[str, Any]]) -> None:
    c, _, _ = make(synth)
    with pytest.raises(EgressDenied):
        c._ops.count("alerts", {"script": {"source": "1"}})
    with pytest.raises(EgressDenied):
        c._ops.msearch([("alerts", {"script_fields": {"a": {"script": "1"}}})])


# ---- introspection ----------------------------------------------------------------------


def test_introspection_is_shaped_for_the_profiler(synth: dict[str, dict[str, Any]]) -> None:
    c, cluster, _ = make(synth)
    schema = introspect(c)
    assert schema.cluster.product == "opensearch" and schema.scope == SCOPE
    tx = next(i for i in schema.indices if i.name == "transactions")
    assert tx.doc_count == len(synth["transactions"]["docs"]) and tx.kind == "index"
    amount = next(f for f in tx.fields if f.path == "amount")
    assert amount.type == "double" and amount.aggregatable and amount.searchable
    cust = next(i for i in schema.indices if i.name == "customers")
    name = next(f for f in cust.fields if f.path == "name")
    assert name.type == "text" and [(s.name, s.type) for s in name.subfields] == [
        ("keyword", "keyword")
    ]
    assert schema.model_dump_json()  # serialisable as is
    # metadata only: every POST that was sent is a privilege check or a search
    assert {q.url.rsplit("/", 1)[-1] for q in cluster.sent if q.method == "POST"} <= {
        "_search",
        "_has_privileges",
    }
    assert all(q.method == "GET" for q in cluster.sent[-30:] if "_search" not in q.url)


# ---- secrets ----------------------------------------------------------------------------


def test_secret_never_appears_in_errors_logs_or_audit(
    synth: dict[str, dict[str, Any]], caplog: pytest.LogCaptureFixture
) -> None:
    from ella_connector_sdk import HttpRequest, HttpResponse

    resolver = EnvFileSecretResolver({"ES_PW": CANARY, "ES_TOKEN": CANARY + "-t"})
    audit = MemoryAudit()
    seen: list[str] = []
    texts: list[str] = []

    def unauthorised(req: HttpRequest) -> HttpResponse:
        seen.append(req.headers.get("Authorization", ""))
        texts.append(repr(req))
        return HttpResponse(401, {"error": "unauthorized"})

    caplog.set_level(logging.DEBUG)
    for auth in (
        {"mode": "basic", "username": "u", "password_ref": "env://ES_PW"},
        {"mode": "bearer", "token_ref": "env://ES_TOKEN"},
        {"mode": "es_api_key", "token_ref": "env://ES_TOKEN"},
    ):
        with pytest.raises(Exception) as e:
            create_connector(cfg(auth=auth), audit=audit, resolver=resolver, transport=unauthorised)
        texts += [str(e.value), repr(e.value)]
    assert any(seen) and all(CANARY not in t for t in texts)
    # the secret did go on the wire as a header, and nowhere else
    assert all(CANARY not in m for m in caplog.messages)
    assert CANARY not in repr(audit.events)

    # a literal in a reference field is refused without being echoed
    with pytest.raises(ValidationError) as ve:
        create_connector(
            cfg(auth={"mode": "basic", "username": "u", "password_ref": CANARY}), audit=audit
        )
    assert CANARY not in str(ve.value) and CANARY not in repr(ve.value)
    with pytest.raises(Exception, match="not set") as se:
        create_connector(
            cfg(auth={"mode": "bearer", "token_ref": "env://MISSING_VAR"}),
            audit=audit,
            resolver=resolver,
        )
    assert CANARY not in str(se.value)


def test_config_refuses_plain_http_and_embedded_credentials() -> None:
    for bad in ("http://h:9200", f"https://u:{CANARY}@h:9200", "ftp://h", "https://h?x=1"):
        with pytest.raises(ValidationError) as e:
            create_connector({"base_url": bad, "indices": ["a"]}, audit=MemoryAudit())
        assert CANARY not in str(e.value)


def test_bulk_ndjson_is_data_only(synth: dict[str, dict[str, Any]]) -> None:
    text = bulk_ndjson("alerts", synth["alerts"])
    lines = text.splitlines()
    assert len(lines) == 2 * len(synth["alerts"]["docs"]) and set(KEYS) == set(synth)
    assert lines[0].startswith('{"index"')


def test_every_verb_fails_closed_while_blocked(synth: dict[str, dict[str, Any]]) -> None:
    audit = MemoryAudit()
    cluster = FakeCluster(synth, roles=["readall"])
    gate = PrivilegeGate(audit=audit)
    c, _, _ = make(synth, cluster=cluster, gate=gate, audit=audit)
    cluster.roles = ["all_access"]  # the account gained rights after connect
    with pytest.raises(WriteCapabilityDetected):
        c.recheck()
    calls: list[Callable[[], Any]] = [
        lambda: c.describe("alerts"),
        lambda: c.search(SearchRequest(dataset="alerts")),
        lambda: c.get(GetRequest(dataset="alerts", key="x")),
        lambda: c.aggregate(
            AggregateRequest(dataset="alerts", metrics=[Metric(fn="count", alias="n")])
        ),
    ]
    for call in calls:
        with pytest.raises(WriteCapabilityDetected):
            call()
    assert c.status.state == "blocked"


def test_own_index_role_matters_only_if_the_users_index_is_in_scope(
    synth: dict[str, dict[str, Any]],
) -> None:
    class Own(FakeCluster):
        def _route(self, method: str, path: str, query: str, body: Any) -> Any:
            if path == "/_plugins/_security/api/account":
                from ella_connector_sdk import HttpResponse

                return HttpResponse(
                    200,
                    {
                        "user_name": "ella_ro",
                        "roles": ["readall", "own_index"],
                        "backend_roles": [],
                    },
                )
            return super()._route(method, path, query, body)

    c, _, _ = make(synth, cluster=Own(synth))
    assert c.status.state == "ok"
    with pytest.raises(WriteCapabilityDetected) as e:
        create_connector(
            cfg(indices=["ella_ro", *SCOPE]), audit=MemoryAudit(), transport=Own(synth)
        )
    assert "own_index" in e.value.findings[0]
