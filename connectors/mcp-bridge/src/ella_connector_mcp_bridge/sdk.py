"""Adapter from the official MCP Python SDK (MIT) to `McpSession`.

Transports are built here and nowhere else, from operator configuration only. The session
runs inside one background task so the SDK's task-bound context managers open and close
in the same task.
"""

from __future__ import annotations

import asyncio
import os
import shutil
from contextlib import AsyncExitStack
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
from ella_connector_sdk import (
    ConnectorError,
    EgressDenied,
    EgressPolicy,
    EnvFileSecretResolver,
    ReadOnlyViolation,
    SecretResolver,
    SsrfPolicy,
    build_auth_headers,
)
from ella_domain import AuditSink
from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.message import SessionMessage

from .config import HttpServer, ServerConfig, StdioServer, egress_rules
from .session import RemoteResult, RemoteTool, check_outgoing

# The SDK adds these to every child's environment. Each one is overwritten with a fixed value
# unless the operator passes it through by name.
_SDK_DEFAULTS_FIXED = {
    "PATH": "/nonexistent",
    "HOME": "/nonexistent",
    "SHELL": "/bin/false",
    "LOGNAME": "",
    "USER": "",
    "TERM": "dumb",
}
_MAX_PAGES = 20


def resolve_command(cfg: StdioServer) -> str:
    """Absolute path, or a bare name found in the operator's search_dirs only."""
    if cfg.command.startswith("/"):
        path: str | None = cfg.command
    else:
        path = shutil.which(cfg.command, path=os.pathsep.join(cfg.search_dirs))
    if not path or not Path(path).is_file() or not os.access(path, os.X_OK):
        raise ConnectorError(f"stdio server {cfg.id}: command not found or not executable")
    return path


def build_child_env(
    cfg: StdioServer, resolver: SecretResolver, parent: dict[str, str] | None = None
) -> dict[str, str]:
    """The environment the child gets. Nothing from the parent except named pass-throughs."""
    parent_env = os.environ if parent is None else parent
    env = dict(_SDK_DEFAULTS_FIXED)
    for name in cfg.env_passthrough:
        if name in parent_env:
            env[name] = parent_env[name]
    env.update(cfg.env_fixed)
    for name, ref in cfg.env_refs.items():
        env[name] = resolver.resolve(ref).reveal()
    return env


class _FilteredWrite:
    """Wraps the SDK's write stream. Anything not on the method allow-list is refused."""

    def __init__(
        self,
        inner: Any,
        *,
        tools: frozenset[str],
        uris: frozenset[str],
        audit: AuditSink,
        server: str,
    ) -> None:
        self._inner = inner
        self._tools = tools
        self._uris = uris
        self._audit = audit
        self._server = server

    async def send(self, item: SessionMessage) -> None:
        root = item.message.root
        method = getattr(root, "method", None)
        if method is not None:
            try:
                check_outgoing(method, getattr(root, "params", None), self._tools, self._uris)
            except ReadOnlyViolation as e:
                self._audit.record(
                    "mcp.denied",
                    {"server": self._server, "what": method, "layer": "wire", "reason": str(e)},
                )
                raise
        await self._inner.send(item)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    async def __aenter__(self) -> _FilteredWrite:
        await self._inner.__aenter__()
        return self

    async def __aexit__(self, *exc: Any) -> Any:
        return await self._inner.__aexit__(*exc)


