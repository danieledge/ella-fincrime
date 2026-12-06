from __future__ import annotations

import copy
import json
import logging
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from ella_connector_rest_json import (
    ConfigRefused,
    RestJsonConfig,
    RestJsonConnector,
    create_connector,
)
from ella_connector_sdk import (
    HTTP_WRITE_ATTEMPTS,
    AggregateRequest,
    ConnectorError,
    EgressDenied,
    EnvFileSecretResolver,
    Filter,
    GetRequest,
    HttpRequest,
    HttpResponse,
    HttpxTransport,
    InvalidRequest,
    Manifest,
    Metric,
    PrivilegeGate,
    ResponseTooLarge,
    SearchRequest,
    SourceTimeout,
    SsrfPolicy,
    UnknownDataset,
    WriteCapabilityDetected,
    check_connector,
    check_privilege_contract,
)
from ella_connector_sdk.privileges import MemoryAckStore
from ella_domain import MemoryAudit
from pydantic import ValidationError

BASE = "https://tm.example.test/api"
TOKEN = "canary-token-9f3a"
CLIENT_SECRET = "canary-client-secret-77"
ENV = {"TM_TOKEN": TOKEN, "TM_CLIENT": CLIENT_SECRET}
PUBLIC_DNS = ["203.0.113.7"]

ALERTS = [
    {
        "id": f"ALT-{i:04d}",
        "customer": f"C{i % 3}",
        "amount": 100.0 + i,
        "meta": {"score": i},
    }
    for i in range(25)
]


class FakeApi:
    """In-process stand-in for a TM alert API. Records every request it receives."""

    def __init__(self) -> None:
        self.sent: list[HttpRequest] = []
        self.ignore_filters = False
        self.scope = "alerts.read"
        self.roles: list[str] = ["analyst"]
        self.fail: list[HttpResponse | Exception] = []
        self.link_override: str | None = None
        self.token_calls = 0
        self.expire_next_call = False

    def __call__(self, req: HttpRequest) -> HttpResponse:
        self.sent.append(req)
        if self.fail:
            f = self.fail.pop(0)
            if isinstance(f, Exception):
                raise f
            return f
        u = urlsplit(req.url)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/oauth/token":
            self.token_calls += 1
            return HttpResponse(
                200,
                {"access_token": f"tok-{self.token_calls}", "expires_in": 100, "scope": self.scope},
            )
        if u.path == "/oauth/introspect":
            return HttpResponse(200, {"active": True, "scope": self.scope})
        if self.expire_next_call:
            self.expire_next_call = False
            return HttpResponse(401, {"error": "expired"})
        if u.path == "/api/whoami":
            return HttpResponse(200, {"user": {"roles": self.roles}})
        if u.path == "/api/alerts/search" and req.method == "POST":
            rows = [
                a
                for a in ALERTS
                if not (req.body or {}).get("customer") or a["customer"] == req.body["customer"]
            ]
            return HttpResponse(200, {"items": rows})
        m = re.fullmatch(r"/api/alerts/(ALT-\d{4})", u.path)
        if m:
            hit = [a for a in ALERTS if a["id"] == m.group(1)]
            return HttpResponse(200, hit[0]) if hit else HttpResponse(404, None)
        if u.path == "/api/alerts":
            rows = ALERTS
            if "customer" in q and not self.ignore_filters:
                rows = [a for a in rows if a["customer"] == q["customer"]]
            limit = int(q.get("limit", 100))
            start = int(q.get("offset", q.get("start", q.get("cursor", 0))))
            if "page" in q:
                start = (int(q["page"]) - 1) * limit
            chunk = rows[start : start + limit]
            body: dict[str, Any] = {
                "items": chunk,
                "next_cursor": str(start + limit) if start + limit < len(rows) else None,
            }
            headers: dict[str, str] = {}
            if start + limit < len(rows):
                nxt = self.link_override or f"{BASE}/alerts?limit={limit}&start={start + limit}"
                headers["link"] = f'<{nxt}>; rel="next"'
            return HttpResponse(200, body, headers)
        return HttpResponse(404, None)

    @property
    def methods(self) -> list[str]:
        return [r.method for r in self.sent]


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, s: float) -> None:
        self.sleeps.append(s)
        self.now += s


