"""Exploration for the API: the configured source, its own vault and handle store, and the runs.

Exploration keeps its vault and handles apart from the ask path's. A source nobody has modelled
registers whatever it tokenises, including short codes, and those must not start rewriting the
answers of the modelled path. Concepts promoted from exploration are kept in their own registry
for the same reason: they are written over the source's own table and column names.

A run is a thread. Its events are scrubbed and stored as they happen; the stream reads the store,
so a live view and a replay are the same thing.
"""

from __future__ import annotations

import logging
import threading
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from ella_concepts import (
    Actor,
    ConceptDef,
    ConceptRegistry,
    ConceptStore,
    ConceptVersion,
)
from ella_concepts.compiler import compile_concept
from ella_connector_sdk import (
    AggregateRequest,
    Metric,
    Predicate,
    ReadOnlyConnector,
    WriteCapabilityDetected,
)
from ella_connector_sql_warehouse import SqlWarehouseConnector
from ella_domain import canonical_json
from ella_explore import (
    EXPLORATORY_LABEL,
    AskPathBackend,
    Entitlements,
    ExploreLoop,
    Refused,
    RunRecord,
    RunStore,
    SchemaCache,
    Shared,
    SqliteExploreSource,
    promote_finding,
)
from ella_explore.demo import build_demo_bank, scripted_model
from ella_explore.hunt import Draft, NoDraft, SourceModel, draft_for, run_hunt, source_model
from ella_explore.usecases import use_cases
from ella_llm import ChatModelPort
from ella_tools import ToolRuntime
from ella_tools.query import (
    QUERY_TOOLS,
    HandleStore,
    PersistentTokenVault,
    build_query_tools,
    infer_schema,
)

from .auth import Principal
from .deps import ASK_BUDGET, Services
from .explorestore import ExploreStore
from .managed import ManagedConnector

log = logging.getLogger("ella.explore")

ModelFactory = Callable[[str], ChatModelPort]  # use case id -> a model for one run
MAX_RUNNING = 3
KEEPALIVE_S = 10.0
DEFAULT_OWNER = "group:fc-policy"


class ExploreUnavailable(Exception):
    """Exploration is not configured, or its source is blocked. The message is safe to show."""


class ExploreNotFound(Exception):
    pass


class ExploreConflict(Exception):
    pass


@dataclass
class _Source:
    name: str
    path: Path
    explore: SqliteExploreSource | None
    blocked: str = ""


