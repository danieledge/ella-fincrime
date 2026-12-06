"""Connector configuration. Credentials are secret references; nothing here holds a value."""

from __future__ import annotations

from typing import Literal
from urllib.parse import urlsplit

from ella_connector_sdk import HttpAuth, InvalidRequest
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .scope import validate_scope


class SearchIndexConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    base_url: str
    indices: list[str]  # scope patterns, e.g. ["alerts-*", "transactions-*"]
    auth: HttpAuth = HttpAuth()
    product: Literal["auto", "elasticsearch", "opensearch"] = "auto"
    verify_tls: bool = True
    ca_bundle: str | None = None
    allow_loopback: bool = False  # for a local container only
    allow_insecure_http: bool = False  # for a local container only
    timeout_s: float = Field(default=10, gt=0, le=60)
    page_size: int = Field(default=500, ge=1, le=5000)
    tiebreaker_field: str = "_id"
    side_effects_enabled: list[Literal["pit"]] = []
    # Treat a cluster where privileges cannot be inspected as read-only. Without this the
    # connector reports "cannot verify" as a finding that an administrator must acknowledge.
    attest_read_only: bool = False
    # OpenSearch only: role name -> exported role definition, for roles the account cannot read.
    role_definitions: dict[str, dict[str, object]] = {}

    @field_validator("indices")
    @classmethod
    def _scope(cls, v: list[str]) -> list[str]:
        try:
            return list(validate_scope(v))
        except InvalidRequest as e:
            raise ValueError(str(e)) from None

    @model_validator(mode="after")
    def _url(self) -> SearchIndexConfig:
        parts = urlsplit(self.base_url)
        if not parts.hostname or parts.scheme not in {"http", "https"}:
            raise ValueError("base_url must be an http(s) URL with a host")
        if parts.username or parts.password or parts.query:
            raise ValueError("base_url must not carry credentials or a query")
        if parts.scheme == "http" and not self.allow_insecure_http:
            raise ValueError("http is refused unless allow_insecure_http is set")
        return self

    @property
    def host(self) -> str:
        return urlsplit(self.base_url).hostname or ""