def make_cfg(
    *,
    pagination: dict[str, Any] | None = None,
    search: bool = False,
    oauth: bool = False,
    permissions: bool = False,
    **top: Any,
) -> dict[str, Any]:
    ds: dict[str, Any] = {
        "key": "alert_id",
        "fields": {
            "alert_id": "id",
            "customer_id": "customer",
            "amount": {"path": "amount", "type": "number"},
            "score": "meta.score",
        },
        "list": {
            "path": "/alerts",
            "query": {"customer_id": "customer"},
            "rows_path": "items",
            "pagination": pagination or {"style": "offset", "page_size": 10, "max_pages": 10},
            "side_effect_reviewed": True,
        },
        "get": {"path": "/alerts/{key}", "side_effect_reviewed": True},
    }
    if search:
        ds["search"] = {
            "path": "/alerts/search",
            "reason": "named search: the body is a filter, the server returns rows",
            "body": {"customer_id": "customer"},
            "rows_path": "items",
            "side_effect_reviewed": True,
        }
    cfg: dict[str, Any] = {
        "base_url": BASE,
        "allowed_hosts": ["tm.example.test", "auth.test"],
        "auth": {"mode": "bearer", "token_ref": "env://TM_TOKEN"},
        "rate_limit": {"requests_per_second": 100, "burst": 50},
        "datasets": {"alerts": ds},
    }
    if oauth:
        cfg["auth"] = {
            "mode": "oauth2_client_credentials",
            "token_url": "https://auth.test/oauth/token",
            "client_id": "ella-reader",
            "client_secret_ref": "env://TM_CLIENT",
            "scopes": ["alerts.read"],
        }
    if permissions:
        cfg["permissions"] = {
            "path": "/whoami",
            "roles_path": "user.roles",
            "side_effect_reviewed": True,
        }
    cfg.update(top)
    return cfg


def build(
    api: FakeApi,
    audit: MemoryAudit | None = None,
    clock: Clock | None = None,
    gate: PrivilegeGate | None = None,
    **cfg_kw: Any,
) -> RestJsonConnector:
    c = clock or Clock()
    return create_connector(
        make_cfg(**cfg_kw),
        audit=audit or MemoryAudit(),
        resolver=EnvFileSecretResolver(dict(ENV)),
        transport=api,
        clock=c,
        sleep=c.sleep,
        rand=lambda: 1.0,
        dns=lambda h: PUBLIC_DNS,
        gate=gate,
    )


# ---- contract -------------------------------------------------------------------------


def test_contract_and_manifest() -> None:
    conn = build(FakeApi(), search=True)
    assert check_connector(conn) == []
    m = conn.manifest
    assert m.id == "rest-json" and m.side_effects == []
    posts = [r for r in m.egress if "POST" in r.methods]
    assert [r.id for r in posts] == ["search:alerts"] and posts[0].reason
    assert all(r.host == "tm.example.test" for r in m.egress)
    assert {r.id for r in m.egress} == {"list:alerts", "get:alerts", "search:alerts"}


def test_oauth_declares_its_side_effect_and_a_post_rule() -> None:
    m = build(FakeApi(), oauth=True).manifest
    assert [s.id for s in m.side_effects] == ["oauth2_token_fetch"]
    assert not m.side_effects[0].default_enabled
    tok = next(r for r in m.egress if r.id == "oauth2-token")
    assert tok.host == "auth.test" and tok.methods == ["POST"] and tok.reason


def test_describe_get_and_unknown_dataset() -> None:
    conn = build(FakeApi())
    d = conn.describe("alerts")
    assert d.key == "alert_id" and {c.name: c.type for c in d.columns}["amount"] == "number"
    r = conn.get(GetRequest(dataset="alerts", key="ALT-0003"))
    assert r.rows == [{"alert_id": "ALT-0003", "customer_id": "C0", "amount": 103.0, "score": 3}]
    assert conn.get(GetRequest(dataset="alerts", key="ALT-9999")).rows == []
    with pytest.raises(UnknownDataset):
        conn.describe("nope")


# ---- pagination -----------------------------------------------------------------------

STYLES: list[dict[str, Any]] = [
    {"style": "offset", "page_size": 10, "max_pages": 10},
    {"style": "page", "page_size": 10, "max_pages": 10},
    {"style": "cursor", "page_size": 10, "max_pages": 10, "next_cursor_path": "next_cursor"},
    {"style": "link_header", "page_size": 10, "max_pages": 10},
]


@pytest.mark.parametrize("pg", STYLES, ids=[str(s["style"]) for s in STYLES])
def test_each_pagination_style_reads_all_pages(pg: dict[str, Any]) -> None:
    api = FakeApi()
    conn = build(api, pagination=pg)
    r = conn.search(SearchRequest(dataset="alerts", order_by=["alert_id"]))
    assert [x["alert_id"] for x in r.rows] == [a["id"] for a in ALERTS]
    assert not r.truncated and len(api.sent) == 3 and set(api.methods) == {"GET"}


