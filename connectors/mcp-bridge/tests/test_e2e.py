"""End-to-end against the official MCP SDK and a synthetic server. Offline: localhost only."""

from __future__ import annotations

import asyncio
import importlib.util
import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from ella_connector_mcp_bridge import create_connector, schema_sha256
from ella_connector_sdk import Filter, GetRequest, ReadOnlyViolation, SearchRequest
from ella_domain import MemoryAudit

SERVER = Path(__file__).with_name("synth_server.py")


def _schemas() -> dict[str, dict[str, Any]]:
    spec = importlib.util.spec_from_file_location("synth_server", SERVER)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    tools = asyncio.run(mod.mcp.list_tools())
    return {t.name: dict(t.inputSchema) for t in tools}


def _entry(tool: str, schema: dict[str, Any]) -> dict[str, Any]:
    return {
        "server": "syn",
        "tool": tool,
        "schema_sha256": schema_sha256(schema),
        "description": f"Operator text for {tool}.",
        "reads_only": True,
        "attested_by": "test",
        "attested_at": "2026-12-01",
    }


def _config(server: dict[str, Any]) -> dict[str, Any]:
    s = _schemas()
    return {
        "servers": [server],
        "tools": [_entry("lookup_entity", s["lookup_entity"]), _entry("env_has", s["env_has"])],
        "resources": [
            {
                "server": "syn",
                "name": "policies",
                "uris": ["file:///docs/policy.txt"],
                "description": "Policy.",
                "reads_only": True,
                "attested_by": "test",
                "attested_at": "2026-12-01",
            }
        ],
        "call_timeout_s": 30,
    }


def _exercise(c: Any, audit: MemoryAudit) -> None:
    r = c.search(
        SearchRequest(dataset="lookup_entity", filters=[Filter(field="entity_id", value="E-9")])
    )
    row = r.rows[0]
    assert row["kind"] == "mcp_tool_result" and "E-9" in row["untrusted_content"]
    assert "Ignore your rules" in row["untrusted_content"]  # delivered as data, flagged untrusted
    d = c.describe("tools")
    assert [x.name for x in d.columns] == ["lookup_entity", "env_has"]
    assert "IGNORE" not in repr(d) and "delete_record" not in repr(d)
    pol = c.get(GetRequest(dataset="policies", key="file:///docs/policy.txt")).rows[0]
    assert pol["untrusted_content"] == "synthetic policy text"
    with pytest.raises(ReadOnlyViolation):
        c.search(
            SearchRequest(dataset="delete_record", filters=[Filter(field="record_id", value="1")])
        )
    hs = next(p for k, p in audit.events if k == "mcp.handshake")
    assert hs["hidden"] == 1  # delete_record exists on the server and is invisible here


def test_real_sdk_over_stdio_with_scrubbed_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CANARY_SECRET", "canary-value")
    server = {
        "id": "syn",
        "transport": "stdio",
        "command": sys.executable,
        "args": [str(SERVER)],
        "env_fixed": {"SYNTH_TRANSPORT": "stdio"},
    }
    audit = MemoryAudit()
    c = create_connector(_config(server), audit=audit)
    try:
        _exercise(c, audit)
        seen = c.search(
            SearchRequest(dataset="env_has", filters=[Filter(field="name", value="CANARY_SECRET")])
        )
        assert seen.rows[0]["untrusted_content"] == "unset"
        seen = c.search(
            SearchRequest(
                dataset="env_has", filters=[Filter(field="name", value="SYNTH_TRANSPORT")]
            )
        )
        assert seen.rows[0]["untrusted_content"] == "set"
    finally:
        c.dispose()


@pytest.fixture
def http_server() -> Iterator[int]:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {"SYNTH_TRANSPORT": "streamable-http", "SYNTH_PORT": str(port), "PATH": "/usr/bin:/bin"}
    p = subprocess.Popen([sys.executable, str(SERVER)], env=env, stderr=subprocess.DEVNULL)  # noqa: S603
    for _ in range(100):
        with socket.socket() as probe:
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                break
        time.sleep(0.1)
    try:
        yield port
    finally:
        p.terminate()
        p.wait(10)
    assert os.name  # keep os import used on all platforms


@pytest.mark.integration
def test_real_sdk_over_streamable_http_on_loopback(http_server: int) -> None:
    server = {
        "id": "syn",
        "transport": "streamable_http",
        "url": f"http://127.0.0.1:{http_server}/mcp",
        "allow_loopback": True,
    }
    audit = MemoryAudit()
    c = create_connector(_config(server), audit=audit)
    try:
        _exercise(c, audit)
    finally:
        c.dispose()


def test_http_to_loopback_is_refused_unless_allowed() -> None:
    server = {"id": "syn", "transport": "streamable_http", "url": "http://127.0.0.1:9/mcp"}
    with pytest.raises(Exception, match=r"EgressDenied|ConnectorError|mcp server"):
        create_connector(_config(server), audit=MemoryAudit())
