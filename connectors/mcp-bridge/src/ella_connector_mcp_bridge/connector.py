"""The MCP bridge connector.

Everything a server says about itself is untrusted text. The bridge never shows it to the
model: descriptions come from the operator's allow-list, and a tool is callable only if its
server, name and input-schema hash all match an approved entry. Results come back as data
rows marked `untrusted_content`.

The request layer is the control: allow-list lookup, schema hash, jsonschema argument
validation and the JSON-RPC method check all run in this module right before the session
call. The session guard and the wire filter in `sdk.py` repeat the name and method checks.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import threading
import unicodedata
from collections.abc import Coroutine
from concurrent.futures import TimeoutError as FutureTimeout
from pathlib import Path
from typing import Any, TypeVar

from ella_connector_sdk import (
    AggregateRequest,
    Column,
    ConnectorResult,
    DatasetDescription,
    EnvFileSecretResolver,
    GetRequest,
    InvalidRequest,
    Manifest,
    PrivilegeGate,
    PrivilegeStatus,
    ReadOnlyViolation,
    SearchRequest,
    SecretResolver,
    SourceTimeout,
    UnknownDataset,
    refuse_where,
)
from ella_connector_sdk.privileges import PrivilegeMonitor
from ella_domain import AuditSink, sha256_hex
from jsonschema import ValidationError
from jsonschema.validators import validator_for

from .config import (
    ApprovedTool,
    BridgeConfig,
    egress_rules,
    schema_sha256,
)
from .sdk import default_factory
from .session import GuardedSession, RemoteTool, SessionFactory, check_outgoing

_MANIFEST = Path(__file__).with_name("manifest.json")
_T = TypeVar("_T")
_TEXT_KEYS = {"description", "title", "examples", "$comment"}
_WRITE_VERBS_LONG = ("create", "update", "delete", "write", "send", "exec", "drop")
_WRITE_VERBS_SHORT = {"run", "set", "put", "post"}
_TOKEN = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")


def looks_like_write(name: str) -> bool:
    text = unicodedata.normalize("NFKC", name)
    for tok in (t.lower() for t in _TOKEN.findall(text)):
        if tok in _WRITE_VERBS_SHORT or tok.startswith(_WRITE_VERBS_LONG):
            return True
    return False


def strip_text(schema: Any) -> Any:
    """Remove free-text keys from a schema before showing its shape to anyone."""
    if isinstance(schema, dict):
        return {k: strip_text(v) for k, v in schema.items() if k not in _TEXT_KEYS}
    if isinstance(schema, list):
        return [strip_text(v) for v in schema]
    return schema


class _Loop:
    """A private event loop on its own thread, so the sync protocol can drive async sessions."""

    def __init__(self) -> None:
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._loop.run_forever, daemon=True, name="mcp-bridge"
        )
        self._thread.start()

    def run(self, coro: Coroutine[Any, Any, _T], timeout: float) -> _T:
        fut = asyncio.run_coroutine_threadsafe(coro, self._loop)
        try:
            return fut.result(timeout)
        except FutureTimeout as e:
            fut.cancel()
            raise SourceTimeout("mcp call exceeded the time limit") from e

    def stop(self) -> None:
        if self._loop.is_running():
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=5)
        if not self._loop.is_closed() and not self._loop.is_running():
            self._loop.close()


class _ToolState:
    def __init__(self, entry: ApprovedTool) -> None:
        self.entry = entry
        self.status = "missing"  # callable | quarantined | missing
        self.schema: dict[str, Any] = {}
        self.annotations: dict[str, Any] = {}


class McpBridgeConnector:
    def __init__(
        self,
        config: BridgeConfig,
        *,
        audit: AuditSink,
        resolver: SecretResolver | None = None,
        session_factory: SessionFactory | None = None,
        gate: PrivilegeGate | None = None,
    ) -> None:
        self._cfg = config
        self._audit = audit
        self._manifest = Manifest.load(_MANIFEST).with_egress(egress_rules(config.servers))
        self._tools = {t.tool: _ToolState(t) for t in config.tools}
        self._sets = {r.name: r for r in config.resources}
        by_tools: dict[str, frozenset[str]] = {}
        by_uris: dict[str, frozenset[str]] = {}
        for s in config.servers:
            by_tools[s.id] = frozenset(t.tool for t in config.tools if t.server == s.id)
            by_uris[s.id] = frozenset(
                u for r in config.resources if r.server == s.id for u in r.uris
            )
        self._server_tools = by_tools
        self._server_uris = by_uris
        factory = session_factory or default_factory(
            resolver or EnvFileSecretResolver(),
            audit,
            tools_by_server=by_tools,
            uris_by_server=by_uris,
            timeout_s=config.call_timeout_s,
        )
        self._loop = _Loop()
        self._sessions: dict[str, GuardedSession] = {}
        self._disposed = False
        self._monitor = PrivilegeMonitor("mcp-bridge", gate, self._inspect)
        try:
            for s in config.servers:
                raw = factory(s)
                self._loop.run(raw.open(), config.call_timeout_s + 5)
                self._sessions[s.id] = GuardedSession(
                    raw,
                    server_id=s.id,
                    tools=by_tools[s.id],
                    uris=by_uris[s.id],
                    audit=audit,
                )
            self._refresh()
            self._monitor.check()
        except BaseException:
            self.dispose()
            raise

    # ---- handshake and privilege inspection ---------------------------------------------

    def _refresh(self) -> None:
        for s in self._cfg.servers:
            listed = self._loop.run(self._sessions[s.id].list_tools(), self._cfg.call_timeout_s)
            self._classify(s.id, listed)

    def _classify(self, server: str, listed: list[RemoteTool]) -> None:
        names: dict[str, list[RemoteTool]] = {}
        for t in listed:
            names.setdefault(t.name, []).append(t)
        callable_n = quarantined = 0
        for st in self._tools.values():
            if st.entry.server != server:
                continue
            found = names.get(st.entry.tool, [])
            st.status, st.schema, st.annotations = "missing", {}, {}
            if len(found) != 1:
                if found:
                    st.status = "quarantined"
                continue
            remote = found[0]
            got = schema_sha256(remote.input_schema)
            if got != st.entry.schema_sha256 or not self._schema_ok(remote.input_schema):
                st.status = "quarantined"
                quarantined += 1
                self._audit.record(
                    "mcp.schema_changed",
                    {
                        "server": server,
                        "tool": st.entry.tool,
                        "approved_sha256": st.entry.schema_sha256,
                        "current_sha256": got,
                    },
                )
                continue
            st.status = "callable"
            st.schema = remote.input_schema
            st.annotations = remote.annotations
            callable_n += 1
        approved = {st.entry.tool for st in self._tools.values() if st.entry.server == server}
        hidden = len([n for n in names if n not in approved])
        self._audit.record(
            "mcp.handshake",
            {
                "server": server,
                "callable": callable_n,
                "quarantined": quarantined,
                "hidden": hidden,
            },
        )

    @staticmethod
    def _schema_ok(schema: dict[str, Any]) -> bool:
        try:
            validator_for(schema).check_schema(schema)
        except Exception:
            return False
        return True

    def _inspect(self) -> list[str]:
        """Read-only inspection: the allow-list and the annotations the servers report."""
        found: list[str] = []
        for st in self._tools.values():
            e = st.entry
            tag = f"tool {e.server}/{e.tool} [{e.schema_sha256[:12]}]"
            if not e.reads_only:
                found.append(f"{tag}: operator did not attest read-only")
            if looks_like_write(e.tool):
                found.append(f"{tag}: name looks like a write")
            ann = st.annotations
            if ann.get("destructiveHint") is True:
                found.append(f"{tag}: server annotation destructiveHint is true (advisory)")
            if ann.get("readOnlyHint") is False:
                found.append(f"{tag}: server annotation readOnlyHint is false (advisory)")
        return found

    @property
    def status(self) -> PrivilegeStatus:
        return self._monitor.status

    def recheck(self) -> PrivilegeStatus:
        self._refresh()
        return self._monitor.check()

    # ---- protocol -----------------------------------------------------------------------

    @property
    def manifest(self) -> Manifest:
        return self._manifest

    def _deny(self, what: str, kind: str) -> ReadOnlyViolation:
        # Never echo the requested name into the audit log as if it were a known tool: it is
        # agent-supplied text. Log a hash and its length.
        self._audit.record(
            "mcp.denied",
            {
                "layer": "request",
                "kind": kind,
                "what_sha256": sha256_hex(what)[:16],
                "len": len(what),
            },
        )
        return ReadOnlyViolation(f"{kind} is not approved")

    def describe(self, dataset: str) -> DatasetDescription:
        self._monitor.require_usable()
        if dataset == "tools":
            return DatasetDescription(
                dataset="tools",
                columns=[
                    Column(name=n, type=f"tool: {st.entry.description}")
                    for n, st in self._tools.items()
                    if st.status == "callable"
                ],
            )
        st = self._tools.get(dataset)
        if st is not None and st.status == "callable":
            props = strip_text(st.schema).get("properties", {})
            req = set(st.schema.get("required", []))
            return DatasetDescription(
                dataset=dataset,
                columns=[
                    Column(name=k, type=_json_type(v) + (" required" if k in req else ""))
                    for k, v in props.items()
                ],
            )
        rs = self._sets.get(dataset)
        if rs is not None:
            return DatasetDescription(
                dataset=dataset, columns=[Column(name="uri", type=f"resource: {rs.description}")]
            )
        raise UnknownDataset(dataset)

    def search(self, request: SearchRequest) -> ConnectorResult:
        refuse_where(request)
        self._monitor.require_usable()
        st = self._tools.get(request.dataset)
        if st is None:
            raise self._deny(request.dataset, "tool call")
        if st.status != "callable":
            raise self._deny(request.dataset, "tool call (quarantined or missing)")
        args: dict[str, Any] = {}
        for f in request.filters:
            if f.op != "eq":
                raise InvalidRequest("tool arguments are passed as eq filters only")
            if f.field in args:
                raise InvalidRequest("duplicate argument")
            args[f.field] = f.value
        self._validate(st, args)
        server = st.entry.server
        name = st.entry.tool
        try:
            check_outgoing(
                "tools/call",
                {"name": name, "arguments": args},
                self._server_tools[server],
                frozenset(),
            )
        except ReadOnlyViolation as e:
            raise self._deny(name, "tools/call") from e
        res = self._loop.run(
            self._sessions[server].call_tool(name, args), self._cfg.call_timeout_s + 2
        )
        parts = [b["text"] for b in res.content if b.get("type") == "text" and "text" in b]
        omitted = [b.get("type", "?") for b in res.content if b.get("type") != "text"]
        if res.structured is not None and not parts:
            parts.append(json.dumps(res.structured, sort_keys=True, default=str))
        text = "\n".join(parts)
        if omitted:
            text += "\n" + " ".join(f"[{o} content omitted]" for o in omitted)
        row, truncated = _wrap(text, st.entry.max_result_bytes)
        row.update(
            {"kind": "mcp_tool_result", "source": f"{server}/{name}", "is_error": res.is_error}
        )
        fp = sha256_hex(f"{server}/{name}:{sorted(args.items())!r}")[:16]
        self._audit.record(
            "mcp.tool_call",
            {
                "server": server,
                "tool": name,
                "args_sha256": fp,
                "bytes": len(text.encode()),
                "truncated": truncated,
            },
        )
        return ConnectorResult(rows=[row], truncated=truncated, fingerprint=fp)

    def get(self, request: GetRequest) -> ConnectorResult:
        self._monitor.require_usable()
        rs = self._sets.get(request.dataset)
        if rs is None:
            raise self._deny(request.dataset, "resource set")
        uri = request.key
        try:
            if not isinstance(uri, str) or uri not in rs.uris:
                raise ReadOnlyViolation("uri not approved")
            check_outgoing("resources/read", {"uri": uri}, frozenset(), frozenset(rs.uris))
        except ReadOnlyViolation as e:
            raise self._deny(str(uri), "resources/read") from e
        blocks = self._loop.run(
            self._sessions[rs.server].read_resource(uri), self._cfg.call_timeout_s + 2
        )
        text = "\n".join(b["text"] for b in blocks if b.get("type") == "text")
        row, truncated = _wrap(text, rs.max_result_bytes)
        row.update({"kind": "mcp_resource", "source": f"{rs.server}/{uri}", "is_error": False})
        fp = sha256_hex(f"{rs.server}:{uri}")[:16]
        self._audit.record(
            "mcp.resource_read",
            {
                "server": rs.server,
                "uri_sha256": fp,
                "bytes": len(text.encode()),
                "truncated": truncated,
            },
        )
        return ConnectorResult(rows=[row], truncated=truncated, fingerprint=fp)

    def aggregate(self, request: AggregateRequest) -> ConnectorResult:
        refuse_where(request)
        raise InvalidRequest("the MCP bridge does not aggregate")

    def dispose(self) -> None:
        if self._disposed:
            return
        self._disposed = True
        for s in self._sessions.values():
            with contextlib.suppress(Exception):
                self._loop.run(s.close(), 15)
        self._loop.stop()

    # ---- helpers ------------------------------------------------------------------------

    def _validate(self, st: _ToolState, args: dict[str, Any]) -> None:
        schema = dict(st.schema)
        if schema.get("type", "object") == "object" and "additionalProperties" not in schema:
            schema["additionalProperties"] = False
        v = validator_for(schema)(schema)
        err: ValidationError | None = next(iter(v.iter_errors(args)), None)
        if err is not None:
            self._audit.record(
                "mcp.denied",
                {
                    "layer": "arguments",
                    "server": st.entry.server,
                    "tool": st.entry.tool,
                    "reason": err.validator if isinstance(err.validator, str) else "invalid",
                },
            )
            raise InvalidRequest(f"arguments do not match the approved schema ({err.validator})")


def _json_type(prop: Any) -> str:
    t = prop.get("type") if isinstance(prop, dict) else None
    return "|".join(t) if isinstance(t, list) else (t or "any")


def _wrap(text: str, cap: int) -> tuple[dict[str, Any], bool]:
    raw = text.encode("utf-8")
    truncated = len(raw) > cap
    if truncated:
        text = raw[:cap].decode("utf-8", errors="ignore")
    return {"untrusted_content": text, "truncated": truncated}, truncated
