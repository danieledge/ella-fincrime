from __future__ import annotations

import re
from typing import Any

import pytest
from ella_connector_sdk import (
    VERBS,
    EgressDenied,
    EgressPolicy,
    EgressRule,
    HttpRequest,
    HttpResponse,
    Manifest,
    ReadOnlyHttpClient,
    SqlRejected,
    check_interface,
    protocol_members,
    validate_select,
)
from ella_domain import MemoryAudit
from pydantic import ValidationError

TABLES = {"transactions", "customers"}


def ok(sql: str, max_rows: int = 1000) -> str:
    return validate_select(sql, allowed_tables=TABLES, max_rows=max_rows)


# ---- SQL validator -------------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM transactions",
        "SELECT account_id, SUM(amount) AS t FROM transactions WHERE ts >= ? GROUP BY account_id",
        "WITH x AS (SELECT * FROM transactions) SELECT COUNT(*) FROM x",
        "SELECT a FROM transactions UNION SELECT a FROM customers",
        "SELECT * FROM transactions WHERE a IN (SELECT a FROM customers)",
        "SELECT * FROM transactions;",
    ],
)
def test_reads_pass(sql: str) -> None:
    assert ok(sql).upper().startswith(("SELECT", "WITH"))


@pytest.mark.parametrize(
    ("sql", "why"),
    [
        ("INSERT INTO transactions VALUES (1)", "Insert"),
        ("UPDATE transactions SET amount = 0", "Update"),
        ("DELETE FROM transactions", "Delete"),
        ("DROP TABLE transactions", "Drop"),
        ("ALTER TABLE transactions ADD COLUMN x", "Command"),
        ("CREATE TABLE t AS SELECT * FROM transactions", "Create"),
        ("PRAGMA writable_schema = 1", "Pragma"),
        ("ATTACH DATABASE 'x.db' AS x", "Attach"),
        ("VACUUM", "Command"),
        ("REPLACE INTO transactions VALUES (1)", "Command"),
        ("SELECT 1; DROP TABLE transactions", "expected one statement"),
        ("SELECT 1; SELECT 2", "expected one statement"),
        ("", "expected one statement"),
        ("SELEC * FRM x", ""),
        ("SELECT load_extension('evil') FROM transactions", "LOAD_EXTENSION"),
        ("SELECT readfile('/etc/passwd') FROM transactions", "READFILE"),
        ("SELECT randomblob(9) FROM transactions", "RANDOMBLOB"),
        ("SELECT * FROM sqlite_master", "approved dataset"),
        ("SELECT * FROM main.transactions", "schema-qualified"),
        ("SELECT * FROM pragma_table_info('transactions')", "table-valued"),
        ("SELECT * FROM secrets", "approved dataset"),
        ("SELECT * FROM transactions LIMIT ?", "integer literal"),
        ("SELECT 1 INTO t", "Into"),
    ],
)
def test_writes_and_oddities_are_rejected(sql: str, why: str) -> None:
    with pytest.raises(SqlRejected) as e:
        ok(sql)
    assert why.lower() in str(e.value).lower()


def test_limit_is_injected_tightened_and_comments_are_stripped() -> None:
    assert ok("SELECT * FROM transactions").endswith("LIMIT 1000")
    assert ok("SELECT * FROM transactions LIMIT 99999").endswith("LIMIT 1000")
    assert ok("SELECT * FROM transactions LIMIT 5").endswith("LIMIT 5")
    out = ok("SELECT a FROM transactions /* drop me */ -- and me")
    assert "drop" not in out.lower() and "--" not in out


def test_table_names_are_case_insensitive_but_still_checked() -> None:
    assert ok("SELECT * FROM TRANSACTIONS")
    with pytest.raises(SqlRejected):
        ok("SELECT * FROM Other")


# ---- manifest and protocol -------------------------------------------------------------

BASE: dict[str, Any] = {
    "id": "x",
    "version": "1",
    "connector_class": "sql",
    "protocol": "sqlite",
    "capabilities": {"verbs": ["search"]},
    "limits": {"max_rows": 10, "timeout_s": 1, "max_bytes": 5000},
}


def test_manifest_verbs_are_a_closed_set() -> None:
    assert Manifest.model_validate(BASE)
    for verb in ("delete", "update", "create", "put", "execute", "stream"):
        bad = {**BASE, "capabilities": {"verbs": [verb]}}
        with pytest.raises(ValidationError):
            Manifest.model_validate(bad)


def test_manifest_rejects_put_patch_delete_and_unjustified_post() -> None:
    def rule(**kw: Any) -> dict[str, Any]:
        return {**BASE, "egress": [{"id": "r", "host": "h", "path": "/", **kw}]}

    for m in ("PUT", "PATCH", "DELETE"):
        with pytest.raises(ValidationError):
            Manifest.model_validate(rule(methods=[m]))
    with pytest.raises(ValidationError):
        Manifest.model_validate(rule(methods=["POST"]))
    with pytest.raises(ValidationError):
        Manifest.model_validate(rule(methods=["POST"], read_endpoint=True))
    assert Manifest.model_validate(rule(methods=["POST"], read_endpoint=True, reason="search"))


