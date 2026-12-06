"""Egress guard for HTTP-based connector helpers. Layer (b) for network sources.

Default policy: GET and HEAD to declared paths, and POST only to declared read endpoints.
PUT, PATCH and DELETE never pass. Method-override headers and `_method` parameters are
rejected, because some servers turn a POST into a PUT or DELETE when they see them.

`ReadOnlyHttpClient` has no put, patch, delete or generic request method, and no default
transport: the caller supplies one, so nothing here opens a socket by itself.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlsplit

from ella_domain import AuditSink

from .errors import EgressDenied
from .manifest import EgressRule

_OVERRIDE_HEADERS = {"x-http-method-override", "x-method-override", "x-http-method"}


@dataclass(frozen=True)
class HttpRequest:
    method: str
    url: str
    headers: Mapping[str, str] = field(repr=False)  # may carry credentials
    body: Any = field(default=None, repr=False)  # a token request carries a client secret


@dataclass(frozen=True)
class HttpResponse:
    status: int
    body: Any = None
    headers: Mapping[str, str] = field(default_factory=dict)


Transport = Callable[[HttpRequest], HttpResponse]
BodyValidator = Callable[[Any], None]


class EgressPolicy:
    def __init__(self, rules: list[EgressRule]) -> None:
        self._rules = rules

    def check(self, method: str, url: str, headers: Mapping[str, str]) -> EgressRule:
        method = method.upper()
        if method not in {"GET", "HEAD", "POST"}:
            raise EgressDenied(f"method {method} is never allowed")
        if any(h.lower() in _OVERRIDE_HEADERS for h in headers):
            raise EgressDenied("method-override header")
        parts = urlsplit(url)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            raise EgressDenied("not an http(s) url with a host")
        if "_method" in parse_qs(parts.query):
            raise EgressDenied("_method query parameter")
        for rule in self._rules:
            if parts.hostname != rule.host or method not in rule.methods:
                continue
            if re.fullmatch(rule.path, parts.path):
                return rule
        raise EgressDenied(f"{method} {parts.hostname}{parts.path} matches no allow rule")


class ReadOnlyHttpClient:
    def __init__(
        self,
        policy: EgressPolicy,
        *,
        base_url: str,
        transport: Transport,
        audit: AuditSink,
        connector_id: str,
    ) -> None:
        self._policy = policy
        self._base = base_url.rstrip("/")
        self._transport = transport
        self._audit = audit
        self._id = connector_id

    def _send(
        self, method: str, path: str, headers: Mapping[str, str], body: Any = None
    ) -> HttpResponse:
        url = self._base + path
        try:
            rule = self._policy.check(method, url, headers)
        except EgressDenied as e:
            self._audit.record(
                "egress.denied",
                {"connector": self._id, "method": method.upper(), "url": url, "reason": e.reason},
            )
            raise
        self._audit.record(
            "egress.allowed",
            {"connector": self._id, "method": method.upper(), "url": url, "rule": rule.id},
        )
        return self._transport(HttpRequest(method.upper(), url, dict(headers), body))

    def get(self, path: str, headers: Mapping[str, str] | None = None) -> HttpResponse:
        return self._send("GET", path, headers or {})

    def head(self, path: str, headers: Mapping[str, str] | None = None) -> HttpResponse:
        return self._send("HEAD", path, headers or {})

    def post_read(
        self,
        path: str,
        body: Any,
        validator: BodyValidator,
        headers: Mapping[str, str] | None = None,
    ) -> HttpResponse:
        """POST to a declared read endpoint (a search). The body must pass `validator` first."""
        try:
            validator(body)
        except Exception as e:
            self._audit.record(
                "egress.denied",
                {
                    "connector": self._id,
                    "method": "POST",
                    "url": self._base + path,
                    "reason": f"body rejected: {e}",
                },
            )
            raise EgressDenied(f"body rejected: {e}") from e
        return self._send("POST", path, headers or {}, body)
