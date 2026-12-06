"""Metadata-provider mode: list the approved tools and their schemas. Nothing else.

Not part of the connector protocol. It reads the same allow-list and returns operator
descriptions, never server text, and it has no way to call a tool.
"""

from __future__ import annotations

from typing import Any

from .connector import McpBridgeConnector, strip_text


class McpMetadataProvider:
    def __init__(self, connector: McpBridgeConnector) -> None:
        self._c = connector

    def list_approved_tools(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for name, st in self._c._tools.items():
            out.append(
                {
                    "server": st.entry.server,
                    "tool": name,
                    "description": st.entry.description,
                    "status": st.status,
                    "schema_sha256": st.entry.schema_sha256,
                    "input_schema": strip_text(st.schema) if st.status == "callable" else None,
                    "attested_by": st.entry.attested_by,
                    "attested_at": st.entry.attested_at,
                }
            )
        return out