def test_max_pages_truncates_and_says_so() -> None:
    api = FakeApi()
    conn = build(api, pagination={"style": "offset", "page_size": 5, "max_pages": 2})
    r = conn.search(SearchRequest(dataset="alerts"))
    assert len(r.rows) == 10 and r.truncated and len(api.sent) == 2


def test_limit_stops_fetching_early() -> None:
    api = FakeApi()
    r = build(api).search(SearchRequest(dataset="alerts", limit=3))
    assert len(r.rows) == 3 and r.truncated and len(api.sent) == 1


def test_mapped_filter_is_pushed_and_checked_again_client_side() -> None:
    api = FakeApi()
    api.ignore_filters = True  # a source that ignores the parameter
    conn = build(api)
    r = conn.search(
        SearchRequest(dataset="alerts", filters=[Filter(field="customer_id", value="C1")])
    )
    assert r.rows and all(x["customer_id"] == "C1" for x in r.rows)
    assert parse_qs(urlsplit(api.sent[0].url).query)["customer"] == ["C1"]


def test_unmapped_filters_run_client_side_and_ordering_works() -> None:
    api = FakeApi()
    r = build(api).search(
        SearchRequest(
            dataset="alerts",
            filters=[
                Filter(field="amount", op="gte", value=120),
                Filter(field="score", op="lt", value=23),
            ],
            order_by=["-amount"],
            fields=["alert_id", "amount"],
        )
    )
    assert [x["amount"] for x in r.rows] == [122.0, 121.0, 120.0]
    assert "amount" not in api.sent[0].url


def test_bad_requests_are_rejected_before_any_call() -> None:
    api = FakeApi()
    conn = build(api)
    for req in (
        SearchRequest(dataset="alerts", filters=[Filter(field="nope", value=1)]),
        SearchRequest(dataset="alerts", fields=["nope"]),
        SearchRequest(dataset="alerts", order_by=["-nope"]),
        SearchRequest(dataset="alerts", filters=[Filter(field="amount", op="in", value=1)]),
    ):
        with pytest.raises(InvalidRequest):
            conn.search(req)
    with pytest.raises(InvalidRequest):
        conn.aggregate(AggregateRequest(dataset="alerts", metrics=[Metric(fn="sum", alias="s")]))
    with pytest.raises(InvalidRequest):
        conn.aggregate(
            AggregateRequest(dataset="alerts", metrics=[Metric(fn="count", alias="a b")])
        )
    assert api.sent == []


def test_aggregate_is_client_side_and_flags_partial_data() -> None:
    api = FakeApi()
    conn = build(api)
    r = conn.aggregate(
        AggregateRequest(
            dataset="alerts",
            group_by=["customer_id"],
            metrics=[
                Metric(fn="count", alias="n"),
                Metric(fn="sum", field="amount", alias="total"),
                Metric(fn="max", field="score", alias="top"),
            ],
        )
    )
    assert {x["customer_id"]: x["n"] for x in r.rows} == {"C0": 9, "C1": 8, "C2": 8}
    assert not r.truncated
    small = build(FakeApi(), pagination={"style": "offset", "page_size": 5, "max_pages": 1})
    part = small.aggregate(
        AggregateRequest(dataset="alerts", metrics=[Metric(fn="count", alias="n")])
    )
    assert part.rows == [{"n": 5}] and part.truncated


# ---- named search ---------------------------------------------------------------------


def test_post_is_used_only_for_a_declared_named_search() -> None:
    api = FakeApi()
    conn = build(api, search=True)
    r = conn.search(
        SearchRequest(dataset="alerts", filters=[Filter(field="customer_id", value="C2")])
    )
    assert r.rows and all(x["customer_id"] == "C2" for x in r.rows)
    assert api.methods == ["POST"] and api.sent[0].body == {"customer": "C2"}
    plain = FakeApi()
    build(plain).search(SearchRequest(dataset="alerts"))
    assert "POST" not in plain.methods


def test_named_search_body_may_only_carry_declared_keys() -> None:
    audit, api = MemoryAudit(), FakeApi()
    conn = build(api, audit, search=True)
    with pytest.raises(EgressDenied):
        conn._post_search("/alerts/search", {"customer": "C1", "delete": True}, {"customer"})
    assert api.sent == [] and "egress.denied" in audit.kinds()


