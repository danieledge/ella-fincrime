"""The six triage nodes. Each takes state and the run context and returns a state update."""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

from ella_domain import (
    RUBRIC_VERSION,
    Claim,
    Disposition,
    EvidenceItem,
    EvidenceStore,
    IndicatorHit,
    IndicatorInput,
    Polarity,
    Recommendation,
    Verification,
    VersionPins,
    apply_floor,
    hash_json,
)
from ella_domain.indicators import PACK_VERSION, PRIOR_DAYS
from ella_domain.indicators import evaluate as evaluate_indicators
from ella_llm import ChatMessage, ChatRequest
from ella_tools import ToolResult
from langgraph.runtime import Runtime

from . import prompts
from .citations import check_claims
from .state import TriageContext, TriageState
from .tokens import payload_label

GRAPH_VERSION = "triage-graph/0.1.0"
MANDATORY = ("alert", "kyc", "transactions", "screening")


class TriageError(Exception):
    """The run cannot produce a recommendation at all (for example the alert does not exist)."""


def _item(ledger: EvidenceStore, evidence_id: str) -> EvidenceItem:
    item = ledger.get(evidence_id)
    if item is None:
        raise TriageError(f"evidence {evidence_id} is missing from the ledger")
    return item


def _ref(res_tool: str, item_id: str, content_hash: str, rows: int) -> dict[str, Any]:
    return {
        "evidence_id": item_id,
        "tool": res_tool,
        "content_hash": content_hash,
        "row_count": rows,
    }


def _call(
    ctx: TriageContext, run_id: str, tool: str, args: dict[str, Any], purpose: str
) -> ToolResult:
    return ctx.tools.call(run_id, tool, args, purpose)


# 1 ---------------------------------------------------------------------------------------
def load_alert(state: TriageState, runtime: Runtime[TriageContext]) -> dict[str, Any]:
    ctx = runtime.context
    run_id = state["run_id"]
    res = _call(ctx, run_id, "get_alert", {"alert_id": state["alert_id"]}, "load the alert")
    if res.status != "ok" or res.evidence_id is None:
        raise TriageError(f"alert {state['alert_id']} could not be loaded ({res.status})")
    row = ctx.tools.ledger.snapshot(res.evidence_id)[0]
    item = _item(ctx.tools.ledger, res.evidence_id)
    keep = (
        "alert_id",
        "scenario",
        "customer_id",
        "account_id",
        "window_start",
        "window_end",
        "created_date",
    )
    return {
        "alert": {k: row[k] for k in keep},
        "roles": {"alert": res.evidence_id},
        "evidence_refs": [_ref("get_alert", res.evidence_id, item.content_hash, item.row_count)],
        "coverage": {"alert": "ok"},
    }


# 2 ---------------------------------------------------------------------------------------
def gather_evidence(state: TriageState, runtime: Runtime[TriageContext]) -> dict[str, Any]:
    ctx = runtime.context
    run_id, alert = state["run_id"], state["alert"]
    ledger = ctx.tools.ledger
    ws, we = alert["window_start"], alert["window_end"]
    prior_from = (date.fromisoformat(ws) - timedelta(days=PRIOR_DAYS)).isoformat()
    prior_to = (date.fromisoformat(ws) - timedelta(days=1)).isoformat()
    acct = alert["account_id"]

    roles: dict[str, str] = {}
    refs: list[dict[str, Any]] = []
    coverage: dict[str, str] = dict(state["coverage"])

    def run(
        role: str,
        tool: str,
        args: dict[str, Any],
        purpose: str,
        cov_key: str,
        ok_status: tuple[str, ...],
    ) -> ToolResult:
        res = _call(ctx, run_id, tool, args, purpose)
        coverage[cov_key] = "ok" if res.status in ok_status else "failed"
        if res.evidence_id:
            item = _item(ledger, res.evidence_id)
            roles[role] = res.evidence_id
            refs.append(_ref(tool, res.evidence_id, item.content_hash, item.row_count))
        return res

    run("kyc", "get_customer", {"customer_id": alert["customer_id"]}, "KYC profile", "kyc", ("ok",))
    txr = run(
        "transactions",
        "search_transactions",
        {"account_id": acct, "date_from": prior_from, "date_to": we},
        "transactions: baseline and alert window",
        "transactions",
        ("ok", "empty"),
    )
    run(
        "agg_window",
        "aggregate_transactions",
        {"account_id": acct, "date_from": ws, "date_to": we},
        "totals by country, alert window",
        "aggregates",
        ("ok", "empty"),
    )
    run(
        "agg_prior",
        "aggregate_transactions",
        {"account_id": acct, "date_from": prior_from, "date_to": prior_to},
        "totals by country, prior period",
        "aggregates",
        ("ok", "empty"),
    )
    if "transactions" in roles and txr.status in ("ok", "empty"):
        rows = ledger.snapshot(roles["transactions"])
        ids = sorted({r["counterparty_id"] for r in rows if ws <= r["ts"] <= we})
        run(
            "watchlist",
            "search_watchlist",
            {"counterparty_ids": ids},
            "watchlist check on window counterparties",
            "screening",
            ("ok", "empty"),
        )
    else:
        coverage["screening"] = "failed"

    # Tokenise. Registration order is fixed so token numbers are the same on every run.
    all_roles = {**state["roles"], **roles}
    vault = ctx.vault
    vault.register_rows([alert])
    order = ("kyc", "transactions", "watchlist", "agg_window", "agg_prior")
    for role in order:
        if role not in all_roles:
            continue
        rows = ledger.snapshot(all_roles[role])
        if role == "kyc":
            for r in rows:
                vault.token("ORG" if r.get("customer_type") == "business" else "PERSON", r["name"])
        vault.register_rows(rows, {"name": "ORG"} if role == "watchlist" else None)
    views: dict[str, dict[str, Any]] = {}
    for role in ("alert", *order):
        if role not in all_roles:
            continue
        eid = all_roles[role]
        item = _item(ledger, eid)
        views[eid] = vault.scrub(
            {
                "role": role,
                "tool": item.tool,
                "args": item.args,
                "summary": ctx.tools.summary_for(eid),
            }
        )
    alert_view = {
        "alert_id": alert["alert_id"],
        "scenario": alert["scenario"],
        "account_token": vault.token("ACCT", acct),
        "customer_token": vault.token("CUST", alert["customer_id"]),
        "window_start": ws,
        "window_end": we,
        "narrative": vault.free_text(
            ledger.snapshot(all_roles["alert"])[0].get("narrative", ""), source="alert.narrative"
        ),
    }
    return {
        "roles": roles,
        "evidence_refs": refs,
        "coverage": coverage,
        "evidence_views": views,
        "alert_view": alert_view,
    }


