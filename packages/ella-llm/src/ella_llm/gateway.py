"""Gateway mode: one endpoint, a model alias map, optional extra headers.

Owner decision 2026-12-06: the MVP is cloud-only and goes through the organisation's LLM
gateway, which decides routing. ELLA therefore talks to one base URL, asks for logical
aliases (`ella-reasoner`, `ella-fast`) and lets the gateway map them to whatever it serves.
The map in `aliases` is applied on the wire so the same configuration can also point at a
provider directly or at a local server (Ollama, vLLM) by changing `base_url` and `protocol`.

Configuration is TOML (or a dict). Credentials appear only as references:

    [gateway]
    protocol = "openai"                      # openai | anthropic
    base_url = "https://llm-gateway.internal/v1"
    api_key = "env://ELLA_GATEWAY_KEY"       # a reference, never a value
    structured_mode = "json_schema"          # openai only
    [gateway.headers]
    "x-workspace" = "env://ELLA_GATEWAY_WORKSPACE"
    [gateway.aliases]
    "ella-reasoner" = "model-name-the-gateway-routes-on"

    [deployments.reasoner]
    alias = "ella-reasoner"
    tier = "T1"
    region = "eu"
    retention = "zero"
    prompt_pack = "triage-draft/v1+ask/v1"
    pricing = { input_per_mtok = 2.0, output_per_mtok = 10.0 }

    [budget]
    per_run_usd = 0.50
    per_day_usd = 20.0
"""

from __future__ import annotations

import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from ella_connector_sdk.secretrefs import SecretResolver

from .anthropic import AnthropicChatModel
from .budget import BudgetPolicy, Pricing
from .errors import ConfigError
from .http import RetryPolicy, Timeouts
from .openai_compat import OpenAICompatibleChatModel
from .port import ChatModelPort
from .routing import Deployment


@dataclass(frozen=True)
class DeploymentConfig:
    id: str
    alias: str
    tier: str
    region: str = ""
    retention: str = "unbounded"
    prompt_pack: str = ""
    pricing: Pricing | None = None
    max_context_tokens: int | None = None


@dataclass(frozen=True)
class GatewayConfig:
    protocol: str
    base_url: str
    api_key_ref: str | None = None
    headers: dict[str, str] = field(default_factory=dict)
    aliases: dict[str, str] = field(default_factory=dict)
    query: dict[str, str] = field(default_factory=dict)
    structured_mode: str = "json_schema"
    max_tokens_param: str = "max_tokens"
    auth_header: str = "authorization"
    timeouts: Timeouts = field(default_factory=Timeouts)
    retry: RetryPolicy = field(default_factory=RetryPolicy)


@dataclass(frozen=True)
class LlmConfig:
    gateway: GatewayConfig
    deployments: dict[str, DeploymentConfig]
    budget: BudgetPolicy | None = None


def _req(d: Mapping[str, Any], key: str, where: str) -> Any:
    if key not in d:
        raise ConfigError(f"{where}: missing {key!r}")
    return d[key]


def parse_config(raw: Mapping[str, Any]) -> LlmConfig:
    g = _req(raw, "gateway", "config")
    if g.get("protocol", "openai") not in ("openai", "anthropic"):
        raise ConfigError("gateway.protocol must be 'openai' or 'anthropic'")
    for k in ("api_key", "api_key_ref"):
        v = g.get(k)
        if v is not None and not str(v).startswith(("env://", "file://")):
            raise ConfigError(
                "gateway.api_key must be a secret reference (env://NAME or file:///path), not a value"
            )
    gw = GatewayConfig(
        protocol=g.get("protocol", "openai"),
        base_url=_req(g, "base_url", "gateway"),
        api_key_ref=g.get("api_key") or g.get("api_key_ref"),
        headers=dict(g.get("headers", {})),
        aliases=dict(g.get("aliases", {})),
        query=dict(g.get("query", {})),
        structured_mode=g.get("structured_mode", "json_schema"),
        max_tokens_param=g.get("max_tokens_param", "max_tokens"),
        auth_header=g.get("auth_header", "authorization"),
        timeouts=Timeouts(**g.get("timeouts", {})),
        retry=RetryPolicy(**g.get("retry", {})),
    )
    deps: dict[str, DeploymentConfig] = {}
    for did, d in (raw.get("deployments") or {}).items():
        p = d.get("pricing")
        deps[did] = DeploymentConfig(
            id=did, alias=_req(d, "alias", f"deployments.{did}"), tier=_req(d, "tier", f"deployments.{did}"),
            region=d.get("region", ""), retention=d.get("retention", "unbounded"), prompt_pack=d.get("prompt_pack", ""),
            pricing=Pricing(**p) if p else None, max_context_tokens=d.get("max_context_tokens"),
        )  # fmt: skip
    b = raw.get("budget")
    return LlmConfig(gw, deps, BudgetPolicy(**b) if b else None)


def load_config(path: str | Path) -> LlmConfig:
    with open(path, "rb") as f:
        return parse_config(tomllib.load(f))


def build_model(
    cfg: LlmConfig,
    deployment_id: str,
    *,
    resolver: SecretResolver | None = None,
    client: httpx.Client | None = None,
    sleep: Callable[[float], None] | None = None,
) -> tuple[ChatModelPort, Deployment]:
    """The adapter and the `Deployment` (tier, region, retention) for one configured deployment."""
    d = cfg.deployments.get(deployment_id)
    if d is None:
        raise ConfigError(f"no deployment {deployment_id!r} in the configuration")
    g = cfg.gateway
    model: ChatModelPort
    if g.protocol == "anthropic":
        model = AnthropicChatModel(
            d.alias, base_url=g.base_url, api_key_ref=g.api_key_ref, headers=g.headers, aliases=g.aliases,
            query=g.query, pricing=d.pricing, timeouts=g.timeouts, retry=g.retry, resolver=resolver,
            client=client, sleep=sleep,
        )  # fmt: skip
        host = model.host
        provider = "gateway"
    else:
        model = OpenAICompatibleChatModel(
            g.base_url, d.alias, api_key_ref=g.api_key_ref, headers=g.headers, aliases=g.aliases, query=g.query,
            structured_mode=g.structured_mode,  # type: ignore[arg-type]
            max_tokens_param=g.max_tokens_param, auth_header=g.auth_header,  # type: ignore[arg-type]
            pricing=d.pricing, timeouts=g.timeouts, retry=g.retry, resolver=resolver, client=client, sleep=sleep,
        )  # fmt: skip
        host = model.host
        provider = "gateway"
    dep = Deployment(d.id, d.alias, d.tier, provider, host, d.region, d.retention, d.prompt_pack)  # type: ignore[arg-type]
    return model, dep
