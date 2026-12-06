"""Declarative configuration for one REST/JSON source.

Strict: unknown keys are errors, so a config cannot carry an HTTP method or any other knob
the connector does not implement. Credentials are secret references only. Validation errors
do not echo the submitted value.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import jmespath
import yaml
from ella_connector_sdk import HttpAuth, SecretRefStr
from jmespath.exceptions import JMESPathError
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")
# A scope or role that grants more than read. Whole words only, so "credit" does not match "edit".
WRITE_SCOPE = re.compile(
    r"(^|[:._/\-\s])(write|readwrite|manage|admin|delete|update|create|edit)([:._/\-\s]|$)|\*",
    re.IGNORECASE,
)


class _S(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


def _compile(expr: str) -> str:
    try:
        jmespath.compile(expr)
    except JMESPathError as e:
        raise ValueError("not a valid JMESPath expression") from e
    return expr


class FieldSpec(_S):
    path: str
    type: str = "string"

    _p = field_validator("path")(_compile)


def _path(v: str) -> str:
    if not v.startswith("/") or "?" in v or "#" in v or ".." in v or " " in v:
        raise ValueError("path must start with / and carry no query, fragment or ..")
    return v


class Pagination(_S):
    style: Literal["none", "offset", "page", "cursor", "link_header"] = "none"
    page_size: int = Field(default=100, ge=1, le=1000)
    max_pages: int = Field(default=10, ge=1, le=100)
    limit_param: str | None = "limit"
    offset_param: str = "offset"
    page_param: str = "page"
    start_page: int = Field(default=1, ge=0, le=1)
    cursor_param: str = "cursor"
    next_cursor_path: str | None = None

    @model_validator(mode="after")
    def _complete(self) -> Pagination:
        if self.style == "cursor":
            if not self.next_cursor_path:
                raise ValueError("cursor pagination needs next_cursor_path")
            _compile(self.next_cursor_path)
        return self


class ListEndpoint(_S):
    path: str
    query: dict[str, str] = {}  # filter field -> query parameter (equality only)
    static_query: dict[str, str] = {}
    rows_path: str = "@"
    pagination: Pagination = Pagination()
    side_effect_reviewed: bool = False

    _p = field_validator("path")(_path)
    _r = field_validator("rows_path")(_compile)


class GetEndpoint(_S):
    path: str  # contains {key} once
    row_path: str = "@"
    side_effect_reviewed: bool = False

    _r = field_validator("row_path")(_compile)

    @field_validator("path")
    @classmethod
    def _key_once(cls, v: str) -> str:
        _path(v)
        if v.count("{key}") != 1 or re.search(r"\{(?!key\})", v):
            raise ValueError("path must contain {key} exactly once and no other braces")
        return v


class NamedSearch(_S):
    """A POST that only reads. The reason is recorded in the manifest."""

    path: str
    reason: str = Field(min_length=10)
    body: dict[str, str] = {}  # filter field -> body key (equality and in)
    static_body: dict[str, str | int | float | bool] = {}
    rows_path: str = "@"
    side_effect_reviewed: bool = False

    _p = field_validator("path")(_path)
    _r = field_validator("rows_path")(_compile)


class Dataset(_S):
    key: str
    fields: dict[str, FieldSpec]
    list: ListEndpoint | None = None
    get: GetEndpoint | None = None
    search: NamedSearch | None = None

    @field_validator("fields", mode="before")
    @classmethod
    def _short_form(cls, v: Any) -> Any:
        if isinstance(v, dict):
            return {k: ({"path": x} if isinstance(x, str) else x) for k, x in v.items()}
        return v

    @model_validator(mode="after")
    def _consistent(self) -> Dataset:
        if not (self.list or self.get or self.search):
            raise ValueError("a dataset needs at least one endpoint")
        if any(not NAME.match(n) for n in self.fields):
            raise ValueError("field names must be simple identifiers")
        if self.key not in self.fields:
            raise ValueError("key must be one of the fields")
        mapped = list(self.list.query) if self.list else []
        mapped += list(self.search.body) if self.search else []
        if any(m not in self.fields for m in mapped):
            raise ValueError("query and body mappings must name declared fields")
        return self


class OAuth2ClientCredentials(_S):
    mode: Literal["oauth2_client_credentials"]
    token_url: str
    client_id: str
    client_secret_ref: SecretRefStr
    scopes: list[str] = []
    introspection_url: str | None = None  # RFC 7662; read once to learn the granted scopes


class PermissionsEndpoint(_S):
    """Optional "who am I" endpoint. Roles it returns are checked for write capability."""

    path: str
    roles_path: str
    side_effect_reviewed: bool = False

    _p = field_validator("path")(_path)
    _r = field_validator("roles_path")(_compile)


class RateLimit(_S):
    requests_per_second: float = Field(default=5.0, ge=0.05, le=100)
    burst: int = Field(default=5, ge=1, le=50)


class Retry(_S):
    max_attempts: int = Field(default=3, ge=1, le=6)
    base_delay_s: float = Field(default=0.5, ge=0.01, le=10)
    max_delay_s: float = Field(default=10.0, ge=0.01, le=60)  # also caps Retry-After


class RestJsonConfig(_S):
    instance: str = "default"
    base_url: str
    allowed_hosts: list[str] = Field(min_length=1)
    allow_insecure_http: bool = False  # synthetic and test servers only
    allow_link_local: bool = False
    allow_loopback: bool = False
    verify_tls: bool = True
    ca_bundle: str | None = None
    timeout_s: float = Field(default=10.0, gt=0, le=60)
    max_bytes: int = Field(default=2_000_000, ge=1_000, le=50_000_000)
    max_rows: int = Field(default=1000, ge=1, le=5000)
    classification: Literal["synthetic", "internal", "confidential"] = "internal"
    auth: HttpAuth | OAuth2ClientCredentials = HttpAuth()
    rate_limit: RateLimit = RateLimit()
    retry: Retry = Retry()
    permissions: PermissionsEndpoint | None = None
    datasets: dict[str, Dataset] = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent(self) -> RestJsonConfig:
        parts = urlsplit(self.base_url)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            raise ValueError("base_url must be an http(s) URL with a host")
        if parts.scheme == "http" and not self.allow_insecure_http:
            raise ValueError("base_url must be https unless allow_insecure_http is set")
        if parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError("base_url must not carry credentials, a query or a fragment")
        hosts = {h.lower() for h in self.allowed_hosts}
        if parts.hostname.lower() not in hosts:
            raise ValueError("base_url host must be on allowed_hosts")
        if any(not NAME.match(n) for n in self.datasets):
            raise ValueError("dataset names must be simple identifiers")
        if isinstance(self.auth, OAuth2ClientCredentials):
            t = urlsplit(self.auth.token_url)
            if t.scheme != "https" and not self.allow_insecure_http:
                raise ValueError("token_url must be https")
            if not t.hostname or t.hostname.lower() not in hosts:
                raise ValueError("token_url host must be on allowed_hosts")
            if self.auth.introspection_url:
                i = urlsplit(self.auth.introspection_url)
                if not i.hostname or i.hostname.lower() not in hosts:
                    raise ValueError("introspection_url host must be on allowed_hosts")
        return self

    @property
    def base_host(self) -> str:
        return (urlsplit(self.base_url).hostname or "").lower()


def load_config(source: str | Path) -> RestJsonConfig:
    """Load YAML from a path or a string."""
    text = (
        Path(source).read_text(encoding="utf-8")
        if isinstance(source, Path) or ("\n" not in str(source) and Path(str(source)).is_file())
        else str(source)
    )
    return RestJsonConfig.model_validate(yaml.safe_load(text))