# 3 ---------------------------------------------------------------------------------------
def compute_indicators(state: TriageState, runtime: Runtime[TriageContext]) -> dict[str, Any]:
    """Deterministic code over stored snapshots. The model has no part in this node."""
    ledger = runtime.context.tools.ledger
    roles, alert = state["roles"], state["alert"]

    def rows(role: str) -> list[dict[str, Any]] | None:
        return ledger.snapshot(roles[role]) if role in roles else None

    kyc = rows("kyc")
    inp = IndicatorInput(
        window_start=alert["window_start"],
        window_end=alert["window_end"],
        customer=kyc[0] if kyc else None,
        transactions=rows("transactions"),
        agg_window=rows("agg_window"),
        agg_prior=rows("agg_prior"),
        watchlist=rows("watchlist"),
        evidence=dict(roles),
    )
    res = evaluate_indicators(inp)
    return {
        "indicator_hits": [h.to_dict() for h in res.hits],
        "not_evaluated": res.not_evaluated,
    }


# 4 ---------------------------------------------------------------------------------------
def draft_recommendation(state: TriageState, runtime: Runtime[TriageContext]) -> dict[str, Any]:
    ctx = runtime.context
    evidence = [
        {"evidence_id": eid, **view} for eid, view in sorted(state["evidence_views"].items())
    ]
    body = prompts.user_payload(
        alert=state["alert_view"],
        evidence=evidence,
        hits=state["indicator_hits"],
        not_evaluated=state["not_evaluated"],
        coverage=state["coverage"],
        feedback=state.get("feedback", []),
        argue_against=ctx.config.challenge_against,
    )
    system = prompts.CHALLENGE_SYSTEM if ctx.config.challenge_against else prompts.SYSTEM
    ctx.vault.assert_clean(system + body)  # fails closed; nothing leaves on a leak
    resp = ctx.model.complete(
        ChatRequest(
            messages=(ChatMessage("system", system), ChatMessage("user", body)),
            prompt_version=ctx.config.prompt_version,
            label=payload_label(ctx.vault),
        )
    )
    rounds = state.get("rounds", 0) + 1
    try:
        data = json.loads(resp.content)
        claims = [Claim.from_dict(c) for c in data["claims"]]
        proposed = Disposition(data["proposed_disposition"])
        guard: list[dict[str, Any]] = []
    except (ValueError, KeyError, TypeError) as e:
        claims, proposed = [], Disposition.INSUFFICIENT_EVIDENCE
        guard = [
            {"gate": "G5", "round": rounds, "result": "schema_failed", "error": type(e).__name__}
        ]
    return {
        "claims": [c.to_dict() for c in claims],
        "proposed_disposition": proposed.value,
        "rounds": rounds,
        "guard_events": guard,
    }


