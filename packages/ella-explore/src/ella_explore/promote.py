"""From a finding to a concept draft, for a person to review.

Promotion creates a draft version in the concept registry and stops there. It does not submit
it for review, approve it, or give it effect: the registry's own rules (a different approver,
passing tests) apply from this point, and the draft carries a pointer back to the exploration
run so the reviewer can see how it was found. Results produced before promotion stay
exploratory; the question is run again against the approved concept to get a governed answer.
"""

from __future__ import annotations

from typing import Literal

from ella_concepts import Actor, ConceptDef, ConceptRegistry, ConceptVersion
from ella_concepts.model import Citation

from .record import FindingRecord, RunRecord


def promote_finding(
    registry: ConceptRegistry,
    actor: Actor,
    record: RunRecord,
    finding_id: str,
    *,
    definition: ConceptDef | None = None,
    scope: Literal["personal", "shared"] = "shared",
) -> ConceptVersion:
    f = next((x for x in record.findings if x.id == finding_id), None)
    if f is None:
        raise KeyError(f"no finding {finding_id} in run {record.run_id}")
    d = definition or _definition_of(f)
    if d is None:
        raise ValueError("the finding has no concept draft; give a definition")
    cite = {"source": f"exploration run {record.run_id}", "locator": f"{f.id}: {f.title}"[:300]}
    d = d.model_copy(update={"citations": [*d.citations, Citation(**cite)]})
    return registry.create_draft(actor, d, scope, promoted_from=f"explore:{record.run_id}/{f.id}")


def _definition_of(f: FindingRecord) -> ConceptDef | None:
    return ConceptDef.model_validate(f.concept_draft) if f.concept_draft else None