class ExploreService:
    def __init__(self, svc: Services, model_factory: ModelFactory | None = None) -> None:
        s = svc.settings
        self.svc = svc
        demo_key: dict[str, Any] | None = None
        if s.explore_db is not None:
            path = s.explore_db
        else:
            bank = build_demo_bank(s.data_dir / "explore-demo")
            path, demo_key = bank.db, bank.key
        store_dir = s.store_dir
        try:
            src = _Source(
                s.explore_source,
                path,
                SqliteExploreSource(s.explore_source, path, audit=svc.audit, gate=svc.gate),
            )
        except WriteCapabilityDetected:
            src = _Source(
                s.explore_source,
                path,
                None,
                "the account can write to this source; an administrator has to review it",
            )
        self.source = src
        self.vault = PersistentTokenVault(store_dir / "explore_tokens.sqlite")
        if svc.free_text is not None:
            self.vault.free_text_gate = svc.free_text.gate
        self.handles = HandleStore(
            store_dir / "explore_handles.sqlite", self.vault, ttl_s=s.handle_ttl_s
        )
        self.schema = SchemaCache()
        self.store = ExploreStore(store_dir / "explore.sqlite")
        self.records = RunStore(store_dir / "explore_runs")
        self._concepts = ConceptStore(store_dir / "explore_concepts.sqlite")
        self._lock = threading.Lock()
        self._governed: tuple[SourceModel, ReadOnlyConnector, ConceptRegistry, ToolRuntime] | None
        self._governed = None
        self.as_of = s.as_of or "2026-06-30"
        self._factory = model_factory or self._default_factory(demo_key)

    def _default_factory(self, demo_key: dict[str, Any] | None) -> ModelFactory:
        s = self.svc.settings
        if s.explore_model == "claude-cli":
            # development only: the adapter refuses unless ELLA_DEV_CLAUDE_CLI=1 as well
            from ella_explore.dev.claude_cli import ClaudeCliChatModel

            ClaudeCliChatModel(model=s.explore_cli_model or None)  # fail at start, not mid-run
            return lambda _uc: ClaudeCliChatModel(model=s.explore_cli_model or None)
        if s.explore_model == "scripted" and demo_key is not None:
            key = demo_key
            return lambda uc: scripted_model(
                uc, s.explore_source, key, delay_s=s.explore_scripted_delay_s
            )

        def none(_uc: str) -> ChatModelPort:
            raise ExploreUnavailable(
                "no model is configured for exploration of this source (the scripted model only "
                "knows the synthetic demo database)"
            )

        return none

    # ---- sources and runs ------------------------------------------------------------------
    def sources(self) -> list[dict[str, Any]]:
        src = self.source
        out: dict[str, Any] = {"name": src.name, "kind": "sql", "modelled": False}
        if src.explore is None:
            return [{**out, "state": "blocked", "detail": src.blocked, "objects": None}]
        return [
            {
                **out,
                "state": "read_only",
                "detail": "opened read-only; no write access was found",
                "objects": len(src.explore.objects()),
            }
        ]

    def _require_source(self, name: str) -> SqliteExploreSource:
        if name != self.source.name:
            raise ExploreNotFound("there is no source of that name")
        if self.source.explore is None:
            raise ExploreUnavailable(self.source.blocked)
        return self.source.explore

    def own(self, run_id: str, who: Principal) -> dict[str, Any]:
        run = self.store.run(run_id)
        # Someone else's run looks the same as a missing one, so ids cannot be probed.
        if run is None or not (who.is_admin or run["owner"] == who.subject):
            if run is not None:
                self.svc.audit.record(
                    "auth.forbidden",
                    {"subject": who.subject, "path": "explore", "run_id": run_id},
                )
            raise ExploreNotFound("run not found")
        return run

    def start(
        self, who: Principal, *, source: str, use_case: str, question: str | None
    ) -> dict[str, Any]:
        src = self._require_source(source)
        uc = use_cases().get(use_case)
        if uc is None:
            raise ExploreNotFound("there is no use case of that name")
        text = (question or "").strip() or uc.question
        model = self._factory(use_case)
        with self._lock:
            if self.store.running(who.subject):
                raise ExploreConflict("you already have a run in progress")
            if self.store.running() >= MAX_RUNNING:
                raise ExploreConflict("too many runs are in progress; try again shortly")
            run_id = "ex-" + uuid.uuid4().hex[:12]
            # the typed question may name somebody: it is stored and sent as tokens
            stored = str(self.vault.scrub({"question": text})["question"])
            self.store.add_run(run_id, who.subject, source, use_case, stored, model.model_id)
        self.svc.audit.record(
            "explore.requested",
            {"run_id": run_id, "by": who.subject, "source": source, "use_case": use_case},
        )

        def emit(_kind: str, event: dict[str, Any]) -> None:
            self.store.append(run_id, self._clean(event))

        def work() -> None:
            status = "failed"
            try:
                loop = ExploreLoop(
                    model=model,
                    shared=Shared(
                        {source: src}, self.vault, self.handles, self.svc.audit, self.schema
                    ),
                    entitlements=Entitlements(
                        subject=who.subject,
                        roles=who.roles,
                        tools=uc.tools,
                        sources=frozenset({source}),
                    ),
                    config=uc.config(),
                    emit=emit,
                    store=self.records,
                )
                status = loop.run(text, run_id=run_id).status
            except Exception as e:
                log.exception("exploration run %s failed", run_id)
                self.store.append(
                    run_id,
                    {"event": "run_failed", "run_id": run_id, "reason": type(e).__name__},
                )
            finally:
                self.store.finish(run_id, status)

        threading.Thread(target=work, name=f"explore-{run_id}", daemon=True).start()
        return self.view(run_id)

    def _clean(self, obj: Any) -> Any:
        """Every string of an event through the vault, one at a time. The loop has already
        scrubbed what it emits; this is the second look before anything is stored or sent."""
        if isinstance(obj, str):
            return self.vault.scrub(obj)
        if isinstance(obj, list):
            return [self._clean(x) for x in obj]
        if isinstance(obj, dict):
            return {k: self._clean(v) for k, v in obj.items()}
        return obj

    def view(self, run_id: str) -> dict[str, Any]:
        run = self.store.run(run_id)
        assert run is not None  # noqa: S101
        return {**run, "basis": "exploratory", "label": EXPLORATORY_LABEL}

    def stream(self, run_id: str, after: int = -1) -> Iterator[str]:
        """Stored events from `after`, then new ones as they are written, until the run ends."""
        last = after
        while True:
            run = self.store.run(run_id)
            assert run is not None  # noqa: S101
            ended = run["status"] != "running"  # read before the events, so none are missed
            events = self.store.events(run_id, last)
            for ev in events:
                last = ev["seq"]
                yield f"event: {ev['event']}\ndata: {canonical_json(ev)}\n\n"
            if ended:
                return
            if not events:
                with self.store.changed:
                    woke = self.store.changed.wait(KEEPALIVE_S)
                if not woke:
                    yield ": keep-alive\n\n"

    # ---- governed side ----------------------------------------------------------------------
    def governed(self) -> tuple[SourceModel, ReadOnlyConnector, ConceptRegistry, ToolRuntime]:
        """Built on first use: the source's own model, a connector for the typed path, and the
        registry of concepts written over it."""
        src = self._require_source(self.source.name)
        with self._lock:
            if self._governed is None:
                sm = source_model(src, self.schema)
                connector = ManagedConnector(
                    lambda: SqlWarehouseConnector(
                        self.source.path,
                        audit=self.svc.audit,
                        gate=self.svc.gate,
                        datasets=sm.keys,
                    )
                )

                def counter(entity: str, pred: Predicate) -> int:
                    res = connector.aggregate(
                        AggregateRequest(
                            dataset=entity,
                            metrics=[Metric(fn="count", field="*", alias="n")],
                            where=pred,
                        )
                    )
                    return int(res.rows[0]["n"]) if res.rows else 0

                registry = ConceptRegistry(
                    self._concepts, self.svc.audit, fields=sm.model.fields, counter=counter
                )
                tools = ToolRuntime(
                    build_query_tools(connector),
                    allow=set(QUERY_TOOLS),
                    ledger=self.svc.ledger,
                    audit=self.svc.audit,
                    budget=ASK_BUDGET,
                )
                self._governed = (sm, connector, registry, tools)
            return self._governed

    def _record(self, run_id: str) -> RunRecord:
        try:
            return self.records.load(run_id)
        except FileNotFoundError:
            raise ExploreConflict("wait for the run to finish before promoting a finding") from None

    def promote(
        self,
        who: Principal,
        run_id: str,
        finding_id: str,
        *,
        scope: str,
        definition: ConceptDef | None,
    ) -> dict[str, Any]:
        self.own(run_id, who)
        record = self._record(run_id)
        finding = next((f for f in record.findings if f.id == finding_id), None)
        if finding is None:
            raise ExploreNotFound("finding not found")
        sm, _, registry, _ = self.governed()
        try:
            draft = draft_for(record, finding, sm, self.vault.lookup)
        except NoDraft as e:
            if definition is None:
                raise ExploreConflict(str(e)) from e
            draft = Draft(
                definition, "person", (sm.subjects.get(definition.entity) or [""])[0], 1, []
            )
        if definition is not None:
            draft.definition, draft.origin = definition, "person"
        if not draft.definition.owner:
            draft.definition = draft.definition.model_copy(update={"owner": DEFAULT_OWNER})
        actor = Actor(who.subject, who.roles)
        cv = promote_finding(
            registry,
            actor,
            record,
            finding_id,
            definition=draft.definition,
            scope="personal" if scope == "personal" else "shared",
        )
        self.store.add_promotion(
            concept_id=cv.definition.id,
            scope=cv.scope,
            version=cv.version,
            run_id=run_id,
            finding_id=finding_id,
            origin=draft.origin,
            subject_field=draft.subject_field,
            min_count=draft.min_count,
            author=who.subject,
        )
        self.svc.audit.record(
            "explore.finding_promoted",
            {"run_id": run_id, "finding": finding_id, "concept": cv.ref, "by": who.subject,
             "origin": draft.origin},
        )  # fmt: skip
        return {**self.concept_view(cv), "notes": draft.notes}

    def concept_view(self, cv: ConceptVersion) -> dict[str, Any]:
        sm, _, registry, _ = self.governed()
        d = cv.definition
        text = compile_concept(d, as_of=date.fromisoformat(self.as_of), fields=sm.model.fields).text
        preview = registry.preview(d, as_of=date.fromisoformat(self.as_of))
        p = self.store.promotion(d.id, cv.scope, cv.version, cv.author) or {}
        view = {
            "id": d.id, "version": cv.version, "scope": cv.scope, "status": cv.status,
            "basis": cv.basis, "label": d.label, "description": d.description, "entity": d.entity,
            "expr": d.expr, "text": text, "preview_rows": preview.count, "author": cv.author,
            "approved_by": cv.approved_by, "approved_at": cv.approved_at,
            "promoted_from": cv.promoted_from, "origin": p.get("origin"),
            "subject_field": p.get("subject_field") or (sm.subjects.get(d.entity) or [""])[0],
            "min_count": p.get("min_count") or 1,
            "subject_candidates": sm.subjects.get(d.entity, []),
        }  # fmt: skip
        return dict(self._clean(view))

    def concepts(self, who: Principal) -> list[dict[str, Any]]:
        _, _, registry, _ = self.governed()
        actor = Actor(who.subject, who.roles)
        return [self.concept_view(c) for c in registry.list_visible(actor)]

    def decide(self, who: Principal, action: str, cid: str, version: int) -> dict[str, Any]:
        _, _, registry, _ = self.governed()
        actor = Actor(who.subject, who.roles)
        fn = {
            "submit": registry.submit,
            "approve": registry.approve,
            "request-changes": registry.request_changes,
        }[action]
        return self.concept_view(fn(actor, cid, version))

    def hunt(
        self,
        who: Principal,
        *,
        concept_id: str,
        version: int | None,
        scope: str,
        subject_field: str | None,
        min_count: int | None,
    ) -> dict[str, Any]:
        sm, _, registry, tools = self.governed()
        actor = Actor(who.subject, who.roles)
        found = [
            c
            for c in registry.list_visible(actor)
            if c.definition.id == concept_id
            and c.scope == scope
            and (version is None or c.version == version)
        ]
        if not found:
            raise ExploreNotFound("concept not found")
        approved = [c for c in found if c.status == "approved"]
        cv = max(approved or found, key=lambda c: c.version)
        view = self.concept_view(cv)
        backend = AskPathBackend(
            tools=tools,
            semantic=sm.model,
            registry=registry,
            actor=actor,
            detokenise=self.vault.lookup,
            as_of=date.fromisoformat(self.as_of),
        )
        run_id = "hunt-" + uuid.uuid4().hex[:12]
        subject = subject_field or view["subject_field"]
        least = min_count or view["min_count"]
        try:
            h = run_hunt(backend, cv, sm, subject_field=subject, min_count=least, run_id=run_id)
        except (ValueError, Refused) as e:
            self.svc.audit.record(
                "explore.hunt_refused",
                {"concept": cv.ref, "by": who.subject, "reason": str(e)[:200]},
            )
            raise ExploreConflict(str(e)) from e
        entity = cv.definition.entity
        schema = infer_schema(h.leads.rows, sm.model, entity, {})
        meta = self.handles.create(
            owner=who.subject,
            run_id=run_id,
            evidence_id=h.leads.evidence_id,
            ordinal=1,
            rows=h.leads.rows,
            schema=schema,
            provenance={**h.leads.provenance, "run_id": run_id, "mode": "governed"},
            assumption=h.leads.assumption,
        )
        self.svc.audit.record(
            "explore.hunt",
            {"run_id": run_id, "by": who.subject, "concept": cv.ref, "subject_field": subject,
             "min_count": least, "leads": len(h.leads.rows), "handle": meta.handle_id,
             "evidence_id": h.leads.evidence_id},
        )  # fmt: skip
        page = self.handles.page(meta, offset=0, limit=200, sort=None, raw=False)
        return dict(
            self._clean(
                {
                    "hunt_id": run_id, "basis": "governed", "concept": view,
                    "handle": meta.handle_id, "evidence_id": h.leads.evidence_id,
                    "subject_field": subject, "min_count": least,
                    "population": {"table": entity, "rows": h.population_rows,
                                   "subjects": h.population_subjects,
                                   "subjects_capped": h.subjects_capped},
                    "lead_count": len(h.leads.rows), "leads_capped": h.leads_capped,
                    "leads": page["rows"], "query": h.leads.sql,
                    "ranking": "by the number of matching rows, then by total",
                    "note": "A lead is a place to look. It is not a finding of wrongdoing, and "
                    "the same pattern can be routine for a customer.",
                }
            )
        )  # fmt: skip

    def record_view(self, who: Principal, run_id: str) -> dict[str, Any]:
        """The run and everything it emitted, for replay."""
        self.own(run_id, who)
        return {"run": self.view(run_id), "events": self.store.events(run_id)}
