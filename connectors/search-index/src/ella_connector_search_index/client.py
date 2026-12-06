"""Thin Elasticsearch and OpenSearch client over the SDK's read-only HTTP client.

No official client is used: they refuse to talk to the other product. Every call goes
through `ReadOnlyHttpClient`, so the egress rules in the manifest decide what can be sent,
and every body goes through the DSL validator first. There is no method here that can send
anything else.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from typing import Any
from urllib.parse import quote

from ella_connector_sdk import (
    ConnectorError,
    HttpResponse,
    InvalidRequest,
    PermissionDenied,
    ReadOnlyHttpClient,
)

from .dsl import DslLimits, validate_msearch_body, validate_search_body
from .scope import check_index_expression


def _void(_: object) -> None:
    """Validators return the tightened body; the SDK hook wants only the exception."""


class HttpStatusError(ConnectorError):
    def __init__(self, status: int, what: str) -> None:
        super().__init__(f"{what}: HTTP {status}")
        self.status = status


class HttpForbidden(HttpStatusError, PermissionDenied):
    """The server refused the account (403). Callers that report gaps treat it as a permission."""


class SearchIndexClient:
    def __init__(
        self,
        http: ReadOnlyHttpClient,
        *,
        headers: dict[str, str],
        scope: Iterable[str],
        limits: DslLimits,
        product: Callable[[], str],
        pit_enabled: bool,
    ) -> None:
        self._http = http
        self._headers = headers
        self._scope = tuple(scope)
        self._limits = limits
        self._product = product
        self._pit_enabled = pit_enabled
        self.pit_ids: set[str] = set()

    # ---- helpers ------------------------------------------------------------------------

    def _index(self, expr: str) -> str:
        check_index_expression(expr, self._scope)
        return quote(expr, safe=",*")

    @staticmethod
    def _ok(resp: HttpResponse, what: str) -> Any:
        if resp.status == 403:
            raise HttpForbidden(resp.status, what)
        if not 200 <= resp.status < 300:
            raise HttpStatusError(resp.status, what)
        return resp.body

    def _get(self, path: str, what: str) -> Any:
        return self._ok(self._http.get(path, self._headers), what)

    # ---- metadata (GET) -----------------------------------------------------------------

    def info(self) -> dict[str, Any]:
        body = self._get("/", "cluster info")
        return body if isinstance(body, dict) else {}

    def cat_indices(self, expr: str) -> list[dict[str, Any]]:
        body = self._get(
            f"/_cat/indices/{self._index(expr)}?format=json&h=index,docs.count,store.size,status",
            "list indices",
        )
        return body if isinstance(body, list) else []

    def aliases(self, expr: str) -> dict[str, Any]:
        """Aliases of the named indices. `/_alias/<name>` needs the alias permission on every
        index the name expands to, which a role written for the alias itself lacks; the
        index-first form (`/<name>/_alias`) is checked against the name that was asked for."""
        resp = self._http.get(f"/_alias/{self._index(expr)}", self._headers)
        if resp.status in (403, 404):
            resp = self._http.get(f"/{self._index(expr)}/_alias", self._headers)
        body = self._ok(resp, "list aliases")
        return body if isinstance(body, dict) else {}

    def resolve(self, expr: str) -> dict[str, Any]:
        """Indices, aliases and data streams a name expands to (needs only the read rights)."""
        body = self._get(f"/_resolve/index/{self._index(expr)}", "resolve index names")
        return body if isinstance(body, dict) else {}

    def doc_counts(self, expr: str) -> dict[str, int]:
        """Document count per concrete index, from the stats API (read rights are enough)."""
        body = self._get(f"/{self._index(expr)}/_stats/docs?level=indices", "index document counts")
        out: dict[str, int] = {}
        for name, st in ((body or {}).get("indices") or {}).items():
            n = ((st.get("primaries") or {}).get("docs") or {}).get("count")
            if isinstance(n, int):
                out[name] = n
        return out

    def data_streams(self, expr: str) -> list[dict[str, Any]]:
        resp = self._http.get(f"/_data_stream/{self._index(expr)}", self._headers)
        if resp.status == 404:
            return []
        body = self._ok(resp, "list data streams")
        return list(body.get("data_streams", [])) if isinstance(body, dict) else []

    def mapping(self, index: str) -> dict[str, Any]:
        body = self._get(f"/{self._index(index)}/_mapping", "read mapping")
        return body if isinstance(body, dict) else {}

    def field_caps(self, index: str) -> dict[str, Any]:
        body = self._get(f"/{self._index(index)}/_field_caps?fields=*", "read field capabilities")
        return dict(body.get("fields", {})) if isinstance(body, dict) else {}

    def opensearch_account(self) -> Any:
        resp = self._http.get("/_plugins/_security/api/account", self._headers)
        return resp

    def opensearch_role(self, name: str) -> HttpResponse:
        return self._http.get(
            f"/_plugins/_security/api/roles/{quote(name, safe='')}", self._headers
        )

    # ---- queries (POST, read semantics) -------------------------------------------------

    def search(self, index: str, body: dict[str, Any]) -> dict[str, Any]:
        path = f"/{self._index(index)}/_search"
        # Send the tightened copy the validator returns, never the caller's dict.
        safe = validate_search_body(body, limits=self._limits)
        resp = self._http.post_read(
            path,
            safe,
            lambda b: _void(validate_search_body(b, limits=self._limits)),
            self._headers,
        )
        out = self._ok(resp, "search")
        return out if isinstance(out, dict) else {}

    def search_in_pit(self, body: dict[str, Any]) -> dict[str, Any]:
        if not self._pit_enabled:
            raise InvalidRequest("point in time is not enabled for this instance")
        safe = validate_search_body(body, limits=self._limits, pit_ids=self.pit_ids)
        resp = self._http.post_read(
            "/_search",
            safe,
            lambda b: _void(validate_search_body(b, limits=self._limits, pit_ids=self.pit_ids)),
            self._headers,
        )
        out = self._ok(resp, "search")
        return out if isinstance(out, dict) else {}

    def count(self, index: str, query: dict[str, Any]) -> int:
        def check(b: Any) -> None:
            validate_search_body({"query": b["query"]}, limits=self._limits)
            if set(b) != {"query"}:
                raise InvalidRequest("count takes only a query")

        resp = self._http.post_read(
            f"/{self._index(index)}/_count", {"query": query}, check, self._headers
        )
        body = self._ok(resp, "count")
        return int(body.get("count", 0)) if isinstance(body, dict) else 0

    def msearch(self, searches: list[tuple[str, dict[str, Any]]]) -> list[dict[str, Any]]:
        text = "".join(json.dumps({"index": i}) + "\n" + json.dumps(b) + "\n" for i, b in searches)
        resp = self._http.post_read(
            "/_msearch",
            text,
            lambda t: _void(validate_msearch_body(t, scope=self._scope, limits=self._limits)),
            {**self._headers, "Content-Type": "application/x-ndjson"},
        )
        body = self._ok(resp, "msearch")
        return list(body.get("responses", [])) if isinstance(body, dict) else []

    def open_pit(self, index: str, keep_alive: str = "1m") -> str:
        if not self._pit_enabled:
            raise InvalidRequest("point in time is not enabled for this instance")
        if keep_alive not in {"30s", "1m"}:
            raise InvalidRequest("keep_alive is capped at one minute")
        suffix = "_search/point_in_time" if self._product() == "opensearch" else "_pit"
        path = f"/{self._index(index)}/{suffix}?keep_alive={keep_alive}"
        resp = self._http.post_read(path, {}, lambda b: None, self._headers)
        body = self._ok(resp, "open point in time")
        pid = (body or {}).get("id") or (body or {}).get("pit_id")
        if not isinstance(pid, str):
            raise ConnectorError("point in time response had no id")
        self.pit_ids.add(pid)
        return pid

    def es_has_privileges(self, body: dict[str, Any]) -> HttpResponse:
        def fixed_template(b: Any) -> None:
            if not isinstance(b, dict) or set(b) - {"cluster", "index"}:
                raise InvalidRequest("has_privileges body is a fixed template")

        return self._http.post_read(
            "/_security/user/_has_privileges", body, fixed_template, self._headers
        )
