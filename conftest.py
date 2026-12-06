"""Shared fixtures. Tests run with no network and no API key."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest
from ella_synth import World, generate

for _var in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "LANGSMITH_API_KEY", "LANGCHAIN_API_KEY"):
    os.environ.pop(_var, None)
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture(scope="session")
def world(tmp_path_factory: pytest.TempPathFactory) -> World:
    return generate(tmp_path_factory.mktemp("synth"), seed=7)


class Rig:
    """Real connectors over the synthetic world, a fresh ledger and audit log per test."""

    def __init__(self, world: World, tmp: Path, allow: set[str] | None = None) -> None:
        from ella_audit import AuditLog
        from ella_connector_file_drop import FileDropConnector
        from ella_connector_sql_warehouse import SqlWarehouseConnector
        from ella_domain import MemoryAudit
        from ella_tools import SqliteEvidenceLedger, ToolRuntime, build_triage_tools
        from ella_tools.catalogue import TRIAGE_TOOLS

        self.tmp = tmp
        self.audit = AuditLog(tmp / "audit.sqlite")
        self.ledger = SqliteEvidenceLedger(tmp / "evidence.sqlite")
        self.sql = SqlWarehouseConnector(world.warehouse, audit=self.audit)
        self.files = FileDropConnector(world.feed_dir, audit=self.audit)
        specs = build_triage_tools(self.sql, self.files)
        allowed = allow if allow is not None else set(TRIAGE_TOOLS)
        self.live = ToolRuntime(specs, allow=allowed, ledger=self.ledger, audit=self.audit)
        self.replay = ToolRuntime(
            specs, allow=allowed, ledger=self.ledger, audit=MemoryAudit(), replay=True
        )


@pytest.fixture
def rig(world: World, tmp_path: Path) -> Rig:
    return Rig(world, tmp_path)
