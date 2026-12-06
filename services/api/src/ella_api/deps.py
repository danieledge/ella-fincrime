"""Wires the connectors, tools, stores and model together."""

from __future__ import annotations

from dataclasses import dataclass

from ella_audit import AuditLog
from ella_connector_file_drop import FileDropConnector
from ella_connector_sql_warehouse import SqlWarehouseConnector
from ella_domain import MemoryAudit
from ella_llm import ChatModelPort, FakeChatModel
from ella_synth import generate
from ella_tools import SqliteEvidenceLedger, ToolRuntime, build_triage_tools
from ella_tools.catalogue import TRIAGE_TOOLS

from .runstore import RunStore
from .settings import Settings


@dataclass
class Services:
    settings: Settings
    audit: AuditLog
    ledger: SqliteEvidenceLedger
    runs: RunStore
    files: FileDropConnector
    sql: SqlWarehouseConnector
    model: ChatModelPort
    live_tools: ToolRuntime
    replay_tools: ToolRuntime


def build_services(settings: Settings, model: ChatModelPort | None = None) -> Services:
    settings.store_dir.mkdir(parents=True, exist_ok=True)
    if not (settings.synth_dir / "warehouse.sqlite").exists():
        generate(settings.synth_dir, settings.synth_seed)
    audit = AuditLog(settings.store_dir / "audit.sqlite")
    ledger = SqliteEvidenceLedger(settings.store_dir / "evidence.sqlite")
    runs = RunStore(settings.store_dir / "runs.sqlite")
    files = FileDropConnector(settings.synth_dir / "feed", audit=audit)
    sql = SqlWarehouseConnector(settings.synth_dir / "warehouse.sqlite", audit=audit)
    specs = build_triage_tools(sql, files)
    allow = set(TRIAGE_TOOLS)
    return Services(
        settings=settings,
        audit=audit,
        ledger=ledger,
        runs=runs,
        files=files,
        sql=sql,
        model=model or FakeChatModel(),
        live_tools=ToolRuntime(specs, allow=allow, ledger=ledger, audit=audit),
        replay_tools=ToolRuntime(
            specs, allow=allow, ledger=ledger, audit=MemoryAudit(), replay=True
        ),
    )