class SdkSession:
    def __init__(
        self,
        cfg: ServerConfig,
        *,
        resolver: SecretResolver,
        audit: AuditSink,
        tools: frozenset[str],
        uris: frozenset[str],
        timeout_s: float,
    ) -> None:
        self._cfg = cfg
        self._resolver = resolver
        self._audit = audit
        self._tools = tools
        self._uris = uris
        self._timeout = timeout_s
        self._session: ClientSession | None = None
        self._task: asyncio.Task[None] | None = None
        self._ready = asyncio.Event()
        self._stop = asyncio.Event()
        self._error: str | None = None

    # ---- lifecycle ----------------------------------------------------------------------

    async def open(self) -> None:
        self._task = asyncio.create_task(self._run())
        await self._ready.wait()
        if self._error:
            raise ConnectorError(f"mcp server {self._cfg.id}: {self._error}")

    async def close(self) -> None:
        self._stop.set()
        if self._task:
            try:
                await asyncio.wait_for(self._task, 10)
            except (TimeoutError, asyncio.CancelledError, Exception):
                self._task.cancel()

    async def _refuse_sampling(self, *_: Any) -> types.ErrorData:
        self._audit.record(
            "mcp.server_request_refused", {"server": self._cfg.id, "kind": "sampling"}
        )
        return types.ErrorData(code=types.INVALID_REQUEST, message="not supported")

    async def _refuse_elicitation(self, *_: Any) -> types.ErrorData:
        self._audit.record(
            "mcp.server_request_refused", {"server": self._cfg.id, "kind": "elicitation"}
        )
        return types.ErrorData(code=types.INVALID_REQUEST, message="not supported")

    async def _refuse_roots(self, *_: Any) -> types.ErrorData:
        self._audit.record("mcp.server_request_refused", {"server": self._cfg.id, "kind": "roots"})
        return types.ErrorData(code=types.INVALID_REQUEST, message="not supported")

    async def _run(self) -> None:
        try:
            async with AsyncExitStack() as stack:
                if isinstance(self._cfg, StdioServer):
                    devnull = stack.enter_context(open(os.devnull, "w"))  # noqa: SIM115
                    params = StdioServerParameters(
                        command=resolve_command(self._cfg),
                        args=list(self._cfg.args),
                        env=build_child_env(self._cfg, self._resolver),
                        cwd=self._cfg.cwd,
                    )
                    read, write = await stack.enter_async_context(stdio_client(params, devnull))
                else:
                    read, write, _ = await stack.enter_async_context(self._http_transport(stack))
                filtered = _FilteredWrite(
                    write,
                    tools=self._tools,
                    uris=self._uris,
                    audit=self._audit,
                    server=self._cfg.id,
                )
                session = ClientSession(
                    read,
                    filtered,  # type: ignore[arg-type]
                    read_timeout_seconds=timedelta(seconds=self._timeout),
                    sampling_callback=self._refuse_sampling,  # type: ignore[arg-type]
                    elicitation_callback=self._refuse_elicitation,  # type: ignore[arg-type]
                    list_roots_callback=self._refuse_roots,  # type: ignore[arg-type]
                )
                await stack.enter_async_context(session)
                await session.initialize()
                self._session = session
                self._ready.set()
                await self._stop.wait()
        except BaseException as e:
            # Only the type: exception text can carry URLs or header values.
            self._error = type(e).__name__
            if isinstance(e, asyncio.CancelledError):
                raise
        finally:
            self._ready.set()

    def _http_transport(self, stack: AsyncExitStack) -> Any:
        cfg = self._cfg
        if not isinstance(cfg, HttpServer):
            raise ConnectorError("not an http server")
        headers, secrets = build_auth_headers(cfg.auth, self._resolver)
        del secrets
        ssrf = SsrfPolicy(
            allow_hosts=cfg.hosts,
            allow_link_local=cfg.allow_link_local,
            allow_loopback=cfg.allow_loopback,
        )
        policy = EgressPolicy(egress_rules([cfg]))
        audit, sid = self._audit, cfg.id

        async def hook(request: httpx.Request) -> None:
            try:
                policy.check(request.method, str(request.url), request.headers)
                ssrf.check_host(request.url.host)
            except EgressDenied as e:
                audit.record(
                    "egress.denied", {"connector": "mcp-bridge", "server": sid, "reason": e.reason}
                )
                raise

        client = httpx.AsyncClient(
            headers=headers,
            timeout=httpx.Timeout(self._timeout, read=self._timeout),
            verify=cfg.verify_tls,
            follow_redirects=False,
            trust_env=False,
            event_hooks={"request": [hook]},
        )
        return _http_ctx(stack, client, cfg.url)

    # ---- calls --------------------------------------------------------------------------

    def _live(self) -> ClientSession:
        if self._session is None:
            raise ConnectorError("mcp session is not open")
        return self._session

    async def list_tools(self) -> list[RemoteTool]:
        out: list[RemoteTool] = []
        cursor: str | None = None
        for _ in range(_MAX_PAGES):
            res = await self._live().list_tools(cursor)
            for t in res.tools:
                out.append(
                    RemoteTool(
                        t.name,
                        dict(t.inputSchema),
                        t.description or "",
                        t.annotations.model_dump() if t.annotations else {},
                    )
                )
            cursor = res.nextCursor
            if not cursor:
                break
        return out

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> RemoteResult:
        res = await self._live().call_tool(name, arguments)
        blocks: list[dict[str, Any]] = [
            {"type": c.type, "text": c.text}
            if isinstance(c, types.TextContent)
            else {"type": c.type}
            for c in res.content
        ]
        return RemoteResult(blocks, res.structuredContent, bool(res.isError))

    async def read_resource(self, uri: str) -> list[dict[str, Any]]:
        res = await self._live().read_resource(uri)  # type: ignore[arg-type]
        return [
            {"type": "text", "text": c.text}
            if isinstance(c, types.TextResourceContents)
            else {"type": "blob"}
            for c in res.contents
        ]


class _http_ctx:
    """Async context manager that owns the httpx client and the SDK transport together."""

    def __init__(self, stack: AsyncExitStack, client: httpx.AsyncClient, url: str) -> None:
        self._client = client
        self._url = url
        self._cm: Any = None

    async def __aenter__(self) -> Any:
        self._cm = streamable_http_client(
            self._url, http_client=self._client, terminate_on_close=False
        )
        return await self._cm.__aenter__()

    async def __aexit__(self, *exc: Any) -> Any:
        try:
            return await self._cm.__aexit__(*exc)
        finally:
            await self._client.aclose()


def default_factory(
    resolver: SecretResolver | None,
    audit: AuditSink,
    *,
    tools_by_server: dict[str, frozenset[str]],
    uris_by_server: dict[str, frozenset[str]],
    timeout_s: float,
) -> Any:
    res = resolver or EnvFileSecretResolver()

    def make(cfg: ServerConfig) -> SdkSession:
        return SdkSession(
            cfg,
            resolver=res,
            audit=audit,
            tools=tools_by_server.get(cfg.id, frozenset()),
            uris=uris_by_server.get(cfg.id, frozenset()),
            timeout_s=timeout_s,
        )

    return make


__all__ = ["SdkSession", "build_child_env", "default_factory", "resolve_command"]
