"""Connector configuration. Credentials are references; nothing secret is stored here."""

from __future__ import annotations

import re
from typing import Literal

from ella_connector_sdk import SecretRefStr
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
_HOSTISH = re.compile(r"^[A-Za-z0-9_.\-\\]{1,253}$")


class _Cfg(BaseModel):
    # hide_input_in_errors keeps a literal password pasted into password_ref out of the
    # validation error text.
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class DatasetSpec(_Cfg):
    schema_name: str = Field(alias="schema", pattern=_IDENT.pattern)
    table: str = Field(pattern=_IDENT.pattern)
    key: str = Field(pattern=_IDENT.pattern)

    @property
    def qualified(self) -> str:
        return f"{self.schema_name}.{self.table}"


class SqlServerConfig(_Cfg):
    host: str
    port: int = Field(default=1433, ge=1, le=65535)
    database: str = Field(pattern=_IDENT.pattern)
    username: str = Field(pattern=r"^[A-Za-z0-9_.@\\\-]{1,128}$")
    password_ref: SecretRefStr
    datasets: dict[str, DatasetSpec] = Field(min_length=1)
    driver: Literal["tds", "odbc"] = "tds"
    odbc_driver: str = Field(
        default="ODBC Driver 18 for SQL Server", pattern=r"^[A-Za-z0-9 ._\-]{1,80}$"
    )
    tls_cafile: str | None = None
    allow_plaintext: bool = False  # tds driver without TLS; for local test containers only
    trust_server_certificate: bool = False  # odbc driver only
    read_uncommitted: bool = False
    lock_timeout_ms: int = Field(default=2000, ge=0, le=60_000)
    timeout_s: float | None = Field(default=None, gt=0, le=60)
    max_rows: int | None = Field(default=None, ge=1, le=5000)
    application_name: str = Field(default="ella-readonly", pattern=r"^[A-Za-z0-9 _\-]{1,64}$")

    @field_validator("host")
    @classmethod
    def _host(cls, v: str) -> str:
        if not _HOSTISH.match(v):
            raise ValueError("not a host name")
        return v

    @field_validator("datasets")
    @classmethod
    def _names(cls, v: dict[str, DatasetSpec]) -> dict[str, DatasetSpec]:
        for name in v:
            if not _IDENT.match(name):
                raise ValueError("dataset names are plain identifiers")
        return v

    @model_validator(mode="after")
    def _tls(self) -> SqlServerConfig:
        if self.driver == "tds" and not self.tls_cafile and not self.allow_plaintext:
            raise ValueError("tds driver needs tls_cafile, or allow_plaintext for a test server")
        return self

    @property
    def allowed_tables(self) -> frozenset[str]:
        return frozenset(d.qualified.lower() for d in self.datasets.values())