def test_manifest_rejects_unknown_keys_and_side_effects_default_to_none() -> None:
    with pytest.raises(ValidationError):
        Manifest.model_validate({**BASE, "allow_write": True})
    assert Manifest.model_validate(BASE).side_effects == []


def test_protocol_has_exactly_four_read_verbs() -> None:
    assert VERBS == ("describe", "search", "get", "aggregate")
    assert protocol_members() == [
        "aggregate",
        "describe",
        "dispose",
        "get",
        "manifest",
        "recheck",
        "search",
        "status",
    ]


def test_conformance_flags_a_connector_with_a_write_method() -> None:
    class Bad:
        manifest = None

        def describe(self) -> None: ...
        def search(self) -> None: ...
        def get(self) -> None: ...
        def aggregate(self) -> None: ...
        def dispose(self) -> None: ...
        def delete_record(self) -> None: ...
        def update(self) -> None: ...

        conn = None

    problems = " ".join(check_interface(Bad))
    assert "delete_record" in problems and "update" in problems and "raw handle 'conn'" in problems


# ---- egress guard ---------------------------------------------------------------------

RULES = [
    EgressRule(
        id="list", host="tm.example", methods=["GET", "HEAD"], path=r"/api/alerts(/[A-Za-z0-9-]+)?"
    ),
    EgressRule(
        id="search",
        host="tm.example",
        methods=["POST"],
        path=r"/api/alerts/search",
        read_endpoint=True,
        reason="named search; the body is a filter",
    ),
]


class Recorder:
    def __init__(self) -> None:
        self.sent: list[HttpRequest] = []

    def __call__(self, req: HttpRequest) -> HttpResponse:
        self.sent.append(req)
        return HttpResponse(200, {})


@pytest.fixture
def client() -> tuple[ReadOnlyHttpClient, Recorder, MemoryAudit]:
    rec, audit = Recorder(), MemoryAudit()
    c = ReadOnlyHttpClient(
        EgressPolicy(RULES),
        base_url="https://tm.example",
        transport=rec,
        audit=audit,
        connector_id="tm",
    )
    return c, rec, audit


def test_egress_allows_declared_get_head_and_read_post(client: Any) -> None:
    c, rec, audit = client
    c.get("/api/alerts")
    c.get("/api/alerts/ALT-1")
    c.head("/api/alerts")
    c.post_read("/api/alerts/search", {"q": "x"}, validator=lambda b: None)
    assert [r.method for r in rec.sent] == ["GET", "GET", "HEAD", "POST"]
    assert audit.kinds().count("egress.allowed") == 4


def test_egress_client_has_no_write_methods() -> None:
    names = {n for n in dir(ReadOnlyHttpClient) if not n.startswith("_")}
    assert names == {"get", "head", "post_read"}


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("PUT", "/api/alerts/ALT-1"),
        ("PATCH", "/api/alerts/ALT-1"),
        ("DELETE", "/api/alerts/ALT-1"),
        ("POST", "/api/alerts"),  # POST to a path that is not a declared read endpoint
        ("POST", "/api/alerts/ALT-1/close"),
        ("GET", "/api/admin/users"),
        ("GET", "/api/alerts/../admin"),
    ],
)
def test_egress_denies_writes_and_unlisted_paths(client: Any, method: str, path: str) -> None:
    c, rec, audit = client
    with pytest.raises(EgressDenied):
        c._send(method, path, {})  # the public methods cannot even express these
    assert rec.sent == [] and audit.kinds() == ["egress.denied"]


def test_egress_denies_override_headers_query_override_and_other_hosts(client: Any) -> None:
    c, rec, audit = client
    with pytest.raises(EgressDenied, match="override"):
        c.get("/api/alerts", {"X-HTTP-Method-Override": "DELETE"})
    with pytest.raises(EgressDenied, match="_method"):
        c.get("/api/alerts?_method=DELETE")
    other = ReadOnlyHttpClient(
        EgressPolicy(RULES),
        base_url="https://evil.example",
        transport=rec,
        audit=audit,
        connector_id="tm",
    )
    with pytest.raises(EgressDenied):
        other.get("/api/alerts")
    assert rec.sent == []
    assert audit.kinds() == ["egress.denied"] * 3


def test_post_body_must_pass_its_validator(client: Any) -> None:
    c, rec, audit = client

    def no_scripts(body: dict[str, Any]) -> None:
        if re.search("script", str(body)):
            raise ValueError("script in body")

    with pytest.raises(EgressDenied, match="body rejected"):
        c.post_read("/api/alerts/search", {"script": "ctx._source.x=1"}, no_scripts)
    assert rec.sent == [] and audit.kinds() == ["egress.denied"]
