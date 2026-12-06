"""Bridge configuration. Strict models; credentials are secret references only.

Nothing here accepts a value from an agent. The command, arguments and environment of a
stdio server, and the URL and auth of an HTTP server, come from the operator's file.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from ella_connector_sdk import EgressRule, HttpAuth, SecretRefStr
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_BAD_ENV_PREFIXES = ("LD_", "DYLD_")
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class _Cfg(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


def schema_sha256(schema: dict[str, Any]) -> str:
    """Hash of the canonical JSON form of a tool's input schema."""
    text = json.dumps(schema, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def _check_env_name(name: str) -> str:
    if not _ENV_NAME.match(name) or name.startswith(_BAD_ENV_PREFIXES):
        raise ValueError("bad environment variable name")
    return name


class StdioServer(_Cfg):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,40}$")
    transport: Literal["stdio"] = "stdio"
    # Absolute path, or a bare name looked up only in `search_dirs`. Never run through a shell.
    command: str = Field(min_length=1, max_length=512)
    args: list[str] = []
    cwd: str | None = None
    search_dirs: list[str] = []
    env_passthrough: list[str] = []
    env_fixed: dict[str, str] = {}
    env_refs: dict[str, SecretRefStr] = {}

    @field_validator("command")
    @classmethod
    def _command(cls, v: str) -> str:
        if "\0" in v or "\n" in v:
            raise ValueError("bad command")
        return v

    @field_validator("args")
    @classmethod
    def _args(cls, v: list[str]) -> list[str]:
        if any("\0" in a for a in v):
            raise ValueError("bad argument")
        return v

    @field_validator("search_dirs")
    @classmethod
    def _dirs(cls, v: list[str]) -> list[str]:
        if any(not d.startswith("/") for d in v):
            raise ValueError("search_dirs must be absolute")
        return v

    @model_validator(mode="after")
    def _shape(self) -> StdioServer:
        if not self.command.startswith("/") and ("/" in self.command or not self.search_dirs):
            raise ValueError("command must be an absolute path or a bare name with search_dirs")
        for n in [*self.env_passthrough, *self.env_fixed, *self.env_refs]:
            _check_env_name(n)
        return self


class HttpServer(_Cfg):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,40}$")
    transport: Literal["streamable_http"] = "streamable_http"
    url: str
    allow_hosts: list[str] = []
    auth: HttpAuth = HttpAuth()
    allow_loopback: bool = False
    allow_link_local: bool = False
    verify_tls: bool | str = True  # False is refused below; a string is a CA bundle path

    @field_validator("url")
    @classmethod
    def _url(cls, v: str) -> str:
        p = urlsplit(v)
        if p.scheme not in {"http", "https"} or not p.hostname or p.username or p.password:
            raise ValueError("url must be http(s) with a host and no credentials")
        if p.query or p.fragment:
            raise ValueError("url must not carry a query or fragment")
        if p.scheme == "http" and p.hostname not in _LOCAL_HOSTS:
            raise ValueError("plain http is allowed for loopback only")
        return v

    @model_validator(mode="after")
    def _hosts(self) -> HttpServer:
        if self.verify_tls is False:
            raise ValueError("TLS verification cannot be turned off")
        if self.host not in {h.lower() for h in self.allow_hosts} and self.allow_hosts:
            raise ValueError("url host is not in allow_hosts")
        return self

    @property
    def host(self) -> str:
        return (urlsplit(self.url).hostname or "").lower()

    @property
    def hosts(self) -> frozenset[str]:
        return frozenset({self.host, *(h.lower() for h in self.allow_hosts)})


ServerConfig = Annotated[StdioServer | HttpServer, Field(discriminator="transport")]


class ApprovedTool(_Cfg):
    server: str
    tool: str = Field(min_length=1, max_length=128)
    schema_sha256: str
    description: str = Field(min_length=1, max_length=600)  # operator-written, shown to the model
    reads_only: bool  # the operator's attestation; false is a privilege finding, not a valid read
    attested_by: str = Field(min_length=1, max_length=120)
    attested_at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    max_result_bytes: int = Field(default=64_000, ge=1_000, le=5_000_000)

    @field_validator("schema_sha256")
    @classmethod
    def _hash(cls, v: str) -> str:
        if not _SHA256.match(v):
            raise ValueError("schema_sha256 must be 64 lowercase hex characters")
        return v


class ApprovedResources(_Cfg):
    server: str
    name: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    uris: list[str] = Field(min_length=1)  # exact URIs; no patterns
    description: str = Field(min_length=1, max_length=600)
    reads_only: bool
    attested_by: str = Field(min_length=1, max_length=120)
    attested_at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    max_result_bytes: int = Field(default=64_000, ge=1_000, le=5_000_000)


class BridgeConfig(_Cfg):
    servers: list[ServerConfig] = Field(min_length=1)
    tools: list[ApprovedTool] = []
    resources: list[ApprovedResources] = []
    call_timeout_s: float = Field(default=20.0, gt=0, le=60)

    @model_validator(mode="after")
    def _refs(self) -> BridgeConfig:
        ids = [s.id for s in self.servers]
        if len(set(ids)) != len(ids):
            raise ValueError("server ids must be unique")
        entries: list[ApprovedTool | ApprovedResources] = [*self.tools, *self.resources]
        for item in entries:
            if item.server not in ids:
                raise ValueError("an allow-list entry names an unknown server")
        names = [t.tool for t in self.tools]
        if len(set(names)) != len(names):
            raise ValueError("approved tool names must be unique across servers")
        sets = [r.name for r in self.resources]
        if len(set(sets)) != len(sets) or set(sets) & set(names):
            raise ValueError("resource set names must be unique and differ from tool names")
        return self


def egress_rules(servers: list[ServerConfig]) -> list[EgressRule]:
    """One rule per HTTP server: its endpoint only. JSON-RPC rides on POST, so each carries a reason."""
    rules: list[EgressRule] = []
    for s in servers:
        if isinstance(s, HttpServer):
            path = urlsplit(s.url).path or "/"
            rules.append(
                EgressRule(
                    id=f"mcp-{s.id}",
                    host=s.host,
                    methods=["GET", "POST"],
                    path=re.escape(path),
                    read_endpoint=True,
                    reason=(
                        "MCP streamable HTTP carries JSON-RPC over POST. The method filter sends "
                        "only initialize, tools/list, tools/call for approved tools and "
                        "resources/read for approved URIs."
                    ),
                )
            )
    return rules
