"""REST/JSON connector. Typed requests are mapped onto declared endpoints.

Nothing here can name a method other than GET or a declared named-search POST (plus the
OAuth2 token POST when configured). The path and method allow-list is built from the config
and enforced by the SDK egress guard; the SSRF check runs here as well as in the transport.
URLs that come back in responses (Link headers, cursors) are untrusted and are re-checked.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

import jmespath
from ella_connector_sdk import (
    AggregateRequest,
    Column,
    ConnectorError,
    ConnectorResult,
    DatasetDescription,
    EgressDenied,
    EgressPolicy,
    EgressRule,
    EnvFileSecretResolver,
    Filter,
    GetRequest,
    HttpAuth,
    HttpRequest,
    HttpResponse,
    HttpxTransport,
    InvalidRequest,
    Manifest,
    PrivilegeGate,
    PrivilegeMonitor,
    PrivilegeStatus,
    ReadOnlyHttpClient,
    SearchRequest,
    Secret,
    SecretResolver,
    SideEffect,
    SourceTimeout,
    SsrfPolicy,
    UnknownDataset,
    build_auth_headers,
    refuse_where,
)
from ella_connector_sdk.netguard import Resolver, system_resolver
from ella_domain import AuditSink, sha256_hex

from .config import (
    WRITE_SCOPE,
    Dataset,
    ListEndpoint,
    NamedSearch,
    OAuth2ClientCredentials,
    RestJsonConfig,
)
from .limits import TokenBucket, backoff_delay

log = logging.getLogger("ella.rest_json")
_MANIFEST = Path(__file__).with_name("manifest.json")
_ALIAS = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,30}$")
# Keys start with a letter or digit and never contain %, so no dot-only segment, no encoded
# slash and no encoded dot can reach the wire.
_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._~:@\-]{0,127}$")
_KEY_IN_PATH = r"[A-Za-z0-9][A-Za-z0-9._~:@\-]*"
_KEY_SAFE = "._~:@-"
_RETRY_STATUS = {429, 500, 502, 503, 504}
_FETCH_WHY = "OAuth2 client-credentials token fetch; reads and changes no source data"
_INTRO_WHY = "OAuth2 token introspection (RFC 7662); reads the token's own scopes only"


class ConfigRefused(ConnectorError):
    """The configuration is not acceptable for a read-only connector. Fail closed."""


def _mkpath(*parts: str) -> str:
    return "/".join(p.strip("/") for p in parts if p.strip("/")).join(["/", ""])


class RestJsonConnector:
    def __init__(
        self,
        config: RestJsonConfig,
        *,
        audit: AuditSink,
        resolver: SecretResolver | None = None,
        transport: Callable[[HttpRequest], HttpResponse] | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        rand: Callable[[], float] | None = None,
        dns: Resolver = system_resolver,
        gate: PrivilegeGate | None = None,
    ) -> None:
        self._cfg = config
        self._audit = audit
        self._clock = clock
        self._sleep = sleep
        self._rand = rand
        self._id = "rest-json"
        self._refuse_unreviewed()
        res = resolver or EnvFileSecretResolver()

        self._base = config.base_url.rstrip("/")
        self._base_path = urlsplit(self._base).path.rstrip("/")
        self._oauth = config.auth if isinstance(config.auth, OAuth2ClientCredentials) else None
        self._static_headers: dict[str, str] = {"Accept": "application/json"}
        self._secrets: list[Secret] = []
        self._client_secret: Secret | None = None
        if isinstance(config.auth, HttpAuth):
            hdrs, secs = build_auth_headers(config.auth, res)
            self._static_headers.update(hdrs)
            self._secrets += secs
        elif self._oauth:
            self._client_secret = res.resolve(self._oauth.client_secret_ref)
            self._secrets.append(self._client_secret)
        self._token: Secret | None = None
        self._token_expiry = 0.0

        self._ssrf = SsrfPolicy(
            frozenset(h.lower() for h in config.allowed_hosts),
            allow_link_local=config.allow_link_local,
            allow_loopback=config.allow_loopback,
            resolver=dns,
        )
        rules = self._egress_rules()
        effects = (
            [SideEffect(id="oauth2_token_fetch", description=_FETCH_WHY)] if self._oauth else []
        )
        if self._oauth and self._oauth.introspection_url:
            effects.append(SideEffect(id="oauth2_introspection", description=_INTRO_WHY))
        base = Manifest.load(_MANIFEST)
        data = base.model_dump()
        data["side_effects"] = [e.model_dump() for e in effects]
        data["limits"] = {
            "max_rows": config.max_rows,
            "timeout_s": config.timeout_s,
            "max_bytes": config.max_bytes,
        }
        data["classification"] = config.classification
        self._manifest = Manifest.model_validate(data).with_egress(rules)
        self._policy = EgressPolicy(rules)

        self._owned: HttpxTransport | None = None
        if transport is None:
            self._owned = HttpxTransport(
                ssrf=self._ssrf,
                timeout_s=config.timeout_s,
                max_bytes=config.max_bytes,
                verify=config.ca_bundle or config.verify_tls,
            )
            transport = self._owned
        self._client = ReadOnlyHttpClient(
            self._policy,
            base_url=self._base,
            transport=transport,
            audit=audit,
            connector_id=self._id,
        )
        self._transport = transport
        self._form_clients: dict[str, ReadOnlyHttpClient] = {}
        self._granted: list[str] = []
        self._introspected: list[str] = []
        self._bucket = TokenBucket(
            config.rate_limit.requests_per_second,
            config.rate_limit.burst,
            clock=clock,
            sleep=sleep,
        )
        warnings = [
            n
            for n, on in (
                ("tls_verify_off", not config.verify_tls),
                ("insecure_http", config.allow_insecure_http),
                ("loopback_allowed", config.allow_loopback),
                ("link_local_allowed", config.allow_link_local),
            )
            if on
        ]
        if warnings:
            audit.record("connector.warning", {"connector": self._id, "options": warnings})
        self._inspected = True
        self._monitor = PrivilegeMonitor(
            self._id, gate, self._inspect_privileges, verifiable=lambda: self._inspected
        )
        self._monitor.check()

    # ---- privilege inspection (reads only) ---------------------------------------------

    @property
    def status(self) -> PrivilegeStatus:
        return self._monitor.status

    def recheck(self) -> PrivilegeStatus:
        """Inspect again. Raises WriteCapabilityDetected, and blocks every verb, on a new finding."""
        self._token = None
        return self._monitor.check()

    def _inspect_privileges(self) -> list[str]:
        findings: list[str] = []
        inspected = False
        if self._oauth:
            self._auth_headers()  # fetches a token, which records the granted scopes
            inspected = True
            findings += [f"scope {x}" for x in self._granted if WRITE_SCOPE.search(x)]
            if self._oauth.introspection_url:
                self._introspect()
                findings += [f"scope {x}" for x in self._introspected if WRITE_SCOPE.search(x)]
        perm = self._cfg.permissions
        if perm is not None:
            inspected = True
            resp = self._get(self._base_rel(perm.path))
            if resp.status != 200:
                raise ConnectorError(f"permissions endpoint answered HTTP {resp.status}")
            found = jmespath.search(perm.roles_path, resp.body)
            roles = (
                [found] if isinstance(found, str) else (found if isinstance(found, list) else [])
            )
            findings += [f"role {r}" for r in roles if isinstance(r, str) and WRITE_SCOPE.search(r)]
        self._inspected = inspected
        if not inspected:
            # No way to read this account's rights. Say so rather than imply it is read-only.
            self._audit.record(
                "connector.privileges_unverified",
                {
                    "connector": self._id,
                    "reason": "no scopes, introspection or permissions endpoint",
                },
            )
            log.warning("%s: privileges unverified, the account may be able to write", self._id)
        return findings

    # ---- setup -----------------------------------------------------------------------

    def _refuse_unreviewed(self) -> None:
        missing = [
            f"{name}.{kind}"
            for name, ds in self._cfg.datasets.items()
            for kind, ep in (("list", ds.list), ("get", ds.get), ("search", ds.search))
            if ep is not None and not ep.side_effect_reviewed
        ]
        perm = self._cfg.permissions
        if perm is not None and not perm.side_effect_reviewed:
            missing.append("permissions")
        if missing:
            self._audit.record("connector.refused", {"connector": self._id, "unreviewed": missing})
            raise ConfigRefused(
                "endpoints not marked side_effect_reviewed (a GET can mark a record as viewed): "
                + ", ".join(missing)
            )

    def _egress_rules(self) -> list[EgressRule]:
        host = self._cfg.base_host
        rules: list[EgressRule] = []
        for name, ds in self._cfg.datasets.items():
            if ds.list:
                p = re.escape(self._base_path + ds.list.path)
                rules.append(
                    EgressRule(id=f"list:{name}", host=host, methods=["GET", "HEAD"], path=p)
                )
            if ds.get:
                pre, post = ds.get.path.split("{key}")
                p = re.escape(self._base_path + pre) + _KEY_IN_PATH + re.escape(post)
                rules.append(
                    EgressRule(id=f"get:{name}", host=host, methods=["GET", "HEAD"], path=p)
                )
            if ds.search:
                rules.append(
                    EgressRule(
                        id=f"search:{name}",
                        host=host,
                        methods=["POST"],
                        path=re.escape(self._base_path + ds.search.path),
                        read_endpoint=True,
                        reason=ds.search.reason,
                    )
                )
        if self._cfg.permissions:
            p = re.escape(self._base_path + self._cfg.permissions.path)
            rules.append(EgressRule(id="permissions", host=host, methods=["GET", "HEAD"], path=p))
        if self._oauth and self._oauth.introspection_url:
            i = urlsplit(self._oauth.introspection_url)
            rules.append(
                EgressRule(
                    id="oauth2-introspection",
                    host=(i.hostname or "").lower(),
                    methods=["POST"],
                    path=re.escape(i.path),
                    read_endpoint=True,
                    reason=_INTRO_WHY,
                )
            )
        if self._oauth:
            t = urlsplit(self._oauth.token_url)
            rules.append(
                EgressRule(
                    id="oauth2-token",
                    host=(t.hostname or "").lower(),
                    methods=["POST"],
                    path=re.escape(t.path),
                    read_endpoint=True,
                    reason=_FETCH_WHY,
                )
            )
        return rules

    @property
    def manifest(self) -> Manifest:
        return self._manifest

    # ---- HTTP plumbing ---------------------------------------------------------------

    def _check_host(self, host: str) -> None:
        try:
            self._ssrf.check_host(host)
        except EgressDenied as e:
            self._audit.record(
                "egress.denied", {"connector": self._id, "host": host, "reason": e.reason}
            )
            raise

    def _auth_headers(self) -> dict[str, str]:
        if not self._oauth:
            return dict(self._static_headers)
        if self._token is None or self._clock() >= self._token_expiry:
            self._fetch_token()
        assert self._token is not None  # noqa: S101  # set by _fetch_token
        return {**self._static_headers, "Authorization": f"Bearer {self._token.reveal()}"}

    def _form_client(self, url: str) -> ReadOnlyHttpClient:
        t = urlsplit(url)
        origin = f"{t.scheme}://{t.netloc}"
        if origin not in self._form_clients:
            if self._transport is None:
                raise ConnectorError("no transport")
            self._form_clients[origin] = ReadOnlyHttpClient(
                self._policy,
                base_url=origin,
                transport=self._transport,
                audit=self._audit,
                connector_id=self._id,
            )
        return self._form_clients[origin]

    def _form_post(self, url: str, form: dict[str, str], first_key: str) -> HttpResponse:
        t = urlsplit(url)
        client = self._form_client(url)
        body = urlencode(form)

        def validator(b: Any) -> None:
            if not (isinstance(b, str) and b.startswith(first_key + "=")):
                raise ValueError("unexpected form")

        def send() -> HttpResponse:
            self._bucket.acquire()
            self._check_host((t.hostname or "").lower())
            return client.post_read(
                t.path,
                body,
                validator,
                {"Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"},
            )

        return self._call(send, refresh_on_401=False)

    def _fetch_token(self) -> None:
        o, secret = self._oauth, self._client_secret
        if o is None or secret is None:
            raise ConnectorError("token fetch requested without oauth2 configuration")
        t = urlsplit(o.token_url)
        form = {"grant_type": "client_credentials", "client_id": o.client_id}
        if o.scopes:
            form["scope"] = " ".join(o.scopes)
        form["client_secret"] = secret.reveal()
        self._audit.record(
            "side_effect.oauth2_token_fetch",
            {"connector": self._id, "token_host": t.hostname, "token_path": t.path},
        )
        resp = self._form_post(o.token_url, form, "grant_type")
        data = resp.body
        if resp.status != 200 or not isinstance(data, dict) or not data.get("access_token"):
            raise ConnectorError(f"token endpoint refused the request (HTTP {resp.status})")
        # RFC 6749 5.1: no scope in the response means the requested scopes were granted.
        self._granted = str(data["scope"]).split() if "scope" in data else list(o.scopes)
        self._token = Secret(str(data["access_token"]))
        self._secrets.append(self._token)
        try:
            ttl = float(data.get("expires_in", 300))
        except (TypeError, ValueError):
            ttl = 300.0
        self._token_expiry = self._clock() + max(ttl - 30.0, 1.0)

    def _introspect(self) -> None:
        o, secret, tok = self._oauth, self._client_secret, self._token
        if o is None or o.introspection_url is None or secret is None or tok is None:
            return
        self._audit.record(
            "side_effect.oauth2_introspection",
            {"connector": self._id, "host": urlsplit(o.introspection_url).hostname},
        )
        form = {
            "token": tok.reveal(),
            "token_type_hint": "access_token",
            "client_id": o.client_id,
            "client_secret": secret.reveal(),
        }
        resp = self._form_post(o.introspection_url, form, "token")
        data = resp.body
        if resp.status != 200 or not isinstance(data, dict) or data.get("active") is not True:
            raise ConnectorError(f"introspection failed (HTTP {resp.status})")
        self._introspected = str(data.get("scope", "")).split()

    def _call(
        self, send: Callable[[], HttpResponse], *, refresh_on_401: bool = True
    ) -> HttpResponse:
        attempt = 0
        refreshed = False
        max_attempts = self._cfg.retry.max_attempts
        while True:
            attempt += 1
            retry_after: str | None = None
            try:
                resp = send()
            except SourceTimeout:
                if attempt >= max_attempts:
                    raise
                reason = "timeout"
            else:
                if resp.status == 401 and refresh_on_401 and self._oauth and not refreshed:
                    refreshed = True
                    self._token = None
                    attempt -= 1
                    continue
                if resp.status not in _RETRY_STATUS:
                    return resp
                if attempt >= max_attempts:
                    raise ConnectorError(f"HTTP {resp.status} after {attempt} attempts")
                reason = f"http_{resp.status}"
                retry_after = resp.headers.get("retry-after")
            delay = backoff_delay(
                attempt,
                base_s=self._cfg.retry.base_delay_s,
                max_s=self._cfg.retry.max_delay_s,
                retry_after=retry_after,
                **({"rand": self._rand} if self._rand else {}),
            )
            self._audit.record(
                "rest.retry",
                {
                    "connector": self._id,
                    "attempt": attempt,
                    "reason": reason,
                    "delay_s": round(delay, 3),
                },
            )
            self._sleep(delay)

    def _get(self, path: str) -> HttpResponse:
        def send() -> HttpResponse:
            self._bucket.acquire()
            self._check_host(self._cfg.base_host)
            return self._client.get(path, self._auth_headers())

        return self._ok(self._call(send))

    def _post_search(self, path: str, body: dict[str, Any], allowed_keys: set[str]) -> HttpResponse:
        def validator(b: Any) -> None:
            if not isinstance(b, dict) or set(b) - allowed_keys:
                raise ValueError("body keys are not declared")

        def send() -> HttpResponse:
            self._bucket.acquire()
            self._check_host(self._cfg.base_host)
            return self._client.post_read(path, body, validator, self._auth_headers())

        return self._ok(self._call(send))

    @staticmethod
    def _ok(resp: HttpResponse) -> HttpResponse:
        if resp.status == 404 or 200 <= resp.status < 300:
            return resp
        raise ConnectorError(f"source answered HTTP {resp.status}")

    def _next_path(self, link_header: str | None) -> str | None:
        """Relative path (with query) of the rel=next URL, after checking it is ours."""
        if not link_header:
            return None
        m = re.search(r'<([^>]*)>\s*;[^,]*\brel="?next"?', link_header)
        if not m:
            return None
        return self._relative(m.group(1))

    def _relative(self, url: str) -> str:
        parts = urlsplit(url)
        base = urlsplit(self._base)
        same = (parts.scheme, parts.netloc.lower()) == (base.scheme, base.netloc.lower())
        if parts.netloc and not same:
            self._audit.record(
                "egress.denied",
                {"connector": self._id, "reason": "next link points at another origin"},
            )
            raise EgressDenied("next link points at another origin")
        path = parts.path
        if not path.startswith(self._base_path + "/") and path != self._base_path:
            self._audit.record(
                "egress.denied", {"connector": self._id, "reason": "next link outside base path"}
            )
            raise EgressDenied("next link outside the base path")
        rel = path[len(self._base_path) :]
        return rel + (("?" + parts.query) if parts.query else "")

    # ---- row handling ----------------------------------------------------------------

    def _ds(self, dataset: str) -> Dataset:
        ds = self._cfg.datasets.get(dataset)
        if ds is None:
            raise UnknownDataset(dataset)
        return ds

    @staticmethod
    def _rows(body: Any, rows_path: str) -> list[Any]:
        found = jmespath.search(rows_path, body)
        if found is None:
            return []
        if isinstance(found, dict):
            return [found]
        if not isinstance(found, list):
            raise ConnectorError("unexpected response shape")
        return found

    def _shape(self, ds: Dataset, raw: list[Any]) -> list[dict[str, Any]]:
        out = []
        for r in raw:
            if not isinstance(r, dict):
                raise ConnectorError("unexpected row shape")
            out.append({n: jmespath.search(f.path, r) for n, f in ds.fields.items()})
        return out

    @staticmethod
    def _cmp(a: Any, op: str, b: Any) -> bool:
        if op in {"eq", "ne"}:
            same = a == b or (a is not None and b is not None and str(a) == str(b))
            return same if op == "eq" else not same
        if op == "in":
            return isinstance(b, list) and any(RestJsonConnector._cmp(a, "eq", x) for x in b)
        if a is None or isinstance(b, list):
            return False
        try:
            x, y = (a, b) if type(a) is type(b) else (float(a), float(b))
            return bool({"gt": x > y, "gte": x >= y, "lt": x < y, "lte": x <= y}[op])
        except (TypeError, ValueError):
            return False

    def _matches(self, row: dict[str, Any], filters: list[Filter]) -> bool:
        return all(self._cmp(row.get(f.field), f.op, f.value) for f in filters)

    def _check_filters(self, ds: Dataset, filters: list[Filter]) -> None:
        for f in filters:
            if f.field not in ds.fields:
                raise InvalidRequest(f"unknown field {f.field!r}")
            if f.op == "in" and not isinstance(f.value, list):
                raise InvalidRequest("'in' needs a list")
            if f.op != "in" and isinstance(f.value, list):
                raise InvalidRequest(f"{f.op!r} needs a scalar")

    def _fetch(
        self, ds: Dataset, filters: list[Filter], want: int
    ) -> tuple[list[dict[str, Any]], bool, str]:
        """Matching rows (at most want + 1 once enough are found), whether more may exist, fingerprint.

        Equality filters that map to a declared query parameter or body key are pushed to the
        source. Every filter is then applied again here, so a source that ignores a parameter
        cannot return rows the caller did not ask for. Filters with no mapping are applied
        here only, over the pages fetched (at most max_pages).
        """
        if ds.search is not None:
            return self._fetch_search(ds, ds.search, filters, want)
        if ds.list is None:
            raise InvalidRequest("this dataset has no list or search endpoint")
        return self._fetch_list(ds, ds.list, filters, want)

    def _fetch_search(
        self, ds: Dataset, ep: NamedSearch, filters: list[Filter], want: int
    ) -> tuple[list[dict[str, Any]], bool, str]:
        body: dict[str, Any] = dict(ep.static_body)
        for f in filters:
            key = ep.body.get(f.field)
            if key and f.op in {"eq", "in"}:
                body[key] = f.value
        allowed = set(ep.body.values()) | set(ep.static_body)
        resp = self._post_search(self._base_rel(ep.path), body, allowed)
        rows = self._shape(ds, self._rows(resp.body, ep.rows_path)) if resp.status != 404 else []
        kept = [r for r in rows if self._matches(r, filters)]
        return kept[: want + 1], False, sha256_hex(f"POST {ep.path} {sorted(body.items())!r}")[:16]

    def _base_rel(self, path: str) -> str:
        return path

    def _fetch_list(
        self, ds: Dataset, ep: ListEndpoint, filters: list[Filter], want: int
    ) -> tuple[list[dict[str, Any]], bool, str]:
        pg = ep.pagination
        base_q: dict[str, str] = dict(ep.static_query)
        for f in filters:
            param = ep.query.get(f.field)
            if param and f.op == "eq":
                base_q[param] = str(f.value)
        kept: list[dict[str, Any]] = []
        offset, page, cursor = 0, pg.start_page, None
        next_path: str | None = None
        more = False
        fp = ""
        for n in range(pg.max_pages):
            if pg.style == "link_header" and next_path:
                path = next_path
            else:
                q = dict(base_q)
                if pg.style != "none" and pg.limit_param:
                    q[pg.limit_param] = str(pg.page_size)
                if pg.style == "offset":
                    q[pg.offset_param] = str(offset)
                elif pg.style == "page":
                    q[pg.page_param] = str(page)
                elif pg.style == "cursor" and cursor:
                    q[pg.cursor_param] = str(cursor)
                path = ep.path + (("?" + urlencode(q)) if q else "")
            if n == 0:
                fp = sha256_hex("GET " + path)[:16]
            resp = self._get(path)
            if resp.status == 404:
                return kept, False, fp
            raw = self._rows(resp.body, ep.rows_path)
            kept += [r for r in self._shape(ds, raw) if self._matches(r, filters)]
            if pg.style == "offset":
                offset += len(raw)
                more = len(raw) >= pg.page_size
            elif pg.style == "page":
                page += 1
                more = len(raw) >= pg.page_size
            elif pg.style == "cursor":
                nxt = jmespath.search(pg.next_cursor_path or "@", resp.body)
                cursor = str(nxt) if nxt not in (None, "") else None
                more = cursor is not None
            elif pg.style == "link_header":
                next_path = self._next_path(resp.headers.get("link"))
                more = next_path is not None
            else:
                more = False
            if not more or len(kept) > want:
                break
        return kept[: want + 1], more or len(kept) > want, fp

    # ---- verbs -----------------------------------------------------------------------

    def describe(self, dataset: str) -> DatasetDescription:
        self._monitor.require_usable()
        ds = self._ds(dataset)
        return DatasetDescription(
            dataset=dataset,
            columns=[Column(name=n, type=f.type) for n, f in ds.fields.items()],
            key=ds.key,
        )

    def search(self, request: SearchRequest) -> ConnectorResult:
        refuse_where(request)
        self._monitor.require_usable()
        ds = self._ds(request.dataset)
        self._check_filters(ds, request.filters)
        fields = request.fields or list(ds.fields)
        for c in fields:
            if c not in ds.fields:
                raise InvalidRequest(f"unknown field {c!r}")
        for o in request.order_by:
            if o.lstrip("-") not in ds.fields:
                raise InvalidRequest(f"unknown order field {o.lstrip('-')!r}")
        limit = min(request.limit, self._cfg.max_rows)
        # With an ordering the whole bounded fetch is needed before cutting to the limit.
        want = self._cfg.max_rows if request.order_by else limit
        rows, more, fp = self._fetch(ds, request.filters, want)
        for o in reversed(request.order_by):
            name = o.lstrip("-")
            rows.sort(key=lambda r, n=name: _sortval(r[n]), reverse=o.startswith("-"))  # type: ignore[misc]
        truncated = more or len(rows) > limit
        return ConnectorResult(
            rows=[{c: r[c] for c in fields} for r in rows[:limit]],
            truncated=truncated,
            fingerprint=fp,
        )

    def get(self, request: GetRequest) -> ConnectorResult:
        self._monitor.require_usable()
        ds = self._ds(request.dataset)
        key = str(request.key)
        if not _KEY.match(key):
            self._audit.record(
                "egress.denied",
                {
                    "connector": self._id,
                    "reason": "key rejected before send",
                    "dataset": request.dataset,
                },
            )
            raise InvalidRequest("key has characters that are not allowed in a path")
        if ds.get is None:
            rows, _, fp = self._fetch(ds, [Filter(field=ds.key, value=request.key)], 1)
            return ConnectorResult(rows=rows[:1], fingerprint=fp)
        path = ds.get.path.replace("{key}", quote(key, safe=_KEY_SAFE))
        resp = self._get(path)
        fp = sha256_hex("GET " + ds.get.path)[:16]
        if resp.status == 404:
            return ConnectorResult(rows=[], fingerprint=fp)
        rows = self._shape(ds, self._rows(resp.body, ds.get.row_path))
        return ConnectorResult(rows=rows[:1], fingerprint=fp)

    def aggregate(self, request: AggregateRequest) -> ConnectorResult:
        refuse_where(request)
        self._monitor.require_usable()
        ds = self._ds(request.dataset)
        self._check_filters(ds, request.filters)
        for g in request.group_by:
            if g not in ds.fields:
                raise InvalidRequest(f"unknown group field {g!r}")
        for m in request.metrics:
            if not _ALIAS.match(m.alias):
                raise InvalidRequest(f"bad alias {m.alias!r}")
            if m.field == "*":
                if m.fn != "count":
                    raise InvalidRequest("only count may use *")
            elif m.field not in ds.fields:
                raise InvalidRequest(f"unknown metric field {m.field!r}")
        cap = self._cfg.max_rows
        rows, more, fp = self._fetch(ds, request.filters, cap)
        partial = more or len(rows) > cap
        rows = rows[:cap]
        groups: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
        for r in rows:
            groups.setdefault(tuple(r[g] for g in request.group_by), []).append(r)
        out: list[dict[str, Any]] = []
        for gk in sorted(groups, key=lambda t: tuple(str(x) for x in t)):
            row: dict[str, Any] = dict(zip(request.group_by, gk, strict=True))
            for m in request.metrics:
                row[m.alias] = _metric(m.fn, m.field, groups[gk])
            out.append(row)
        limit = min(request.limit, cap)
        return ConnectorResult(
            rows=out[:limit], truncated=partial or len(out) > limit, fingerprint=fp
        )

    def dispose(self) -> None:
        if self._owned is not None:
            self._owned.close()


def _sortval(v: Any) -> tuple[int, int, Any]:
    if v is None:
        return (1, 0, 0)
    if isinstance(v, int | float) and not isinstance(v, bool):
        return (0, 0, v)
    return (0, 1, str(v))


def _metric(fn: str, field: str, rows: list[dict[str, Any]]) -> Any:
    if fn == "count" and field == "*":
        return len(rows)
    vals = [r[field] for r in rows if r.get(field) is not None]
    if fn == "count":
        return len(vals)
    nums = [v for v in vals if isinstance(v, int | float) and not isinstance(v, bool)]
    if fn in {"sum", "avg"}:
        if not nums:
            return None
        return round(sum(nums), 6) if fn == "sum" else round(sum(nums) / len(nums), 6)
    if not vals:
        return None
    try:
        return min(vals) if fn == "min" else max(vals)
    except TypeError:
        return None


def create_connector(
    config: dict[str, Any],
    *,
    audit: AuditSink,
    resolver: SecretResolver | None = None,
    transport: Callable[[HttpRequest], HttpResponse] | None = None,
    gate: PrivilegeGate | None = None,
    **kw: Any,
) -> RestJsonConnector:
    return RestJsonConnector(
        RestJsonConfig.model_validate(config),
        audit=audit,
        resolver=resolver,
        transport=transport,
        gate=gate,
        **kw,
    )
