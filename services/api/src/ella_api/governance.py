"""The read-only governance summary.

Every number comes from ELLA's own stores: the run store, the analyst view and feedback tables,
the audit log and the connectors' acknowledgement state. Anything the stores cannot answer is
listed under `not_measured` with the reason, so a blank is never read as a good result.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime
from typing import Any

from ella_domain import hash_json
from ella_orchestration.viewspec import schema_errors
from fastapi import FastAPI

from .auth import Principal
from .deps import Services
from .schemas import GovernanceSummary

NOT_MEASURED = [
    (
        "Calibration of the confidence bands",
        "Bands are counted from named reasons and have not "
        "been compared with reviewed outcomes. There are no reviewed outcomes in this store.",
    ),
    (
        "Precision and recall of recommend-close",
        "Needs QA-reviewed final outcomes, which the assistant does not receive.",
    ),
    ("Time to disposition", "The assistant does not see when a case is closed."),
    (
        "Cost per alert and latency",
        "Runs on the scripted model have no cost and the run store does not time the model calls.",
    ),
    (
        "Citation-checker rejection rate over time",
        "The counts are in each run record but are not aggregated yet.",
    ),
    (
        "Fairness by customer group",
        "Needs groupings the firm has judged lawful to use, and professional review.",
    ),
    ("Drift against a reference period", "There is no second period to compare with yet."),
    (
        "Model admission registry",
        "The API does not hold an admission registry yet, so it cannot "
        "report a model's admission state.",
    ),
]


def _handle(name: str) -> str:
    return "h_gov" + hash_json(name)[:8]


def _col(name: str, role: str, typ: str) -> dict[str, str]:
    return {"name": name, "role": role, "type": typ, "surrogate": ""}


def summary(svc: Services, model_tier: Any) -> dict[str, Any]:
    assert svc.work is not None  # noqa: S101
    now = datetime.now(UTC)
    runs = svc.runs.stats()
    by_rec = {r["run_id"]: r for r in runs}
    assessed = svc.work.assessments_all()
    over = [
        a
        for a in assessed
        if a["run_id"] in by_rec and a["view"] != by_rec[a["run_id"]]["disposition"]
    ]
    outcomes = svc.work.outcomes_all()
    reasons = Counter(
        str(o.get("differs_because") or "none given") for o in outcomes if not o["agrees"]
    )
    abst = [r for r in runs if r["needs_human"] or r["disposition"] == "INSUFFICIENT_EVIDENCE"]
    leaks = svc.audit.events("leak.blocked")
    replays = len(svc.audit.events("run.replayed")) + len(svc.audit.events("ask.replayed"))
    ask_counts = svc.ask_runs.counts() if svc.ask_runs else {}

    models = []
    for role, m in (("Triage recommendations", svc.model), ("Ask and explore", svc.ask_model)):
        tier = model_tier(m.model_id)
        models.append({
            "role": role, "model_id": m.model_id, "tier": tier,
            "admission": "not_required" if tier == "scripted" else "not_connected",
            "note": "A scripted model used for the demo and tests; it is not a hosted model and "
            "needs no admission." if tier == "scripted" else
            "A hosted model. The admission registry is not connected to this API, so its "
            "admission state is not shown here.",
        })  # fmt: skip

    conns = []
    for cid, c in sorted(svc.connectors.items()):
        st = c.status
        left = (st.expires_at - now).days if st.expires_at else None
        conns.append({
            "id": cid, "state": st.state, "write_access": st.write_access,
            "acknowledged_at": st.acknowledged_at.isoformat() if st.acknowledged_at else None,
            "expires_at": st.expires_at.isoformat() if st.expires_at else None,
            "days_left": left,
        })  # fmt: skip

    n_runs, n_ass = len(runs), len(assessed)
    o_rate = round(len(over) / n_ass, 4) if n_ass else None
    a_rate = round(len(abst) / n_runs, 4) if n_runs else None

    per_day = Counter(r["created_at"][:10] for r in runs)
    day_rows = [{"date": d, "runs": n} for d, n in sorted(per_day.items())]
    disp_rows = [
        {"disposition": d, "runs": n}
        for d, n in sorted(Counter(r["disposition"] for r in runs).items())
    ]
    why_rows = [{"reason": k.replace("_", " "), "analysts": n} for k, n in sorted(reasons.items())]
    head = [
        {
            "triage_runs": n_runs,
            "override_rate": o_rate if o_rate is not None else 0.0,
            "abstention_rate": a_rate if a_rate is not None else 0.0,
            "leak_blocks": len(leaks),
        }
    ]

    h_head, h_day, h_disp, h_why = (_handle(x) for x in ("head", "day", "disp", "why"))
    # A rate with nothing behind it is left off the tiles: a tile reading 0% would pass for a result.
    tiles: list[dict[str, Any]] = [
        {"label": "Triage runs", "handle": h_head, "field": "triage_runs", "format": "integer"}
    ]
    if o_rate is not None:
        tiles.append({"label": "Analyst override rate", "handle": h_head,
                      "field": "override_rate", "format": "percent"})  # fmt: skip
    if a_rate is not None:
        tiles.append({"label": "Abstention rate", "handle": h_head,
                      "field": "abstention_rate", "format": "percent"})  # fmt: skip
    tiles.append(
        {"label": "Leak blocks", "handle": h_head, "field": "leak_blocks", "format": "integer"}
    )
    charts: list[dict[str, Any]] = [
        _chart(
            {
                "kind": "stat-tiles",
                "title": "Headline figures",
                "body": {
                    "tiles": tiles,
                },
            },
            h_head,
            [
                _col("triage_runs", "measure", "integer"),
                _col("override_rate", "measure", "number"),
                _col("abstention_rate", "measure", "number"),
                _col("leak_blocks", "measure", "integer"),
            ],
            head,
            "Headline figures.",
        ),
        _chart(
            {
                "kind": "timeseries",
                "title": "Triage runs per day",
                "data": {"handle": h_day},
                "body": {
                    "x": "date",
                    "series": [
                        {"field": "runs", "label": "Runs", "mark": "bar", "format": "integer"}
                    ],
                },
            },
            h_day,
            [_col("date", "time", "date"), _col("runs", "measure", "integer")],
            day_rows,
            f"{n_runs} runs in total.",
        ),
        _chart(
            {
                "kind": "table",
                "title": "What the assistant suggested",
                "data": {"handle": h_disp},
                "body": {
                    "columns": [
                        {"field": "disposition", "label": "Suggested disposition"},
                        {"field": "runs", "label": "Runs", "format": "integer"},
                    ]
                },
            },
            h_disp,
            [_col("disposition", "dimension", "text"), _col("runs", "measure", "integer")],
            disp_rows,
            "Suggestions by disposition.",
        ),
        _chart(
            {
                "kind": "table",
                "title": "Why analysts differed",
                "data": {"handle": h_why},
                "body": {
                    "columns": [
                        {"field": "reason", "label": "Reason given"},
                        {"field": "analysts", "label": "Feedback records", "format": "integer"},
                    ]
                },
            },
            h_why,
            [_col("reason", "dimension", "text"), _col("analysts", "measure", "integer")],
            why_rows,
            "Reasons from recorded feedback.",
        ),
    ]
    return {
        "generated_at": now.isoformat(timespec="seconds"),
        "freshness": "Read from the stores when this page loaded. Nothing is cached.",
        "models": models, "connectors": conns, "triage_runs": n_runs,
        "ask_runs": sum(ask_counts.values()), "replays": replays, "assessed": n_ass,
        "overrides": len(over), "override_rate": o_rate, "abstentions": len(abst),
        "abstention_rate": a_rate, "leak_blocks": len(leaks),
        "divergence_note": "Override rate is the share of recorded analyst views that differ from "
        "the assistant's final disposition. It counts only runs where an analyst recorded a view.",
        "charts": charts,
        "not_measured": [{"measure": m, "why": w} for m, w in NOT_MEASURED],
    }  # fmt: skip


def _chart(
    raw: dict[str, Any],
    handle: str,
    cols: list[dict[str, str]],
    rows: list[dict[str, Any]],
    summary_text: str,
) -> dict[str, Any]:
    spec = {
        "specVersion": "1.0",
        "id": "vs_" + hash_json(raw["title"])[:10],
        **raw,
        "provenance": {
            "runId": "governance",
            "node": "governance-summary",
            "engine": "ella-stores",
        },
        "a11y": {"summary": summary_text},
    }
    errs = schema_errors(spec)
    if errs:  # a bug here is ours; fail loudly in tests rather than send a broken view
        raise ValueError("governance view spec is not valid: " + "; ".join(errs))
    return {"spec": spec, "datasets": [{"handle": handle, "columns": cols, "rows": rows}]}


def install_governance(
    app: FastAPI, svc: Services, *, as_investigator: Any, model_tier: Any
) -> None:
    @app.get("/governance", response_model=GovernanceSummary, tags=["governance"])
    def governance(who: Principal = as_investigator) -> dict[str, Any]:
        """Run counts, override and abstention rates, leak blocks and connector acknowledgements,
        from ELLA's own stores. Counts and rates only: no raw values, no record content."""
        out = summary(svc, model_tier)
        svc.audit.record("governance.viewed", {"by": who.subject})
        return out