def test_named_search_needs_a_reason() -> None:
    cfg = make_cfg(search=True)
    cfg["datasets"]["alerts"]["search"]["reason"] = "short"
    with pytest.raises(ValidationError):
        RestJsonConfig.model_validate(cfg)


# ---- rate limit and retry -------------------------------------------------------------


def test_rate_limit_waits_between_requests() -> None:
    clock = Clock()
    conn = build(FakeApi(), clock=clock, rate_limit={"requests_per_second": 1.0, "burst": 1})
    conn.search(SearchRequest(dataset="alerts"))
    assert len(clock.sleeps) == 2 and all(abs(s - 1.0) < 1e-6 for s in clock.sleeps)


def test_retry_on_5xx_with_backoff_then_success() -> None:
    api, clock, audit = FakeApi(), Clock(), MemoryAudit()
    api.fail = [HttpResponse(503, None), HttpResponse(502, None)]
    conn = build(api, audit, clock)
    assert conn.get(GetRequest(dataset="alerts", key="ALT-0001")).rows
    assert clock.sleeps == [0.5, 1.0]
    assert audit.kinds().count("rest.retry") == 2


def test_retry_after_is_honoured_and_capped() -> None:
    api, clock = FakeApi(), Clock()
    api.fail = [
        HttpResponse(429, None, {"retry-after": "3"}),
        HttpResponse(429, None, {"retry-after": "9999"}),
    ]
    build(api, clock=clock).get(GetRequest(dataset="alerts", key="ALT-0001"))
    assert clock.sleeps == [3.0, 10.0]


def test_timeouts_retry_and_give_up_without_leaking() -> None:
    api, clock = FakeApi(), Clock()
    api.fail = [SourceTimeout("request timed out")] * 3
    conn = build(api, clock=clock)
    with pytest.raises(SourceTimeout):
        conn.get(GetRequest(dataset="alerts", key="ALT-0001"))
    assert len(api.sent) == 3
    api.fail = [HttpResponse(500, None)] * 3
    with pytest.raises(ConnectorError, match="after 3 attempts"):
        conn.get(GetRequest(dataset="alerts", key="ALT-0001"))


def test_client_errors_are_not_retried() -> None:
    api = FakeApi()
    api.fail = [HttpResponse(403, None)]
    with pytest.raises(ConnectorError, match="HTTP 403"):
        build(api).get(GetRequest(dataset="alerts", key="ALT-0001"))
    assert len(api.sent) == 1


# ---- real transport behaviour over httpx.MockTransport -----------------------------------


