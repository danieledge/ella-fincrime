"""Real httpx transport against a throwaway local HTTP server with synthetic alerts.

Not run by default: `pytest -m integration`. Needs no docker and no network beyond 127.0.0.1.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from ella_connector_rest_json import create_connector
from ella_connector_sdk import (
    EgressDenied,
    EnvFileSecretResolver,
    GetRequest,
    SearchRequest,
)
from ella_domain import MemoryAudit

pytestmark = pytest.mark.integration

ROWS = [{"id": f"ALT-{i:03d}", "customer": f"C{i % 2}"} for i in range(23)]
SEEN: list[tuple[str, str, str]] = []


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a: Any) -> None:
        pass

    def _json(self, body: Any, headers: dict[str, str] | None = None) -> None:
        raw = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        u = urlsplit(self.path)
        SEEN.append(("GET", u.path, self.headers.get("Authorization", "")))
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/api/redirect":
            self.send_response(302)
            self.send_header("Location", "http://169.254.169.254/latest/meta-data")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if u.path == "/api/alerts":
            start, limit = int(q.get("start", 0)), int(q.get("limit", 10))
            base = f"http://{self.headers['Host']}/api/alerts?limit={limit}&start={start + limit}"
            more = start + limit < len(ROWS)
            self._json(
                ROWS[start : start + limit], {"Link": f'<{base}>; rel="next"'} if more else None
            )
            return
        if u.path.startswith("/api/alerts/"):
            hit = [r for r in ROWS if r["id"] == u.path.rsplit("/", 1)[1]]
            if hit:
                self._json(hit[0])
                return
        self.send_response(404)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_PUT(self) -> None:
        SEEN.append(("PUT", self.path, ""))
        self.send_response(500)
        self.end_headers()

    do_DELETE = do_POST = do_PATCH = do_PUT


@pytest.fixture
def server() -> Iterator[str]:
    SEEN.clear()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def cfg(hostport: str, **extra: Any) -> dict[str, Any]:
    return {
        "base_url": f"http://{hostport}/api",
        "allowed_hosts": ["127.0.0.1"],
        "allow_insecure_http": True,
        "allow_loopback": True,
        "auth": {"mode": "bearer", "token_ref": "env://IT_TOKEN"},
        "datasets": {
            "alerts": {
                "key": "alert_id",
                "fields": {"alert_id": "id", "customer_id": "customer"},
                "list": {
                    "path": "/alerts",
                    "pagination": {"style": "link_header", "page_size": 10, "max_pages": 5},
                    "side_effect_reviewed": True,
                },
                "get": {"path": "/alerts/{key}", "side_effect_reviewed": True},
            },
            "redirecting": {
                "key": "id",
                "fields": {"id": "id"},
                "list": {"path": "/redirect", "side_effect_reviewed": True},
            },
        },
        **extra,
    }


def test_link_header_paging_get_and_redirect_refusal_over_real_http(server: str) -> None:
    conn = create_connector(
        cfg(server),
        audit=(audit := MemoryAudit()),
        resolver=EnvFileSecretResolver({"IT_TOKEN": "synthetic-it-token"}),
    )
    try:
        r = conn.search(SearchRequest(dataset="alerts"))
        assert len(r.rows) == 23 and not r.truncated
        assert conn.get(GetRequest(dataset="alerts", key="ALT-005")).rows[0]["customer_id"] == "C1"
        assert conn.get(GetRequest(dataset="alerts", key="ALT-999")).rows == []
        with pytest.raises(EgressDenied):
            conn.search(SearchRequest(dataset="redirecting"))
    finally:
        conn.dispose()
    assert {m for m, _, _ in SEEN} == {"GET"}
    assert all(auth == "Bearer synthetic-it-token" for _, _, auth in SEEN)
    assert not any("169.254" in p for _, p, _ in SEEN)
    assert "egress.allowed" in audit.kinds()


def test_loopback_blocked_without_the_flag(server: str) -> None:
    conn = create_connector(
        cfg(server, allow_loopback=False),
        audit=MemoryAudit(),
        resolver=EnvFileSecretResolver({"IT_TOKEN": "x"}),
    )
    try:
        with pytest.raises(EgressDenied):
            conn.search(SearchRequest(dataset="alerts"))
    finally:
        conn.dispose()
    assert SEEN == []
