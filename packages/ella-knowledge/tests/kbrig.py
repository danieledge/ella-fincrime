"""Shared set-up for the knowledge tests: a service over the synthetic world."""

from __future__ import annotations

from pathlib import Path

from ella_audit import AuditLog
from ella_concepts import Actor, ConceptRegistry, ConceptStore
from ella_connector_sql_warehouse import SqlWarehouseConnector
from ella_knowledge import KnowledgeService, KnowledgeStore, Run, ScriptedKnowledgeModel
from ella_knowledge.model import Item
from ella_knowledge.synthetic import corpus
from ella_synth import World
from ella_tools.query import synthetic_model

ANN = Actor("ann", frozenset({"investigator"}))
BOB = Actor("bob", frozenset({"investigator"}))
CAROL = Actor("carol", frozenset({"investigator", "approver"}))
VIEWER = Actor("viewer", frozenset({"viewer"}))


class Rig:
    def __init__(
        self, world: World, tmp: Path, model: ScriptedKnowledgeModel | None = None
    ) -> None:
        self.audit = AuditLog(tmp / "audit.sqlite")
        self.conn = SqlWarehouseConnector(world.warehouse, audit=self.audit)
        self.schema = synthetic_model()
        self.registry = ConceptRegistry(
            ConceptStore(tmp / "c.sqlite"), self.audit, fields=self.schema.fields
        )
        self.model = model
        self.svc = KnowledgeService(
            KnowledgeStore(tmp / "k.sqlite"),
            self.registry,
            self.conn,
            self.schema,
            self.audit,
            model=model,
        )

    def run(self, name: str, actor: Actor = ANN, **kw: object) -> Run:
        c = corpus(name)
        return self.svc.create_run(actor, files=c.as_files(), source=kw.pop("source", name), **kw)  # type: ignore[arg-type]

    def item(self, run: Run, key: str) -> Item:
        (i,) = [x for x in self.svc.store.items(run.id) if x.key == key]
        return i

    def kinds(self) -> list[str]:
        return [e["kind"] for e in self.audit.events()]


WHOLESALE = "concept|customers|wholesale_customer"
