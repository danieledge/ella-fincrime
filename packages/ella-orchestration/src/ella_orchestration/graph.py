"""Graph assembly and the run entry point. The only module that builds a LangGraph graph."""

from __future__ import annotations

from collections.abc import Sequence
from functools import lru_cache
from typing import Any

from ella_concepts import refuse_assumptions
from ella_concepts.guard import HasBasis
from ella_domain import AuditSink
from ella_llm import ChatModelPort
from ella_tools import ToolRuntime
from langgraph.graph import END, START, StateGraph

from .nodes import (
    check_citations,
    compute_indicators,
    draft_recommendation,
    finalise,
    gather_evidence,
    load_alert,
    route_after_check,
)
from .state import TriageConfig, TriageContext, TriageState
from .tokens import TokenVault, free_text_report


@lru_cache(maxsize=1)
def build_triage_graph() -> Any:
    g = StateGraph(TriageState, context_schema=TriageContext)
    g.add_node("load_alert", load_alert)
    g.add_node("gather_evidence", gather_evidence)
    g.add_node("compute_indicators", compute_indicators)
    g.add_node("draft_recommendation", draft_recommendation)
    g.add_node("check_citations", check_citations)
    g.add_node("finalise", finalise)
    g.add_edge(START, "load_alert")
    g.add_edge("load_alert", "gather_evidence")
    g.add_edge("gather_evidence", "compute_indicators")
    g.add_edge("compute_indicators", "draft_recommendation")
    g.add_edge("draft_recommendation", "check_citations")
    g.add_conditional_edges(
        "check_citations",
        route_after_check,
        {"draft_recommendation": "draft_recommendation", "finalise": "finalise"},
    )
    g.add_edge("finalise", END)
    return g.compile()


def run_triage(
    alert_id: str,
    run_id: str,
    *,
    tools: ToolRuntime,
    model: ChatModelPort,
    audit: AuditSink,
    config: TriageConfig | None = None,
    inputs_from: Sequence[HasBasis] = (),
    vault: TokenVault | None = None,
) -> dict[str, Any]:
    """Run the graph once and return the output record. Same inputs give the same output.

    A caller that wants to show the evidence behind the claims later passes its own `vault` and
    keeps its token map, so the evidence view uses the same tokens as the claims.

    `inputs_from` are result handles the investigator started from. A result that rests on an
    assumption or an unapproved definition is refused here, before anything runs.
    """
    refuse_assumptions(inputs_from, use="a triage recommendation")
    cfg = config or TriageConfig()
    ctx = TriageContext(
        tools=tools, model=model, audit=audit, vault=vault or TokenVault(), config=cfg
    )
    mark = ctx.vault.free_text_mark()
    with tools.invocation(run_id):  # fresh call budget for this triage or replay only
        final = build_triage_graph().invoke(
            {"run_id": run_id, "alert_id": alert_id, "guard_events": [], "evidence_refs": []},
            context=ctx,
            config={"recursion_limit": 6 + 2 * (cfg.max_repair_rounds + 1)},
        )
    out: dict[str, Any] = final["output"]
    out["free_text"] = free_text_report(ctx.vault, mark)
    return out
