"""Capability probe: what an endpoint and model can actually do, measured once and cached.

Declared capabilities are not trusted (docs/privacy-llm-boundary.md 4.2). The probe makes three
tiny calls: a forced tool call, JSON mode, and schema-constrained output. Context length
cannot be measured by sending a huge prompt (that costs money and tests the gateway's limits
more than the model's), so it comes from the provider's metadata when the endpoint serves it,
else from configuration, else it is reported as unknown. Results are cached in a JSON file
under the platform's store directory, keyed by endpoint host, alias and the provider's model id,
and expire after `ttl_s` (a week by default).
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from ella_domain import sha256_hex

from .errors import LlmError
from .port import ChatMessage, ChatModelPort, ChatRequest, ToolDef
from .structured import generate_structured

_ECHO = ToolDef("echo", "Return the given word.", {
    "type": "object", "properties": {"word": {"type": "string"}}, "required": ["word"],
    "additionalProperties": False,
})  # fmt: skip
_SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}


@dataclass(frozen=True)
class Capabilities:
    tool_calling: bool
    json_mode: bool
    json_schema: bool
    max_context_tokens: int | None
    context_source: str  # provider | declared | unknown
    provider_model: str
    probed_at: float


class CapabilityProbe:
    def __init__(
        self,
        model: ChatModelPort,
        cache_path: str | Path,
        *,
        endpoint_key: str,
        declared_context: int | None = None,
        context_lookup: Callable[[], int | None] | None = None,
        ttl_s: float = 7 * 86400,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._m = model
        self._path = Path(cache_path)
        self._ep = endpoint_key
        self._declared = declared_context
        self._lookup = context_lookup
        self._ttl = ttl_s
        self._clock = clock

    def _key(self) -> str:
        return sha256_hex(f"{self._ep}|{self._m.model_id}")[:24]

    def _load(self) -> dict[str, dict[str, object]]:
        try:
            data = json.loads(self._path.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def cached(self) -> Capabilities | None:
        row = self._load().get(self._key())
        if row is None:
            return None
        try:
            caps = Capabilities(**row)  # type: ignore[arg-type]
        except TypeError:
            return None
        return caps if self._clock() - caps.probed_at <= self._ttl else None

    def probe(self, *, force: bool = False) -> Capabilities:
        if not force and (c := self.cached()) is not None:
            return c
        provider_model = ""

        def attempt(fn: Callable[[], bool]) -> bool:
            try:
                return fn()
            except (LlmError, ValueError):
                return False

        def tool() -> bool:
            nonlocal provider_model
            r = self._m.complete(ChatRequest(
                (ChatMessage("user", "Call the echo tool with the word ping."),),
                tools=(_ECHO,), tool_choice="required", response_format="text", max_tokens=64,
            ))  # fmt: skip
            provider_model = r.provider_model or provider_model
            return any(c.name == "echo" and c.valid and "word" in c.arguments for c in r.tool_calls)

        def jmode() -> bool:
            r = self._m.complete(ChatRequest(
                (ChatMessage("user", 'Reply with the JSON object {"ok": true}.'),), max_tokens=64
            ))  # fmt: skip
            return isinstance(json.loads(r.content), dict)

        def jschema() -> bool:
            generate_structured(
                self._m,
                ChatRequest((ChatMessage("user", "Set ok to true."),), max_tokens=64),
                _SCHEMA,
            )
            return True

        ctx = self._lookup() if self._lookup else None
        src = "provider" if ctx else ("declared" if self._declared else "unknown")
        caps = Capabilities(
            attempt(tool), attempt(jmode), attempt(jschema), ctx or self._declared, src,
            provider_model, self._clock(),
        )  # fmt: skip
        data = self._load()
        data[self._key()] = asdict(caps)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(data, indent=1, sort_keys=True))
        return caps