# 5 ---------------------------------------------------------------------------------------
def check_citations(state: TriageState, runtime: Runtime[TriageContext]) -> dict[str, Any]:
    ctx = runtime.context
    claims = [
        Claim.from_dict({k: v for k, v in c.items() if k in _CLAIM_IN}) for c in state["claims"]
    ]
    out = check_claims(
        claims,
        run_id=state["run_id"],
        ledger=ctx.tools.ledger,
        run_evidence={r["evidence_id"] for r in state["evidence_refs"]},
        views=state["evidence_views"],
        hits=[IndicatorHit.from_dict(h) for h in state["indicator_hits"]],
    )
    repair = state.get("repair_rounds", 0)
    event: dict[str, Any] = {
        "gate": "G6",
        "round": state.get("rounds", 1),
        "claims": len(claims),
        "verified": sum(c.verification == Verification.VERIFIED for c in claims),
        "failures": out.failures,
    }
    ctx.audit.record("guard.citation", {"run_id": state["run_id"], **event})
    update: dict[str, Any] = {"guard_events": [event]}
    if not out.failures:
        update.update(claims=[c.to_dict() for c in claims], feedback=[], needs_human=False)
        return update
    if repair < ctx.config.max_repair_rounds:
        update.update(
            repair_rounds=repair + 1, feedback=out.failures, claims=[c.to_dict() for c in claims]
        )
        return update
    for c in claims:
        if c.verification != Verification.VERIFIED:
            c.verification = Verification.REMOVED
    update.update(claims=[c.to_dict() for c in claims], feedback=[], needs_human=True)
    return update


_CLAIM_IN = {
    "id",
    "text",
    "kind",
    "evidence_ids",
    "polarity",
    "material",
    "premise_claim_ids",
    "derivation",
}


def route_after_check(state: TriageState) -> str:
    return "draft_recommendation" if state.get("feedback") else "finalise"


# 6 ---------------------------------------------------------------------------------------
def finalise(state: TriageState, runtime: Runtime[TriageContext]) -> dict[str, Any]:
    ctx = runtime.context
    claims = [
        Claim.from_dict({k: v for k, v in c.items() if k in _CLAIM_IN}) for c in state["claims"]
    ]
    for c, raw in zip(claims, state["claims"], strict=True):
        c.verification = Verification(raw["verification"])
    hits = [IndicatorHit.from_dict(h) for h in state["indicator_hits"]]
    verified = [c for c in claims if c.verification == Verification.VERIFIED]
    needs_human = bool(state.get("needs_human"))
    coverage = state["coverage"]
    mandatory_ok = all(coverage.get(k) == "ok" for k in MANDATORY)
    proposed = Disposition(state["proposed_disposition"])
    floor = apply_floor(
        proposed,
        hits=hits,
        verified_mitigating_claims=sum(c.polarity == Polarity.MITIGATES for c in verified),
        mandatory_evidence_ok=mandatory_ok,
        force_abstain=needs_human,
    )
    gaps = [f"evidence not obtained: {k}" for k in MANDATORY if coverage.get(k) != "ok"]
    gaps += [f"indicator not evaluated: {i}" for i in state["not_evaluated"]]
    gaps += [
        f"claim removed: {c.id} ({c.reason})"
        for c in claims
        if c.verification == Verification.REMOVED
    ]
    refs = state["evidence_refs"]
    pins = VersionPins(
        model_id=ctx.model.model_id,
        prompt_version=ctx.config.prompt_version,
        rubric_version=RUBRIC_VERSION,
        indicator_pack_version=PACK_VERSION,
        graph_version=GRAPH_VERSION,
    )
    rec = Recommendation(
        disposition=floor.final,
        proposed_disposition=proposed,
        floor_applied=floor.applied,
        rationale_claim_ids=[c.id for c in verified],
        mitigating_claim_ids=[c.id for c in verified if c.polarity == Polarity.MITIGATES],
        indicator_hit_ids=[h.indicator_id for h in hits],
        gaps=gaps,
        limitations=[
            "Advisory only. The investigator decides and acts in the firm's own systems.",
            "Phase 0: synthetic data, fake model, rubric and indicator pack are first drafts.",
        ],
        pins=pins,
        evidence_manifest_hash=hash_json([[r["evidence_id"], r["content_hash"]] for r in refs]),
        needs_human=needs_human,
    )
    ctx.audit.record(
        "recommendation.issued",
        {
            "run_id": state["run_id"],
            "alert_id": state["alert_id"],
            "disposition": rec.disposition.value,
            "proposed": proposed.value,
            "floor": floor.applied,
            "needs_human": needs_human,
            "evidence_manifest_hash": rec.evidence_manifest_hash,
        },
    )
    output = {
        "run_id": state["run_id"],
        "alert_id": state["alert_id"],
        "status": "needs_human" if needs_human else "completed",
        "recommendation": rec.to_dict(),
        "claims": [c.to_dict() for c in claims],
        "indicator_hits": state["indicator_hits"],
        "not_evaluated": state["not_evaluated"],
        "evidence": refs,
        "coverage": coverage,
        "guard_events": state.get("guard_events", []),
        "repair_rounds": state.get("repair_rounds", 0),
        "pins": pins.to_dict(),
    }
    return {"output": output}