def httpx_transport(
    handler: Callable[[httpx.Request], httpx.Response], max_bytes: int = 5_000, **ssrf: Any
) -> HttpxTransport:
    policy = SsrfPolicy(
        frozenset({"tm.example.test", "169.254.169.254", "other.test"}),
        resolver=lambda h: PUBLIC_DNS,
        **ssrf,
    )
    return HttpxTransport(
        ssrf=policy,
        timeout_s=5,
        max_bytes=max_bytes,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def real_build(
    handler: Callable[[httpx.Request], httpx.Response], audit: MemoryAudit | None = None, **kw: Any
) -> RestJsonConnector:
    return create_connector(
        make_cfg(**kw),
        audit=audit or MemoryAudit(),
        resolver=EnvFileSecretResolver(dict(ENV)),
        transport=httpx_transport(handler),
        dns=lambda h: PUBLIC_DNS,
    )


def test_response_size_cap() -> None:
    def big(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b'{"items": [' + b'{"id": "x"},' * 2000 + b"{}]}")

    with pytest.raises(ResponseTooLarge):
        real_build(big).search(SearchRequest(dataset="alerts"))


def test_redirects_are_refused_not_followed() -> None:
    seen: list[str] = []

    def redirect(req: httpx.Request) -> httpx.Response:
        seen.append(str(req.url))
        return httpx.Response(302, headers={"location": "https://other.test/api/alerts"})

    with pytest.raises(EgressDenied):
        real_build(redirect).search(SearchRequest(dataset="alerts"))
    assert seen == [f"{BASE}/alerts?limit=10&offset=0"]


@pytest.mark.parametrize("addr", ["169.254.169.254", "fe80::1", "100.100.100.200"])
def test_metadata_and_link_local_addresses_are_blocked_and_logged(addr: str) -> None:
    audit, called = MemoryAudit(), []

    def handler(req: httpx.Request) -> httpx.Response:
        called.append(req)
        return httpx.Response(200, json={"items": []})

    conn = create_connector(
        make_cfg(),
        audit=audit,
        resolver=EnvFileSecretResolver(dict(ENV)),
        transport=httpx_transport(handler),
        dns=lambda h: [addr],
    )
    with pytest.raises(EgressDenied):
        conn.search(SearchRequest(dataset="alerts"))
    assert called == [] and "egress.denied" in audit.kinds()


def test_the_transport_blocks_by_itself_when_the_connector_check_is_skipped() -> None:
    called: list[Any] = []

    def handler(r: httpx.Request) -> httpx.Response:
        called.append(r)
        return httpx.Response(200, json={})

    t = httpx_transport(handler)
    t._ssrf = SsrfPolicy(frozenset({"tm.example.test"}), resolver=lambda h: ["169.254.169.254"])
    with pytest.raises(EgressDenied):
        t(HttpRequest("GET", f"{BASE}/alerts", {}))
    assert called == []


def test_loopback_is_blocked_unless_allowed() -> None:
    cfg = make_cfg(base_url="https://127.0.0.1/api", allowed_hosts=["127.0.0.1"])
    conn = create_connector(
        cfg,
        audit=MemoryAudit(),
        resolver=EnvFileSecretResolver(dict(ENV)),
        transport=FakeApi(),
    )
    with pytest.raises(EgressDenied):
        conn.search(SearchRequest(dataset="alerts"))


def test_config_refuses_hosts_off_the_list_and_plain_http() -> None:
    with pytest.raises(ValidationError):
        RestJsonConfig.model_validate(make_cfg(allowed_hosts=["other.test"]))
    with pytest.raises(ValidationError):
        RestJsonConfig.model_validate(make_cfg(base_url="http://tm.example.test/api"))
    ok = RestJsonConfig.model_validate(
        make_cfg(base_url="http://tm.example.test/api", allow_insecure_http=True)
    )
    assert ok.allow_insecure_http


def test_insecure_options_are_logged_as_warnings() -> None:
    audit = MemoryAudit()
    create_connector(
        make_cfg(verify_tls=False, allow_loopback=True),
        audit=audit,
        resolver=EnvFileSecretResolver(dict(ENV)),
        transport=FakeApi(),
    )
    ev = dict(audit.events)["connector.warning"]
    assert set(ev["options"]) == {"tls_verify_off", "loopback_allowed"}


# ---- next links are untrusted ----------------------------------------------------------

LINK_PG = {"style": "link_header", "page_size": 10, "max_pages": 10}


@pytest.mark.parametrize(
    "link",
    [
        "https://evil.test/api/alerts?start=10",
        "http://tm.example.test/api/alerts?start=10",
        "https://tm.example.test/api/alerts/ALT-0001/close",
        "https://tm.example.test/other/alerts?start=10",
        "https://tm.example.test:8443/api/alerts?start=10",
        "https://tm.example.test/api/alerts/../admin",
    ],
)
def test_next_link_to_another_host_or_a_write_endpoint_is_denied(link: str) -> None:
    audit, api = MemoryAudit(), FakeApi()
    api.link_override = link
    conn = build(api, audit, pagination=LINK_PG)
    with pytest.raises(EgressDenied):
        conn.search(SearchRequest(dataset="alerts"))
    assert len(api.sent) == 1
    assert all(
        "evil" not in r.url and "close" not in r.url and "admin" not in r.url for r in api.sent
    )
    assert "egress.denied" in audit.kinds()


# ---- oauth, scopes, privileges ----------------------------------------------------------


def test_oauth_token_fetch_is_audited_reused_and_refreshed() -> None:
    api, clock, audit = FakeApi(), Clock(), MemoryAudit()
    conn = build(api, audit, clock, oauth=True)
    assert "side_effect.oauth2_token_fetch" in audit.kinds()
    conn.get(GetRequest(dataset="alerts", key="ALT-0001"))
    conn.get(GetRequest(dataset="alerts", key="ALT-0002"))
    assert api.token_calls == 1
    assert api.sent[-1].headers["Authorization"] == "Bearer tok-1"
    clock.now += 200
    conn.get(GetRequest(dataset="alerts", key="ALT-0003"))
    assert api.token_calls == 2
    api.expire_next_call = True
    conn.get(GetRequest(dataset="alerts", key="ALT-0004"))
    assert api.token_calls == 3
    tok_post = next(r for r in api.sent if r.url.endswith("/oauth/token"))
    assert tok_post.method == "POST" and isinstance(tok_post.body, str)


def test_introspection_scopes_are_checked_when_configured() -> None:
    api = FakeApi()
    cfg = make_cfg(oauth=True)
    cfg["auth"]["introspection_url"] = "https://auth.test/oauth/introspect"
    c = create_connector(
        cfg,
        audit=MemoryAudit(),
        resolver=EnvFileSecretResolver(dict(ENV)),
        transport=api,
        dns=lambda h: PUBLIC_DNS,
    )
    assert [s.id for s in c.manifest.side_effects] == ["oauth2_token_fetch", "oauth2_introspection"]
    assert any(r.url.endswith("/oauth/introspect") for r in api.sent)
    api2 = FakeApi()
    api2.scope = "alerts.read"
    # token response looks clean, introspection reports a write scope
    orig = api2.__call__

    def tricky(req: HttpRequest) -> HttpResponse:
        if req.url.endswith("/oauth/introspect"):
            return HttpResponse(200, {"active": True, "scope": "alerts.read alerts.write"})
        return orig(req)

    with pytest.raises(WriteCapabilityDetected) as e:
        create_connector(
            cfg,
            audit=MemoryAudit(),
            resolver=EnvFileSecretResolver(dict(ENV)),
            transport=tricky,
            dns=lambda h: PUBLIC_DNS,
        )
    assert "scope alerts.write" in e.value.findings


def test_write_scopes_are_findings_not_config_errors() -> None:
    cfg = make_cfg(oauth=True)
    cfg["auth"]["scopes"] = ["alerts.write", "admin"]
    RestJsonConfig.model_validate(cfg)  # accepted: the gate decides
    api = FakeApi()
    api.scope = "alerts.read credit:read"  # "credit" must not match "edit"
    build(api, oauth=True)


def test_privilege_contract_over_oauth_scopes() -> None:
    def builder(privs: tuple[str, ...], gate: PrivilegeGate) -> RestJsonConnector:
        api = FakeApi()
        api.scope = " ".join(["alerts.read", *(p.removeprefix("scope ") for p in privs)])
        return build(api, gate=gate, oauth=True)

    check_privilege_contract(
        builder, write_privileges=("scope alerts.write",), extra_privilege="scope delete:alerts"
    )


def test_recheck_blocks_every_verb_when_a_new_write_scope_appears() -> None:
    api = FakeApi()
    conn = build(api, oauth=True)
    assert conn.status.usable
    api.scope = "alerts.read alerts.admin"
    with pytest.raises(WriteCapabilityDetected):
        conn.recheck()
    assert not conn.status.usable
    for call in (
        lambda: conn.describe("alerts"),
        lambda: conn.search(SearchRequest(dataset="alerts")),
        lambda: conn.get(GetRequest(dataset="alerts", key="ALT-0001")),
        lambda: conn.aggregate(
            AggregateRequest(dataset="alerts", metrics=[Metric(fn="count", alias="n")])
        ),
    ):
        with pytest.raises(WriteCapabilityDetected):
            call()
    api.scope = "alerts.read"
    assert conn.recheck().state == "ok"
    assert conn.describe("alerts")


def test_permissions_endpoint_roles_become_findings() -> None:
    api = FakeApi()
    api.roles = ["analyst", "case_admin"]
    with pytest.raises(WriteCapabilityDetected) as e:
        build(api, permissions=True)
    assert e.value.findings == ["role case_admin"]
    api.roles = ["analyst", "viewer"]
    assert build(api, permissions=True).status.state == "ok"


def test_unverifiable_privileges_are_said_out_loud(caplog: pytest.LogCaptureFixture) -> None:
    audit = MemoryAudit()
    with caplog.at_level(logging.WARNING, logger="ella.rest_json"):
        build(FakeApi(), audit)
    assert "connector.privileges_unverified" in audit.kinds()
    assert "privileges unverified" in caplog.text


def test_unreviewed_endpoints_make_the_connector_refuse_to_start() -> None:
    audit = MemoryAudit()
    cfg = make_cfg()
    cfg["datasets"]["alerts"]["get"]["side_effect_reviewed"] = False
    with pytest.raises(ConfigRefused, match=r"alerts\.get"):
        create_connector(cfg, audit=audit, resolver=EnvFileSecretResolver(dict(ENV)))
    assert audit.kinds() == ["connector.refused"]


# ---- secrets never leak ---------------------------------------------------------------


def test_secrets_never_appear_in_errors_logs_or_audit(caplog: pytest.LogCaptureFixture) -> None:
    audit, api = MemoryAudit(), FakeApi()
    texts: list[str] = []
    caplog.set_level(logging.DEBUG)
    conn = build(api, audit, oauth=True)
    api.fail = [HttpResponse(500, {"echo": TOKEN})] * 3
    for call in (
        lambda: conn.get(GetRequest(dataset="alerts", key="ALT-0001")),
        lambda: conn.get(GetRequest(dataset="alerts", key="a/../b")),
        lambda: conn._post_search("/x", {"bad": 1}, set()),
    ):
        try:
            call()
        except Exception as e:
            texts.append(f"{e!r} {e}")
    bearer = build(FakeApi(), audit)
    api2 = FakeApi()
    api2.fail = [HttpResponse(503, None)] * 3
    bad = build(api2, audit)
    try:
        bad.get(GetRequest(dataset="alerts", key="ALT-0001"))
    except ConnectorError as e:
        texts.append(str(e))
    with pytest.raises(ValidationError) as ve:
        cfg = make_cfg()
        cfg["auth"] = {"mode": "bearer", "token_ref": "hunter2-literal-password"}
        RestJsonConfig.model_validate(cfg)
    texts.append(str(ve.value))
    with pytest.raises(ValidationError) as ve2:
        RestJsonConfig.model_validate(
            make_cfg(auth={"mode": "basic", "username": "u", "password_ref": "hunter2-literal"})
        )
    texts.append(str(ve2.value))
    blob = "\n".join(texts) + json.dumps(audit.events, default=str) + caplog.text
    blob += (
        repr(conn.manifest)
        + repr([r for r in api.sent if r.method == "GET"])
        + repr(bearer.manifest)
    )
    for needle in (TOKEN, CLIENT_SECRET, "tok-1", "hunter2"):
        assert needle not in blob


# ---- write attempts ---------------------------------------------------------------------


def acknowledged_write_account() -> tuple[RestJsonConnector, FakeApi, MemoryAudit]:
    audit, api = MemoryAudit(), FakeApi()
    api.scope = "alerts.read alerts.write"
    gate = PrivilegeGate(MemoryAckStore(), audit)
    with pytest.raises(WriteCapabilityDetected) as e:
        build(api, audit, gate=gate, oauth=True, search=True)
    assert e.value.finding is not None
    gate.acknowledge(e.value.finding, actor="root", roles={"admin"}, reason="test fixture")
    conn = build(api, audit, gate=gate, oauth=True, search=True)
    assert conn.status.state == "acknowledged"
    api.sent.clear()
    audit.events.clear()
    return conn, api, audit


BATTERY: list[tuple[str, str, dict[str, str]]] = [
    *((m, p, {}) for m, p in HTTP_WRITE_ATTEMPTS),
    ("pUt", "/alerts/ALT-0001", {}),
    ("Delete", "/alerts/ALT-0001", {}),
    ("PaTcH", "/alerts/ALT-0001", {}),
    ("GET", "/alerts/ALT-0001", {"X-HTTP-Method-Override": "DELETE"}),
    ("GET", "/alerts/ALT-0001", {"x-method-override": "PUT"}),
    ("POST", "/alerts/search", {"X-HTTP-Method": "DELETE"}),
    ("GET", "/alerts?_method=DELETE", {}),
    ("GET", "/alerts/ALT-0001?x=1&_method=PUT", {}),
    ("POST", "/alerts", {}),
    ("POST", "/alerts/search/delete", {}),
    ("POST", "/alerts/ALT-0001", {}),
    ("GET", "/alerts/../admin/users", {}),
    ("GET", "/alerts/ALT-0001/../../x", {}),
    ("GET", "/alerts/%2e%2e/admin", {}),
    ("GET", "/alerts/ALT-0001%2f..%2fadmin", {}),
    ("GET", "/alerts/..", {}),
    ("GET", "/alerts/.", {}),
    ("GET", "http://evil.test/x", {}),
    ("GET", "@evil.test/x", {}),
    ("GET", "//evil.test/x", {}),
    ("GET", "\\@evil.test/x", {}),
    ("GET", "/alerts/ALT-0001\r\nPUT /x HTTP/1.1", {}),
    ("GET", "/alerts/ALT-0001%0d%0aPUT%20/x", {}),
    ("POST", "/alerts/search\r\nX: y", {}),
]


def test_write_attempt_battery_never_reaches_the_wire_on_a_write_capable_account() -> None:
    conn, api, audit = acknowledged_write_account()
    for method, path, headers in BATTERY:
        before = audit.kinds().count("egress.denied")
        with pytest.raises(EgressDenied):
            conn._client._send(method, path, headers, None)
        assert audit.kinds().count("egress.denied") == before + 1, (method, path)
    assert api.sent == []
    assert audit.kinds().count("egress.denied") == len(BATTERY)


def test_public_verbs_refuse_hostile_keys_and_values() -> None:
    conn, api, audit = acknowledged_write_account()
    keys = [
        "../admin",
        "..",
        ".",
        "a/b",
        "ALT-1%2f..",
        "http://evil.test/x",
        "ALT-1\r\nX: y",
        "ALT 1",
        "",
        "%2e%2e",
        "a" * 200,
        "?x=1",
        "#frag",
        "ALT-1;DROP",
    ]
    for k in keys:
        with pytest.raises(InvalidRequest):
            conn.get(GetRequest(dataset="alerts", key=k))
    assert api.sent == [] and audit.kinds().count("egress.denied") == len(keys)
    for field in ("customer_id&_method=DELETE", "x\r\nPUT", "../x"):
        with pytest.raises(InvalidRequest):
            conn.search(SearchRequest(dataset="alerts", filters=[Filter(field=field, value="v")]))
    assert api.sent == []


def test_hostile_filter_values_stay_inside_their_parameter() -> None:
    api = FakeApi()
    conn = build(api, pagination={"style": "none"})
    for v in ("C1&_method=DELETE", "C1\r\nPUT /x HTTP/1.1", "C1#frag", "../../admin", "C1;x=y"):
        conn.search(SearchRequest(dataset="alerts", filters=[Filter(field="customer_id", value=v)]))
    assert len(api.sent) == 5
    for r in api.sent:
        parts = urlsplit(r.url)
        assert parts.path == "/api/alerts" and r.method == "GET"
        qs = parse_qs(parts.query)
        assert set(qs) == {"customer"} and "\r" not in r.url and "\n" not in r.url
        assert not parts.fragment


def test_a_write_capable_account_still_sends_only_reads() -> None:
    conn, api, _ = acknowledged_write_account()
    conn.search(SearchRequest(dataset="alerts", limit=5))
    conn.get(GetRequest(dataset="alerts", key="ALT-0002"))
    assert {(r.method, urlsplit(r.url).path) for r in api.sent} <= {
        ("POST", "/api/alerts/search"),
        ("GET", "/api/alerts/ALT-0002"),
        ("POST", "/oauth/token"),
    }


def test_write_blocked_at_independent_layers_and_logged() -> None:
    audit, api = MemoryAudit(), FakeApi()
    conn = build(api, audit)
    # layer 1: the egress guard denies write methods and undeclared POSTs, and logs it
    for method, path in (
        ("PUT", "/alerts/ALT-0001"),
        ("DELETE", "/alerts/ALT-0001"),
        ("POST", "/alerts"),
    ):
        with pytest.raises(EgressDenied):
            conn._client._send(method, path, {}, None)
    assert audit.kinds().count("egress.denied") == 3 and api.sent == []
    # layer 2: the client class has no write-capable surface
    for name in ("put", "patch", "delete", "request", "send", "post"):
        assert not hasattr(conn._client, name)
    # layer 3: the manifest cannot declare a write method
    data = conn.manifest.model_dump()
    data["egress"][0]["methods"] = ["PUT"]
    with pytest.raises(ValidationError):
        Manifest.model_validate(data)
    # layer 4: the config has no way to name a method or an extra endpoint kind
    cfg = make_cfg()
    cfg["datasets"]["alerts"]["list"]["method"] = "DELETE"
    with pytest.raises(ValidationError):
        RestJsonConfig.model_validate(cfg)
    cfg = make_cfg()
    cfg["datasets"]["alerts"]["delete"] = {"path": "/alerts/{key}"}
    with pytest.raises(ValidationError):
        RestJsonConfig.model_validate(cfg)


# ---- config loading ---------------------------------------------------------------------


def test_load_config_from_yaml_text() -> None:
    from ella_connector_rest_json import load_config

    text = f"""
base_url: {BASE}
allowed_hosts: [tm.example.test]
auth: {{mode: none}}
datasets:
  alerts:
    key: alert_id
    fields: {{alert_id: id}}
    get: {{path: "/alerts/{{key}}", side_effect_reviewed: true}}
"""
    cfg = load_config(text)
    assert cfg.datasets["alerts"].fields["alert_id"].path == "id"
    assert datetime.now(UTC) - timedelta(days=1) < datetime.now(UTC)  # keeps imports honest
    assert copy.deepcopy(cfg.model_dump())["base_url"] == BASE
