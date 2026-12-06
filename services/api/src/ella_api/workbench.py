"""Routes the web workbench needs beyond ask and concepts.

Triage workspace, assess-before-reveal, feedback, notes, evidence snapshots, source status and
the mapping review. All of it reads from the assistant's own stores and from sources through
the read-only connectors. The only writes are to the assistant's own `WorkStore`.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from typing import Any

from ella_connector_sdk import GetRequest, WriteCapabilityDetected
from ella_orchestration.tokens import TokenVault
from fastapi import FastAPI, HTTPException, Query

from .auth import Principal
from .deps import Services
from .freetext import gate_view, notice_view
from .graphsvc import NodeRefused, expand_node
from .schemas import (
    AssessmentBody,
    EvidenceSnapshot,
    FeedbackBody,
    MappingReview,
    NeighboursBody,
    NeighboursResult,
    NoteBody,
    StatusView,
    TriageWorkspace,
)
from .scrub import Scrubber, may_see_raw

RULE_TEXT = {
    "RAPID-MOVEMENT": "Large inbound funds moved out again within days.",
    "STRUCT-CASH": "Repeated cash deposits just under the reporting threshold.",
    "HIGH-RISK-GEO": "Payments to jurisdictions on the high-risk list.",
    "WATCHLIST-PAYMENT": "Payment to a counterparty that matches the watchlist.",
}
log = logging.getLogger("ella.api")
_ID_SHAPE = re.compile(r"\b(?:CUST|ACC|CP)-\d{4}\b")
_PREVIEW_ROWS = 50


def model_tier(model_id: str) -> str:
    """The fake models are named `fake-...`; anything else is a model somebody hosts."""
    return "scripted" if model_id.startswith("fake") else "hosted"


def health_notes(connectors: list[dict[str, Any]]) -> list[str]:
    out = []
    for c in connectors:
        if c["state"] == "blocked":
            out.append(f"{c['id']}: write access found and not acknowledged; the source is blocked")
        elif c["state"] == "acknowledged":
            out.append(f"{c['id']}: {c['banner']}")
    return out


def install(
    app: FastAPI,
    svc: Services,
    scrubber: Scrubber,
    *,
    as_viewer: Any,
    as_investigator: Any,
    connector_view: Callable[..., dict[str, Any]],
    own_run: Callable[[str, Principal], dict[str, Any]],
    own_handle: Callable[[str, Principal], Any],
    triage_run: Callable[[str, Principal, list[str]], dict[str, Any]],
) -> tuple[Callable[[str, Principal], dict[str, Any]], Callable[[str], dict[str, Any]]]:
    """Adds the routes. Returns the workspace builder and the alert lookup, for the modules that
    add more triage routes (views, panel, challenge, rationale, promotion)."""
    r = app
    assert svc.work is not None  # noqa: S101
    store = svc.work

    # ---- helpers ------------------------------------------------------------------------
    def alert_row(alert_id: str) -> dict[str, Any]:
        rows = svc.files.get(GetRequest(dataset="alerts", key=alert_id)).rows
        if not rows:
            raise HTTPException(404, "alert not found")
        row: dict[str, Any] = rows[0]
        return row

    def run_vault(run_id: str, alert: dict[str, Any]) -> TokenVault:
        m = store.tokens(run_id)
        if m:
            return TokenVault.from_map(m)
        v = TokenVault()
        v.register_rows([alert])
        return v

    def mask(obj: Any, vault: TokenVault) -> Any:
        """Tokens for known values, and a placeholder for any id-shaped value nobody registered."""
        out = vault.scrub(obj)
        return _drop_ids(out)

    def workspace(alert_id: str, who: Principal) -> dict[str, Any]:
        alert = alert_row(alert_id)
        rec = svc.runs.latest_for(alert_id, None if who.is_admin else who.subject)
        run_id = rec["run_id"] if rec else None
        vault = run_vault(run_id, alert) if run_id else _alert_vault(alert)
        facts = {
            "alert_id": alert_id, "scenario": alert["scenario"],
            "rule_text": RULE_TEXT.get(alert["scenario"], "No description for this rule."),
            "status": alert["status"], "score": alert["score"],
            "created_date": alert["created_date"], "window_start": alert["window_start"],
            "window_end": alert["window_end"],
            "customer": vault.token("CUST", alert["customer_id"]),
            "account": vault.token("ACCT", alert["account_id"]),
        }  # fmt: skip
        explain = [
            facts["rule_text"],
            f"Raised {facts['created_date']} on activity between {facts['window_start']} "
            f"and {facts['window_end']}, with a score of {facts['score']:.2f}.",
        ]
        ws: dict[str, Any] = {
            "alert": facts, "explain": explain, "run": None, "evidence": [], "claims": [],
            "indicator_hits": [], "not_evaluated": [], "coverage": {}, "assessment": None,
            "revealed": False, "recommendation": None, "feedback": None,
            "notes": store.notes(alert_id, who.subject), "free_text_notice": notice_view(
                {"status": svc.free_text.gate.status("T1"), "notices": []} if svc.free_text else None
            ),
        }  # fmt: skip
        if rec is None:
            return ws
        out = rec["output"]
        ws["run"] = {
            "run_id": rec["run_id"], "created_at": rec["created_at"], "status": rec["status"],
            "model_id": out["pins"]["model_id"], "prompt_version": out["pins"]["prompt_version"],
        }  # fmt: skip
        ws["evidence"] = [
            {k: e[k] for k in ("evidence_id", "tool", "row_count", "content_hash")}
            for e in out["evidence"]
        ]
        ws["claims"] = out["claims"]
        ws["free_text_notice"] = notice_view(out.get("free_text"))
        ws["indicator_hits"] = out["indicator_hits"]
        ws["not_evaluated"] = out["not_evaluated"]
        ws["coverage"] = out["coverage"]
        ws["explain"] += [c["text"] for c in out["claims"] if c["polarity"] == "neutral"]
        a = store.assessment(rec["run_id"], who.subject)
        ws["assessment"] = a
        if a is not None:  # the assistant's view is sent only after the analyst recorded their own
            ws["revealed"] = True
            ws["recommendation"] = out["recommendation"]
            ws["feedback"] = store.outcome(rec["run_id"], who.subject)
        return ws

    def checked_run(run_id: str, alert_id: str, who: Principal) -> dict[str, Any]:
        rec = own_run(run_id, who)
        if rec["alert_id"] != alert_id:
            raise HTTPException(404, "run not found")
        return rec

    # ---- triage workspace -----------------------------------------------------------------
    @r.get("/triage/{alert_id}/workspace", response_model=TriageWorkspace, tags=["triage"])
    def get_workspace(alert_id: str, who: Principal = as_investigator) -> dict[str, Any]:
        """Alert facts, explanation, evidence and, once the analyst has assessed, the assistant's view."""
        return workspace(alert_id, who)

    @r.post("/triage/{alert_id}/run", response_model=TriageWorkspace, tags=["triage"])
    def run_workspace(
        alert_id: str,
        from_handle: list[str] = Query(default=[], max_length=10),  # noqa: B008
        who: Principal = as_investigator,
    ) -> dict[str, Any]:
        """Run the assistant on an alert. The reply holds no recommendation until a view is recorded."""
        triage_run(alert_id, who, from_handle)
        return workspace(alert_id, who)

    @r.post("/triage/{alert_id}/assessment", response_model=TriageWorkspace, tags=["triage"])
    def post_assessment(
        alert_id: str, body: AssessmentBody, who: Principal = as_investigator
    ) -> dict[str, Any]:
        """Record the analyst's own provisional view. This is what unlocks the assistant's view."""
        rec = checked_run(body.run_id, alert_id, who)
        reason = body.reason.strip()
        if body.view != "NOT_SURE" and len(reason) < 3:
            raise HTTPException(422, "give a short reason for your view")
        saved = store.add_assessment(rec["run_id"], who.subject, alert_id, body.view, reason)
        if saved is None:
            raise HTTPException(409, "you have already recorded a view on this run")
        svc.audit.record(
            "triage.assessment_recorded",
            {"run_id": rec["run_id"], "alert_id": alert_id, "by": who.subject, "view": body.view,
             "reason_chars": len(reason)},
        )  # fmt: skip
        svc.audit.record(
            "triage.recommendation_revealed",
            {"run_id": rec["run_id"], "alert_id": alert_id, "to": who.subject},
        )
        return workspace(alert_id, who)

    @r.post("/triage/{alert_id}/feedback", response_model=TriageWorkspace, tags=["triage"])
    def post_feedback(
        alert_id: str, body: FeedbackBody, who: Principal = as_investigator
    ) -> dict[str, Any]:
        """Record how the analyst's view compares with the assistant's, and what they reviewed."""
        rec = checked_run(body.run_id, alert_id, who)
        mine = store.assessment(rec["run_id"], who.subject)
        if mine is None:
            raise HTTPException(409, "record your own view before giving feedback")
        out = rec["output"]
        suggested = out["recommendation"]["disposition"]
        agrees = mine["view"] == suggested
        known = {e["evidence_id"] for e in out["evidence"]}
        if not set(body.reviewed_evidence_ids) <= known:
            raise HTTPException(422, "reviewed evidence must be evidence of this run")
        if agrees and not (body.reviewed_evidence_ids or body.independent_review):
            raise HTTPException(
                422, "agreeing needs at least one reviewed item, or an independent review"
            )
        if not agrees and body.differs_because is None:
            raise HTTPException(422, "say why your view differs")
        saved = store.add_outcome(
            rec["run_id"], who.subject, alert_id,
            {"agrees": agrees, "differs_because": None if agrees else body.differs_because,
             "reviewed_evidence_ids": sorted(body.reviewed_evidence_ids),
             "independent_review": body.independent_review,
             "final_disposition": body.final_disposition},
        )  # fmt: skip
        if saved is None:
            raise HTTPException(409, "you have already given feedback on this run")
        svc.audit.record(
            "triage.feedback_recorded",
            {"run_id": rec["run_id"], "alert_id": alert_id, "by": who.subject, "agrees": agrees,
             "differs_because": body.differs_because, "final_disposition": body.final_disposition},
        )  # fmt: skip
        return workspace(alert_id, who)

    @r.post("/triage/{alert_id}/notes", response_model=TriageWorkspace, tags=["triage"])
    def post_note(
        alert_id: str, body: NoteBody, who: Principal = as_investigator
    ) -> dict[str, Any]:
        """A note on the alert, kept in ELLA's own store. It is not written to the case system."""
        alert_row(alert_id)
        store.add_note(alert_id, who.subject, body.text.strip())
        svc.audit.record(
            "triage.note_added", {"alert_id": alert_id, "by": who.subject, "chars": len(body.text)}
        )
        return workspace(alert_id, who)

    # ---- evidence snapshot ----------------------------------------------------------------
    @r.get("/evidence/{evidence_id}", response_model=EvidenceSnapshot, tags=["evidence"])
    def get_evidence(
        evidence_id: str,
        offset: int = Query(0, ge=0),
        limit: int = Query(_PREVIEW_ROWS, ge=1, le=200),
        who: Principal = as_viewer,
    ) -> dict[str, Any]:
        """The rows an answer or recommendation rested on, masked, with an integrity check."""
        item = svc.ledger.get(evidence_id)
        run = svc.runs.get(item.run_id) if item else None
        ask = svc.ask_runs.latest(item.run_id) if item and svc.ask_runs else None
        owner = run["created_by"] if run else (ask["owner"] if ask else None)
        if item is None or owner is None or not (who.is_admin or owner == who.subject):
            if item is not None:
                svc.audit.record(
                    "auth.forbidden",
                    {"subject": who.subject, "path": "evidence", "evidence_id": evidence_id},
                )
            raise HTTPException(404, "evidence not found")
        rows = svc.ledger.snapshot(evidence_id)
        if run is not None:
            vault = run_vault(item.run_id, alert_row(run["alert_id"]))
            page = mask(rows[offset : offset + limit], vault)
        else:
            page = _mask_ask_rows(svc, rows[offset : offset + limit])
        columns = list(rows[0]) if rows else []
        return {
            "evidence_id": evidence_id, "run_id": item.run_id, "tool": item.tool,
            "connector": item.connector_id, "content_hash": item.content_hash,
            "intact": svc.ledger.verify(evidence_id), "row_count": item.row_count,
            "truncated": item.truncated, "offset": offset, "limit": limit,
            "columns": columns, "rows": page, "view": "masked",
        }  # fmt: skip

    # ---- sources and status ---------------------------------------------------------------
    def source_views(who: Principal) -> list[dict[str, Any]]:
        out = []
        for cid, c in sorted(svc.connectors.items()):
            v = connector_view(cid, c.status, detail=who.is_admin)
            try:
                man = c.manifest
                v["connector_class"], v["classification"] = man.connector_class, man.classification
                v["datasets"] = _datasets(c)
            except WriteCapabilityDetected:  # blocked: nothing may be read, so nothing is listed
                v["connector_class"], v["classification"], v["datasets"] = "unknown", "unknown", []
            out.append(v)
        return out

    @r.get(
        "/status", response_model=StatusView, response_model_exclude_unset=True, tags=["sources"]
    )
    def status(who: Principal = as_viewer) -> dict[str, Any]:
        """What the status strip shows: mode, data date, model, masking and source health."""
        conns = source_views(who)
        mid = svc.ask_model.model_id
        return {
            "read_only": True, "advisory": True, "as_of": svc.as_of,
            "model": {"id": mid, "tier": model_tier(mid)},
            "masking": {"default": "masked", "raw_allowed": may_see_raw(who)},
            "free_text": gate_view(svc.free_text.gate, detail=who.is_admin)
            if svc.free_text else None,
            "connectors": conns, "attention": health_notes(conns),
        }  # fmt: skip

    @r.get("/mapping", response_model=MappingReview, tags=["sources"])
    def mapping(who: Principal = as_investigator) -> dict[str, Any]:
        """Declared fields set against what each source reports. Read-only; nothing here is saved."""
        sem = svc.semantic
        rows: list[dict[str, Any]] = []
        scanned: list[str] = []
        if sem is not None:
            for name, ds in sem.datasets.items():
                try:
                    desc = svc.sql.describe(name)
                except Exception:
                    log.warning("mapping: %s could not be described by the source", name)
                    continue
                scanned.append(name)
                have = {c.name: c.type for c in desc.columns}
                for col, spec in ds.columns.items():
                    rows.append({
                        "dataset": name, "source_field": col if col in have else "",
                        "source_type": have.get(col, ""), "canonical_field": col,
                        "role": spec.role, "type": spec.type, "token_family": spec.surrogate,
                        "status": "matched" if col in have else "missing_in_source",
                    })  # fmt: skip
                for col, typ in have.items():
                    if col not in ds.columns:
                        rows.append({
                            "dataset": name, "source_field": col, "source_type": typ,
                            "canonical_field": "", "role": "", "type": "", "token_family": "",
                            "status": "unmapped_source_field",
                        })  # fmt: skip
        counts: dict[str, int] = {}
        for x in rows:
            counts[x["status"]] = counts.get(x["status"], 0) + 1
        svc.audit.record("mapping.read", {"by": who.subject, "rows": len(rows)})
        return {
            "source": ", ".join(sorted(svc.connectors)), "read_only": True,
            "basis": "the declared semantic model compared with each source's own column list; "
            "the field names are the same on both sides, so no match here is inferred",
            "scanned_datasets": scanned, "rows": rows, "counts": counts,
        }  # fmt: skip

    # ---- graph neighbours -----------------------------------------------------------------
    @r.post("/handles/{handle_id}/neighbours", response_model=NeighboursResult, tags=["handles"])
    def neighbours(
        handle_id: str, body: NeighboursBody, who: Principal = as_viewer
    ) -> dict[str, Any]:
        """Edges and nodes around one node of a graph result, as two new result handles."""
        meta = own_handle(handle_id, who)
        try:
            res = expand_node(
                svc, subject=who.subject, run_id=meta.run_id, edge_handle=handle_id,
                token=body.node, limit=body.limit,
            )  # fmt: skip
        except NodeRefused as e:
            raise HTTPException(422, str(e)) from e
        svc.audit.record(
            "graph.expanded",
            {"subject": who.subject, "handle": handle_id, "node": body.node,
             "edges": res["edge_count"], "new_edges": res["edges"]},
        )  # fmt: skip
        return res

    return workspace, alert_row


