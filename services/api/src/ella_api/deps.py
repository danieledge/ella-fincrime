"""Wires the connectors, tools, stores and model together."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from ella_audit import AuditLog
from ella_concepts import (
    Actor,
    ConceptDef,
    ConceptRegistry,
    ConceptStore,
    load_seed,
)
from ella_connector_file_drop import FileDropConnector
from ella_connector_sdk import (
    AggregateRequest,
    Metric,
    Predicate,
    PrivilegeGate,
    ReadOnlyConnector,
    SearchRequest,
)
from ella_connector_sql_warehouse import SqlWarehouseConnector
from ella_domain import MemoryAudit
from ella_llm import ChatModelPort, FakeChatModel, ScriptedAskModel
from ella_orchestration.tokens import TokenVault
from ella_synth import generate
from ella_tools import Budget, SqliteEvidenceLedger, ToolRuntime, build_triage_tools
from ella_tools.catalogue import TRIAGE_TOOLS
from ella_tools.query import (
    QUERY_TOOLS,
    HandleStore,
    PersistentTokenVault,
    SemanticModel,
    build_query_tools,
    synthetic_model,
)

from . import registry
from .acks import SqliteAckStore
from .askstore import AskStore
from .freetext import FreeTextSetup, build_free_text
from .managed import ManagedConnector
from .runstore import RunStore
from .settings import Settings
from .workstore import WorkStore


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
    ask_model: ChatModelPort = field(default_factory=ScriptedAskModel)
    vault: PersistentTokenVault | None = None
    handles: HandleStore | None = None
    registry: ConceptRegistry | None = None
    semantic: SemanticModel | None = None
    ask_runs: AskStore | None = None
    ask_live: ToolRuntime | None = None
    ask_replay: ToolRuntime | None = None
    as_of: str = ""
    work: WorkStore | None = None
    free_text: FreeTextSetup | None = None
    shadow: Any | None = None  # ella_discovery.ShadowService, set when discovery is installed

    def new_triage_vault(self) -> TokenVault:
        """A triage vault under this deployment's free-text gate."""
        v = TokenVault()
        if self.free_text is not None:
            v.free_text_gate = self.free_text.gate
        return v


def build_services(
    settings: Settings, model: ChatModelPort | None = None, ask_model: ChatModelPort | None = None
) -> Services:
    free_text = build_free_text(settings)  # before anything is created: a bad file stops here
    settings.store_dir.mkdir(parents=True, exist_ok=True)
    if not (settings.synth_dir / "warehouse.sqlite").exists():
        generate(settings.synth_dir, settings.synth_seed)
    audit = AuditLog(settings.store_dir / "audit.sqlite")
    ledger = SqliteEvidenceLedger(settings.store_dir / "evidence.sqlite")
    runs = RunStore(settings.store_dir / "runs.sqlite")
    work = WorkStore(settings.store_dir / "work.sqlite")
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
    svc = Services(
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
        ask_model=ask_model or ScriptedAskModel(),
        work=work,
        free_text=free_text,
    )
    _build_ask(svc)
    return svc


SYSTEM_AUTHOR = Actor("system:seed-author", frozenset({"investigator"}))
SYSTEM_APPROVER = Actor("system:seed-approver", frozenset({"admin"}))
ASK_BUDGET = Budget(max_result_bytes=400_000, max_calls=20)  # room for a 500-row page
SEED_CONCEPTS = ("wholesale_customer", "recent", "high_risk_country")


