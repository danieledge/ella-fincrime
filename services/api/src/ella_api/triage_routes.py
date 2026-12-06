"""Triage routes added for the evidence tabs and the recommendation panel.

Views, the panel, challenge, the rationale text and promotion to an investigation. All of them
read the run record the triage graph stored. The challenge runs the graph again on the stored
evidence with replay tools and an in-memory audit sink; it writes nothing. The recommendation
is still held back until the analyst has recorded their own view, and every route that would
show it checks that first.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ella_domain import MemoryAudit
from ella_orchestration import (
    CHALLENGE_PROMPT_VERSION,
    LeakError,
    TriageConfig,
    TriageError,
    run_triage,
)
from fastapi import FastAPI, HTTPException

from .auth import Principal
from .challenge import challenge_model
from .deps import Services
from .inv_routes import InvService
from .panel import build_panel, claim_checks, rationale_text, text_hash
from .schemas import (
    ChallengeBody,
    ChallengeResult,
    PromoteResult,
    RationaleBody,
    RationaleText,
    RecommendationPanel,
    TriageViews,
)
from .scrub import Scrubber
from .triageviews import DOCUMENTS_NOTE, compose


def install_triage_extras(
    app: FastAPI,
    svc: Services,
    scrubber: Scrubber,
    inv: InvService,
    *,
    as_investigator: Any,
    own_run: Callable[[str, Principal], dict[str, Any]],
    workspace: Callable[[str, Principal], dict[str, Any]],
    alert_row: Callable[[str], dict[str, Any]],
    model_tier: Callable[[str], str],
) -> None:
    r = app
    assert svc.work is not None  # noqa: S101
    work = svc.work

    def latest(alert_id: str, who: Principal) -> dict[str, Any]:
        alert_row(alert_id)
        rec = svc.runs.latest_for(alert_id, None if who.is_admin else who.subject)
        if rec is None:
            raise HTTPException(404, "the assistant has not run on this alert yet")
        return rec

    def revealed(rec: dict[str, Any], who: Principal) -> None:
        if work.assessment(rec["run_id"], who.subject) is None:
            raise HTTPException(409, "record your own view first; the assistant view is held back")

    def version_of(rec: dict[str, Any]) -> int:
        return svc.runs.version_of(rec["run_id"])

    # ---- evidence tabs ----------------------------------------------------------------------
    @r.get("/triage/{alert_id}/views", response_model=TriageViews, tags=["triage"])
    def views(alert_id: str, who: Principal = as_investigator) -> dict[str, Any]:
        """Flows, timeline, network and records for the alert, as view specs over result handles.
        Built from the evidence the run stored; no source is queried."""
        rec = latest(alert_id, who)
        if svc.handles is None or svc.semantic is None:
            raise HTTPException(503, "result handles are not available, so views cannot be built")
        slots = compose(
            svc, subject=who.subject, run_id=rec["run_id"], out=rec["output"],
            alert=alert_row(alert_id),
        )  # fmt: skip
        svc.audit.record(
            "triage.views_composed",
            {"run_id": rec["run_id"], "alert_id": alert_id, "by": who.subject,
             "views": sum(s["spec"] is not None for s in slots)},
        )  # fmt: skip
        return {
            "alert_id": alert_id, "run_id": rec["run_id"], "views": slots,
            "documents": {"connected": False, "note": DOCUMENTS_NOTE},
        }  # fmt: skip

    # ---- recommendation panel -------------------------------------------------------------
    @r.get("/triage/{alert_id}/panel", response_model=RecommendationPanel, tags=["triage"])
    def panel(alert_id: str, who: Principal = as_investigator) -> dict[str, Any]:
        """The full recommendation panel. Only after the analyst has recorded their own view."""
        rec = latest(alert_id, who)
        revealed(rec, who)
        tier = model_tier(rec["output"]["pins"]["model_id"])
        return build_panel(alert_id, rec, version_of(rec), tier)

    @r.post("/triage/{alert_id}/challenge", response_model=ChallengeResult, tags=["triage"])
    def challenge(
        alert_id: str, body: ChallengeBody, who: Principal = as_investigator
    ) -> dict[str, Any]:
        """Argue the other side from the same stored evidence. Shown beside the original and
        never stored: no run, no evidence and no source is written to."""
        alert_row(alert_id)
        rec = own_run(body.run_id, who)
        if rec["alert_id"] != alert_id:
            raise HTTPException(404, "run not found")
        revealed(rec, who)
        out = rec["output"]
        inputs = rec["inputs"]
        original = out["recommendation"]["disposition"]
        model = challenge_model(svc.model, scripted=model_tier(svc.model.model_id) == "scripted")
        try:
            again = run_triage(
                alert_id, rec["run_id"], tools=svc.replay_tools, model=model, audit=MemoryAudit(),
                config=TriageConfig(
                    max_repair_rounds=inputs["max_repair_rounds"],
                    prompt_version=CHALLENGE_PROMPT_VERSION, challenge_against=original,
                ),
                vault=svc.new_triage_vault(),
            )  # fmt: skip
        except TriageError as e:
            raise HTTPException(422, f"the challenge could not run: {e}") from e
        except LeakError as e:
            svc.audit.record("leak.blocked", {"run_id": rec["run_id"], "pass": "challenge"})
            raise HTTPException(500, "outbound payload blocked by the leak scanner") from e
        c = again["recommendation"]
        svc.audit.record(
            "triage.challenge_run",
            {"run_id": rec["run_id"], "alert_id": alert_id, "by": who.subject,
             "argued_against": original, "proposed": c["proposed_disposition"],
             "final": c["disposition"], "stored": False},
        )  # fmt: skip
        note = (
            f"This pass argued against {original} from the same evidence. It proposed "
            f"{c['proposed_disposition']}"
        )
        if c["floor_applied"]:
            note += (
                f", but a policy floor ({', '.join(c['floor_applied'])}) kept the result at "
                f"{c['disposition']}."
            )
        else:
            note += f" and ended at {c['disposition']}."
        note += " It can rearrange the evidence; it cannot add to it."
        return {
            "alert_id": alert_id, "run_id": rec["run_id"], "argued_against": original,
            "challenge": {
                "disposition": c["disposition"], "proposed_disposition": c["proposed_disposition"],
                "floor_applied": list(c["floor_applied"]), "needs_human": c["needs_human"],
                "gaps": list(c["gaps"]), "claims": claim_checks(again),
                "model_id": again["pins"]["model_id"], "prompt_version": again["pins"]["prompt_version"],
            },
            "note": note, "wrote_nothing": True,
        }  # fmt: skip

    # ---- copy rationale ---------------------------------------------------------------------
    @r.post("/triage/{alert_id}/rationale", response_model=RationaleText, tags=["triage"])
    def rationale(
        alert_id: str, body: RationaleBody, who: Principal = as_investigator
    ) -> dict[str, Any]:
        """Plain text for a case note, with evidence references. The browser puts it on the
        clipboard. Nothing is sent anywhere; each call is audited with the text's hash."""
        ws = workspace(alert_id, who)
        if body.run_id and (ws["run"] is None or ws["run"]["run_id"] != body.run_id):
            raise HTTPException(404, "run not found")
        out = None
        if ws["run"] is not None:
            out = own_run(ws["run"]["run_id"], who)["output"]
        text, cited = rationale_text(ws, out, ws["run"])
        text = str(scrubber.scrub(text))
        digest = text_hash(text)
        includes = bool(ws["revealed"] and ws["recommendation"])
        svc.audit.record(
            "triage.rationale_copied",
            {"alert_id": alert_id, "run_id": ws["run"]["run_id"] if ws["run"] else None,
             "by": who.subject, "sha256": digest, "chars": len(text),
             "includes_recommendation": includes, "destination": "clipboard"},
        )  # fmt: skip
        return {
            "alert_id": alert_id, "text": text, "sha256": digest, "evidence_ids": cited,
            "includes_recommendation": includes,
        }  # fmt: skip

    # ---- promote to investigation -----------------------------------------------------------
    @r.post("/triage/{alert_id}/promote", response_model=PromoteResult, tags=["triage"])
    def promote(alert_id: str, who: Principal = as_investigator) -> dict[str, Any]:
        """Open an investigation with this alert's evidence and views already pinned. Asking
        again returns the same investigation."""
        rec = latest(alert_id, who)
        existing = inv.store.for_alert(who.subject, alert_id)
        if existing:
            return {"created": False, "investigation": inv.detail(inv.owned(existing, who))}
        if svc.handles is None or svc.semantic is None:
            raise HTTPException(503, "result handles are not available, so views cannot be pinned")
        alert = alert_row(alert_id)
        h = inv.store.create(who.subject, f"Alert {alert_id}: {alert['scenario']}", alert_id)
        iid = h["investigation_id"]
        out = rec["output"]
        for e in out["evidence"]:
            inv.pin_evidence(iid, who, e["evidence_id"], "alert triage")
        slots = compose(svc, subject=who.subject, run_id=rec["run_id"], out=out, alert=alert)
        for s in slots:
            if s["spec"] is not None:
                inv.pin_widget(iid, who, s["spec"], s["spec"].get("title"), "alert triage")
        detail = inv.detail(h)
        svc.audit.record(
            "investigation.created",
            {"id": iid, "by": who.subject, "alert_id": alert_id, "items": detail["items"],
             "from": "triage"},
        )  # fmt: skip
        svc.audit.record(
            "triage.promoted", {"alert_id": alert_id, "run_id": rec["run_id"], "investigation": iid}
        )
        return {"created": True, "investigation": detail}
