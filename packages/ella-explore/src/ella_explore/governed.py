"""The governed path: the closed query IR over approved concepts, behind a small port.

Governed mode does not give the model free-form SQL or code. It gives it the typed query spec
that the ask path already uses, planned against the semantic model and the concept registry,
and run through the tool runtime with its evidence ledger. This module adapts those pieces to
the loop; it does not change them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Protocol

from ella_concepts import Actor, ConceptRegistry
from ella_tools import ToolRuntime
from ella_tools.query import PlannedQuery, PlanRejected, SemanticModel, infer_schema, plan
from ella_tools.query.planner import ConceptUse, PlanEnv

from .errors import Refused


@dataclass
class GovernedResult:
    rows: list[dict[str, Any]]
    schema: list[dict[str, str]]
    provenance: dict[str, Any]
    assumption: bool
    evidence_id: str
    sql: str = ""
    concepts: list[dict[str, Any]] = field(default_factory=list)


class GovernedBackend(Protocol):
    def schema(self) -> dict[str, Any]: ...
    def run(self, spec: dict[str, Any], run_id: str, ordinal: int) -> GovernedResult: ...


class AskPathBackend:
    """Plans a `QuerySpec` with approved concepts only and runs it through the shared runtime."""

    def __init__(
        self,
        *,
        tools: ToolRuntime,
        semantic: SemanticModel,
        registry: ConceptRegistry,
        actor: Actor,
        detokenise: Any,
        as_of: date,
    ) -> None:
        self._tools, self._sem, self._reg = tools, semantic, registry
        self._actor, self._detok, self._as_of = actor, detokenise, as_of

    def schema(self) -> dict[str, Any]:
        concepts = [
            {"id": c.definition.id, "label": c.definition.label, "entity": c.definition.entity,
             "synonyms": c.definition.synonyms[:5]}
            for c in self._reg.list_visible(self._actor)
            if c.governed
        ]  # fmt: skip
        return {
            "entities": {
                name: {"columns": [{"name": n, "role": c.role} for n, c in ds.columns.items()]}
                for name, ds in self._sem.datasets.items()
            },
            "approved_concepts": concepts,
            "note": "Governed mode: only approved concepts may be used; columns are not sampled.",
        }

    def run(self, spec: dict[str, Any], run_id: str, ordinal: int) -> GovernedResult:
        try:
            q = PlannedQuery.model_validate({"label": spec.get("label", ""), "spec": spec["spec"]})
        except Exception as e:
            raise Refused("bad_spec", f"the query spec is not valid: {type(e).__name__}") from e
        approved: dict[str, Any] = {}
        for cv in sorted(self._reg.list_visible(self._actor), key=lambda c: c.version):
            if cv.governed and cv.status == "approved":
                approved[cv.definition.id] = cv
        builders: dict[str, Any] = {}
        for cid in _concept_ids(q.model_dump(mode="json")["spec"]):
            use = approved.get(cid)
            if use is None:
                raise Refused(
                    "concept_not_approved",
                    f"concept {cid!r} is not approved; governed mode uses approved concepts only",
                )
            builders[cid] = self._builder(use)
        env = PlanEnv(self._sem, self._as_of, builders, self._detok, lambda h, c: [])
        try:
            p = plan(q.spec, env)
        except PlanRejected as e:
            raise Refused("plan_rejected", str(e)) from e
        ir = p.ir
        tool = "query_aggregate" if ir.is_aggregate else "query_rows"
        with self._tools.invocation(run_id):
            res = self._tools.call(run_id, tool, ir.model_dump(mode="json"), q.label or "explore")
        if res.evidence_id is None:
            raise Refused(
                "source_error", f"the source did not answer ({res.error_code or res.status})"
            )
        item = self._tools.ledger.get(res.evidence_id)
        rows = self._tools.ledger.snapshot(res.evidence_id)
        aliases = {g.replace("@", "_"): g.partition("@")[0] for g in ir.group_by}
        schema = infer_schema(rows, self._sem, ir.entity, aliases)
        prov = {
            "tool": tool, "ir": ir.model_dump(mode="json"), "compiled_sql": p.sql,
            "content_hash": item.content_hash if item else "", "definition_basis": "approved",
            "concepts": [c.__dict__ for c in p.concepts],
        }  # fmt: skip
        return GovernedResult(
            rows,
            schema,
            prov,
            p.assumption,
            res.evidence_id,
            p.sql,
            [c.__dict__ for c in p.concepts],
        )

    def _builder(self, cv: Any) -> Any:
        def build(params: dict[str, int]) -> tuple[Any, ConceptUse, str]:
            c = self._reg.compile(cv, as_of=self._as_of, params=params)
            use = ConceptUse(
                cv.definition.id, cv.version, cv.scope, cv.status, cv.basis, c.params, c.text
            )
            return c.predicate, use, c.entity

        return build


def _concept_ids(spec: dict[str, Any]) -> list[str]:
    found: list[str] = []

    def walk(n: Any) -> None:
        if isinstance(n, dict):
            if n.get("kind") == "concept" and isinstance(n.get("concept_id"), str):
                found.append(n["concept_id"])
            for v in n.values():
                walk(v)
        elif isinstance(n, list):
            for v in n:
                walk(v)

    walk(spec)
    return sorted(set(found))