def _build_ask(svc: Services) -> None:
    """Ask-path stores and tools. Skipped, quietly, when the source has no customer data."""
    s = svc.settings
    sql = svc.sql
    model = synthetic_model()
    try:
        for ds in model.datasets:
            sql.describe(ds)
    except Exception:
        return
    store_dir = s.store_dir
    vault = PersistentTokenVault(store_dir / "tokens.sqlite")
    if svc.free_text is not None:
        vault.free_text_gate = svc.free_text.gate
    _register_tokens(sql, vault)

    def counter(entity: str, pred: Predicate) -> int:
        res = sql.aggregate(
            AggregateRequest(
                dataset=entity, metrics=[Metric(fn="count", field="*", alias="n")], where=pred
            )
        )
        return int(res.rows[0]["n"]) if res.rows else 0

    registry = ConceptRegistry(
        ConceptStore(store_dir / "concepts.sqlite"), svc.audit, fields=model.fields, counter=counter
    )
    _seed(registry, svc.audit)
    if s.demo_concepts:
        _seed_demo(registry, svc.audit)
    specs = build_query_tools(sql)
    allow = set(QUERY_TOOLS)
    svc.vault, svc.registry, svc.semantic = vault, registry, model
    svc.handles = HandleStore(store_dir / "handles.sqlite", vault, ttl_s=s.handle_ttl_s)
    svc.ask_runs = AskStore(store_dir / "ask.sqlite")
    svc.ask_live = ToolRuntime(
        specs, allow=allow, ledger=svc.ledger, audit=svc.audit, budget=ASK_BUDGET
    )
    svc.ask_replay = ToolRuntime(
        specs, allow=allow, ledger=svc.ledger, audit=MemoryAudit(), replay=True, budget=ASK_BUDGET
    )
    svc.as_of = s.as_of or (
        "2026-06-30" if s.search_index_config is None else datetime.now(UTC).date().isoformat()
    )


def _register_tokens(sql: ReadOnlyConnector, vault: PersistentTokenVault) -> None:
    cust = sql.search(SearchRequest(dataset="customers", limit=1000)).rows
    vault.register("PERSON", [r["customer_id"] for r in cust])
    vault.register("NAME", [r["name"] for r in cust if r.get("name")])
    acc = sql.search(SearchRequest(dataset="accounts", limit=1000)).rows
    vault.register("ACCT", [r["account_id"] for r in acc])
    cps = sql.aggregate(
        AggregateRequest(
            dataset="transactions",
            group_by=["counterparty_id", "counterparty_name"],
            metrics=[Metric(fn="count", field="*", alias="n")],
            limit=1000,
        )
    ).rows
    vault.register("MERCHANT", [r["counterparty_id"] for r in cps])
    vault.register("NAME", [r["counterparty_name"] for r in cps if r.get("counterparty_name")])


DEMO_GOLD = (
    ("gold_member", "gold member", ["W1"]),
    ("gold_tier", "gold tier", ["W2"]),
)


def _seed_demo(registry: ConceptRegistry, audit: AuditLog) -> None:
    """Two approved concepts that both answer to "gold", so a question about gold customers has
    to ask which one is meant. For local demos and the browser tests only."""
    for cid, label, codes in DEMO_GOLD:
        if any(c.definition.id == cid for c in registry.store.all()):
            continue
        d = ConceptDef.model_validate(
            {
                "id": cid, "entity": "customers", "label": label, "synonyms": ["gold"],
                "owner": "group:segment-data-owners",
                "expr": {"in": {"field": "segment_code", "values": codes}},
            }
        )  # fmt: skip
        cv = registry.create_draft(SYSTEM_AUTHOR, d, "shared")
        registry.submit(SYSTEM_AUTHOR, d.id, cv.version)
        registry.approve(SYSTEM_APPROVER, d.id, cv.version)
        audit.record("concept.seeded", {"concept": cv.ref, "demo": True})


def _seed(registry: ConceptRegistry, audit: AuditLog) -> None:
    for name in SEED_CONCEPTS:
        if any(c.definition.id == name for c in registry.store.all()):
            continue
        d = load_seed(name)
        cv = registry.create_draft(SYSTEM_AUTHOR, d, "shared")
        registry.submit(SYSTEM_AUTHOR, d.id, cv.version)
        registry.approve(SYSTEM_APPROVER, d.id, cv.version)
        audit.record("concept.seeded", {"concept": cv.ref})
