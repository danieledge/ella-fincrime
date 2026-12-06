"""Wires the connectors, tools, stores and model together."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from ella_audit import AuditLog
from ella_connector_file_drop import FileDropConnector
from ella_connector_sdk import PrivilegeGate, ReadOnlyConnector
from ella_connector_sql_warehouse import SqlWarehouseConnector
from ella_domain import MemoryAudit
from ella_llm import ChatModelPort, FakeChatModel
from ella_synth import generate
from ella_tools import SqliteEvidenceLedger, ToolRuntime, build_triage_tools
from ella_tools.catalogue import TRIAGE_TOOLS

from . import registry
from .acks import SqliteAckStore
from .managed import ManagedConnector
from .runstore import RunStore
from .settings import Settings


@dataclass
class Services:
    settings: Settings
    audit: AuditLog
    ledger: SqliteEvidenceLedger
    runs: RunStore
    files: ReadOnlyConnector
    sql: ReadOnlyConnector
    gate: PrivilegeGate
    model: ChatModelPort
    live_tools: ToolRuntime
    replay_tools: ToolRuntime
    connectors: dict[str, ReadOnlyConnector] = field(default_factory=dict)


def build_services(settings: Settings, model: ChatModelPort | None = None) -> Services:
    settings.store_dir.mkdir(parents=True, exist_ok=True)
    if not (settings.synth_dir / "warehouse.sqlite").exists():
        generate(settings.synth_dir, settings.synth_seed)
    audit = AuditLog(settings.store_dir / "audit.sqlite")
    ledger = SqliteEvidenceLedger(settings.store_dir / "evidence.sqlite")
    runs = RunStore(settings.store_dir / "runs.sqlite")
    gate = PrivilegeGate(
        SqliteAckStore(settings.store_dir / "acks.sqlite"),
        audit,
        ttl_days=settings.privilege_ttl_days,
    )
    files: ReadOnlyConnector
    sql: ReadOnlyConnector
    if settings.search_index_config is not None:
        # Demo and production path: alerts, customers and transactions all come from the index.
        index_cfg = json.loads(settings.search_index_config.read_text(encoding="utf-8"))
        index = ManagedConnector(
            lambda: registry.create("search-index", index_cfg, audit=audit, gate=gate)
        )
        files = sql = index
        connectors: dict[str, ReadOnlyConnector] = {"search-index": index}
    else:
        feed, wh = settings.synth_dir / "feed", settings.synth_dir / "warehouse.sqlite"
        files = ManagedConnector(lambda: FileDropConnector(feed, audit=audit, gate=gate))
        sql = ManagedConnector(lambda: SqlWarehouseConnector(wh, audit=audit, gate=gate))
        connectors = {"file-drop": files, "sql-warehouse": sql}
    specs = build_triage_tools(sql, files)
    allow = set(TRIAGE_TOOLS)
    return Services(
        settings=settings,
        audit=audit,
        ledger=ledger,
        runs=runs,
        files=files,
        sql=sql,
        gate=gate,
        connectors=connectors,
        model=model or FakeChatModel(),
        live_tools=ToolRuntime(specs, allow=allow, ledger=ledger, audit=audit),
        replay_tools=ToolRuntime(
            specs, allow=allow, ledger=ledger, audit=MemoryAudit(), replay=True
        ),
    )
