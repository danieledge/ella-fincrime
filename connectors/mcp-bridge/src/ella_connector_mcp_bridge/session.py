"""The small session interface the bridge wraps, and the guards in front of it.

`McpSession` is all the bridge ever asks of an MCP client: handshake, list tools, call one
tool, read one resource. There is no method for prompts, sampling, completions or
subscriptions, so the bridge cannot send them. `GuardedSession` re-checks every call against
the allow-list; `check_outgoing` does the same for raw JSON-RPC methods on the wire.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from ella_connector_sdk import ReadOnlyViolation
from ella_domain import AuditSink

from .config import ServerConfig

# Methods the client may send. tools/call and resources/read are checked further below.
_ALWAYS = frozenset(
    {
        "initialize",
        "ping",
        "tools/list",
        "notifications/initialized",
        "notifications/cancelled",
    }
)


@dataclass(frozen=True)
class RemoteTool:
    """What a server claims about a tool. Every field is untrusted text."""

    name: str
    input_schema: dict[str, Any]
    description: str = ""
    annotations: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RemoteResult:
    content: list[dict[str, Any]]
    structured: Any = None
    is_error: bool = False


class McpSession(Protocol):
    async def open(self) -> None: ...
    async def list_tools(self) -> list[RemoteTool]: ...
    async def call_tool(self, name: str, arguments: dict[str, Any]) -> RemoteResult: ...
    async def read_resource(self, uri: str) -> list[dict[str, Any]]: ...
    async def close(self) -> None: ...


SessionFactory = Callable[[ServerConfig], McpSession]


def check_outgoing(
    method: str, params: dict[str, Any] | None, tools: frozenset[str], uris: frozenset[str]
) -> None:
    """Raise ReadOnlyViolation unless this JSON-RPC method may be sent to a server."""
    if method in _ALWAYS:
        return
    p = params or {}
    if method == "tools/call":
        name = p.get("name")
        if isinstance(name, str) and name in tools:
            return
        raise ReadOnlyViolation("tools/call for a tool that is not approved")
    if method == "resources/read":
        uri = p.get("uri")
        if isinstance(uri, str) and uri in uris:
            return
        raise ReadOnlyViolation("resources/read for a URI that is not approved")
    raise ReadOnlyViolation(f"JSON-RPC method {method!r} is not sent by this bridge")


class GuardedSession:
    """Layer in front of any session: only approved names and URIs get through."""

    def __init__(
        self,
        inner: McpSession,
        *,
        server_id: str,
        tools: frozenset[str],
        uris: frozenset[str],
        audit: AuditSink,
    ) -> None:
        self._inner = inner
        self._server = server_id
        self._tools = tools
        self._uris = uris
        self._audit = audit

    def _deny(self, what: str) -> ReadOnlyViolation:
        self._audit.record("mcp.denied", {"server": self._server, "what": what, "layer": "guard"})
        return ReadOnlyViolation(f"{what} is not approved")

    async def list_tools(self) -> list[RemoteTool]:
        return await self._inner.list_tools()

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> RemoteResult:
        if name not in self._tools:
            raise self._deny("tool call")
        return await self._inner.call_tool(name, arguments)

    async def read_resource(self, uri: str) -> list[dict[str, Any]]:
        if uri not in self._uris:
            raise self._deny("resource read")
        return await self._inner.read_resource(uri)

    async def close(self) -> None:
        await self._inner.close()
