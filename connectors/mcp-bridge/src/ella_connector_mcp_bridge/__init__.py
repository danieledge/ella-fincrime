"""Read-only bridge to operator-approved MCP server tools."""

from __future__ import annotations

from typing import Any

from ella_connector_sdk import PrivilegeGate, SecretResolver
from ella_domain import AuditSink

from .config import BridgeConfig, schema_sha256
from .connector import McpBridgeConnector
from .metadata import McpMetadataProvider
from .session import McpSession, RemoteResult, RemoteTool, SessionFactory


def create_connector(
    config: dict[str, Any],
    *,
    audit: AuditSink,
    resolver: SecretResolver | None = None,
    session_factory: SessionFactory | None = None,
    gate: PrivilegeGate | None = None,
) -> McpBridgeConnector:
    return McpBridgeConnector(
        BridgeConfig.model_validate(config),
        audit=audit,
        resolver=resolver,
        session_factory=session_factory,
        gate=gate,
    )


__all__ = [
    "BridgeConfig",
    "McpBridgeConnector",
    "McpMetadataProvider",
    "McpSession",
    "RemoteResult",
    "RemoteTool",
    "SessionFactory",
    "create_connector",
    "schema_sha256",
]