def _datasets(c: Any) -> list[str]:
    names = getattr(c, "_datasets", None) or getattr(getattr(c, "_inner", None), "_datasets", None)
    return sorted(names) if names else []


def _alert_vault(alert: dict[str, Any]) -> TokenVault:
    v = TokenVault()
    v.register_rows([alert])
    return v


def _drop_ids(obj: Any) -> Any:
    if isinstance(obj, str):
        return _ID_SHAPE.sub("[id]", obj)
    if isinstance(obj, list):
        return [_drop_ids(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _drop_ids(v) for k, v in obj.items()}
    return obj


def _mask_ask_rows(svc: Services, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ask evidence: tokens by column, from the semantic model, in the persistent vault."""
    assert svc.vault is not None and svc.semantic is not None  # noqa: S101
    fam: dict[str, str] = {}
    for ds in svc.semantic.datasets.values():
        for name, col in ds.columns.items():
            if col.surrogate:
                fam.setdefault(name, col.surrogate)
    out = []
    for row in rows:
        m: dict[str, Any] = {}
        for k, v in row.items():
            if k in fam and isinstance(v, str) and v:
                m[k] = svc.vault.token(fam[k], v)
            else:
                m[k] = svc.vault.scrub(v)
        out.append(m)
    return out


__all__ = ["install", "model_tier"]
