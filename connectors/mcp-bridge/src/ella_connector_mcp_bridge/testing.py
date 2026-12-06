"""In-process fake session for tests. Records everything that reaches it."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .config import ServerConfig, schema_sha256
from .session import RemoteResult, RemoteTool

Handler = Callable[[dict[str, Any]], RemoteResult]


class FakeSession:
    def __init__(
        self,
        tools: list[RemoteTool],
        handlers: dict[str, Handler] | None = None,
        resources: dict[str, str] | None = None,
    ) -> None:
        self.tools = tools
        self.handlers = handlers or {}
        self.resources = resources or {}
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.reads: list[str] = []
        self.opened = False
        self.closed = False

    async def open(self) -> None:
        self.opened = True

    async def list_tools(self) -> list[RemoteTool]:
        return list(self.tools)

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> RemoteResult:
        self.calls.append((name, arguments))
        h = self.handlers.get(name)
        return h(arguments) if h else RemoteResult([{"type": "text", "text": "ok"}])

    async def read_resource(self, uri: str) -> list[dict[str, Any]]:
        self.reads.append(uri)
        return [{"type": "text", "text": self.resources.get(uri, "")}]

    async def close(self) -> None:
        self.closed = True


def factory_for(sessions: dict[str, FakeSession]) -> Callable[[ServerConfig], FakeSession]:
    return lambda cfg: sessions[cfg.id]


def tool(name: str, schema: dict[str, Any] | None = None, **kw: Any) -> RemoteTool:
    return RemoteTool(name, schema or {"type": "object", "properties": {}}, **kw)


__all__ = ["FakeSession", "factory_for", "schema_sha256", "tool"]
