"""Ask graph assembly and entry point. Triage stays a separate graph over the same tools."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from langgraph.graph import END, START, StateGraph

from .ask_nodes import (
    build_output,
    choose_views,
    compose_answer,
    finalise_step,
    plan_query,
    resolve_terms,
    route_after_plan,
    route_after_resolve,
    route_after_run,
    route_after_understand,
    summarise,
    teach_concept,
    understand_request,
    validate_and_run,
)
from .ask_state import AskContext, AskState
from .tokens import free_text_report


def _route_after_teach(state: AskState) -> str:
    return "finalise"


@lru_cache(maxsize=1)
def build_ask_graph() -> Any:
    g = StateGraph(AskState, context_schema=AskContext)
    g.add_node("understand_request", understand_request)
    g.add_node("resolve_terms", resolve_terms)
    g.add_node("teach_concept", teach_concept)
    g.add_node("plan_query", plan_query)
    g.add_node("validate_and_run", validate_and_run)
    g.add_node("summarise", summarise)
    g.add_node("choose_views", choose_views)
    g.add_node("compose_answer", compose_answer)
    g.add_node("finalise", finalise_step)
    g.add_edge(START, "understand_request")
    g.add_conditional_edges(
        "understand_request",
        route_after_understand,
        {
            "resolve_terms": "resolve_terms",
            "teach_concept": "teach_concept",
            "finalise": "finalise",
        },
    )
    g.add_conditional_edges(
        "resolve_terms", route_after_resolve, {"plan_query": "plan_query", "finalise": "finalise"}
    )
    g.add_conditional_edges(
        "plan_query",
        route_after_plan,
        {
            "plan_query": "plan_query",
            "validate_and_run": "validate_and_run",
            "finalise": "finalise",
        },
    )
    g.add_conditional_edges(
        "validate_and_run",
        route_after_run,
        {"plan_query": "plan_query", "summarise": "summarise", "finalise": "finalise"},
    )
    g.add_conditional_edges(
        "summarise",
        lambda st: "finalise" if st.get("status") == "refused" else "choose_views",
        ["choose_views", "finalise"],
    )
    g.add_edge("choose_views", "compose_answer")
    g.add_edge("compose_answer", "finalise")
    g.add_edge("teach_concept", "finalise")
    g.add_edge("finalise", END)
    return g.compile()


def run_ask(
    *,
    run_id: str,
    question: str,
    as_of: str,
    ctx: AskContext,
    allow_assumptions: bool = False,
    previous: dict[str, Any] | None = None,
    responses: list[dict[str, Any]] | None = None,
    carry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run the graph once and return the output record.

    A run that needs a user choice ends with status "waiting". Answering it means running again
    with the same inputs plus the response: nothing but these inputs is kept between segments, so
    a stored run replays exactly.
    """
    ctx.emit("run_started", {"kind": "ask", "question": question})
    init: AskState = {
        "run_id": run_id,
        "question": question,
        "as_of": as_of,
        "allow_assumptions": allow_assumptions,
        "previous": previous,
        "responses": responses or [],
        "carry": carry or {},
        "pins": dict((previous or {}).get("pins", {})),
        "assumed": list((previous or {}).get("assumed", [])),
        "repair_rounds": 0,
    }
    mark = ctx.vault.free_text_mark()
    with ctx.tools.invocation(run_id):
        final = build_ask_graph().invoke(init, context=ctx, config={"recursion_limit": 40})
    out = build_output(final, ctx)
    out["free_text"] = free_text_report(ctx.vault, mark)
    out["carry"] = {"understood": final.get("understood")} if final.get("understood") else {}
    ctx.emit(
        "run_finished",
        {
            "status": out["status"],
            "answer": out["answer"],
            "handles": [h["handle"] for h in out["handles"]],
            "assumptions": out["notes"],
            "assumption": out["assumption"],
        },
    )
    return out
