"""Pieces both adapters share."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

import httpx
from ella_connector_sdk.secretrefs import Secret, SecretResolver

from .credentials import Redactor, resolve_key
from .http import RetryPolicy, Timeouts, Transport
from .port import ToolCall

_REF = re.compile(r"^(env|file)://")


@dataclass
class Endpoint:
    """Where a model is served and how to talk to it. Holds references, not secrets."""

    base_url: str
    api_key_ref: str | None = None  # env://NAME or file:///path; None for a local server
    headers: dict[str, str] = field(default_factory=dict)  # values may be secret references
    aliases: dict[str, str] = field(default_factory=dict)  # our alias -> the name on the wire
    query: dict[str, str] = field(default_factory=dict)  # e.g. api-version for Azure

    def wire_name(self, alias: str) -> str:
        return self.aliases.get(alias, alias)


def build_transport(
    ep: Endpoint,
    auth: Callable[[Secret | None], dict[str, str]],
    *,
    resolver: SecretResolver | None,
    client: httpx.Client | None,
    timeouts: Timeouts,
    retry: RetryPolicy,
    sleep: Callable[[float], None] | None,
) -> Transport:
    redact = Redactor()
    key = resolve_key(ep.api_key_ref, resolver) if ep.api_key_ref else None
    extra: dict[str, str | Secret] = {}
    for k, v in ep.headers.items():
        if _REF.match(v):
            s = resolve_key(v, resolver)
            redact.add(s)
            extra[k] = s
        else:
            extra[k] = v
    if key is not None:
        redact.add(key)

    def headers() -> dict[str, str]:
        out = {k: (v.reveal() if isinstance(v, Secret) else v) for k, v in extra.items()}
        out.update(auth(key))
        return out

    return Transport(
        base_url=ep.base_url, headers=headers, redact=redact, timeouts=timeouts, retry=retry,
        client=client, sleep=sleep,
    )  # fmt: skip


def with_query(path: str, query: Mapping[str, str]) -> str:
    return path + ("?" + urlencode(dict(query)) if query else "")


def parse_args(raw: Any) -> tuple[dict[str, Any], bool]:
    if isinstance(raw, dict):
        return raw, True
    if isinstance(raw, str):
        try:
            val = json.loads(raw) if raw.strip() else {}
        except ValueError:
            return {}, False
        if isinstance(val, dict):
            return val, True
    return {}, False


def make_tool_call(call_id: str, name: str, raw: Any) -> ToolCall:
    args, ok = parse_args(raw)
    return ToolCall(call_id, name, args, ok)
