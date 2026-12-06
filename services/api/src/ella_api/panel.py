"""The recommendation panel, built from a stored triage run.

Nothing here calls a model or a source. It reads the run record the triage graph wrote and
arranges it for the panel: what was reviewed, what is missing, how sure the assistant should
be and why, what a person still has to check, and how the answer was reached.

The confidence rubric is a first draft and is not calibrated against outcomes. The panel says
so. A band comes from counting named reasons, so every band can be explained in a sentence.
"""

from __future__ import annotations

from typing import Any

from ella_domain import sha256_hex

MANDATORY = ("alert", "kyc", "transactions", "screening")

# Plain titles for the indicators in the first pack. An id that is not here is shown by its id.
INDICATOR_TITLES = {
    "IND-STRUCT-01": "Repeated cash deposits just under the reporting threshold",
    "IND-PASS-01": "Funds moved out soon after they came in",
    "IND-GEO-01": "Payments to high-risk jurisdictions",
    "IND-WATCH-01": "Counterparty matches the watchlist",
    "IND-TURNOVER-01": "Turnover well above what the customer declared",
    "IND-KYC-01": "Turnover in line with what the customer declared",
    "IND-BASE-01": "The same pattern was already running before the window",
}
ALL_INDICATORS = tuple(INDICATOR_TITLES)

STEPS = (
    ("load_alert", "Load the alert"),
    ("gather_evidence", "Gather evidence"),
    ("compute_indicators", "Evaluate indicators"),
    ("draft_recommendation", "Draft the recommendation"),
    ("check_citations", "Check every claim against its evidence"),
    ("finalise", "Apply the policy floor and issue"),
)


def indicator_rows(out: dict[str, Any]) -> list[dict[str, Any]]:
    hits = {h["indicator_id"]: h for h in out["indicator_hits"]}
    skipped = set(out["not_evaluated"])
    rows: list[dict[str, Any]] = []
    for iid in ALL_INDICATORS:
        title = INDICATOR_TITLES[iid]
        if iid in hits:
            h = hits[iid]
            rows.append({
                "indicator_id": iid, "title": title, "status": "met", "polarity": h["polarity"],
                "strength": h["strength"], "evidence_ids": list(h["evidence_ids"]),
                "detail": "Met" + (" (hard indicator)." if h.get("hard") else "."),
            })  # fmt: skip
        elif iid in skipped:
            rows.append({
                "indicator_id": iid, "title": title, "status": "could_not_evaluate",
                "polarity": None, "strength": None, "evidence_ids": [],
                "detail": "The evidence it needs was not obtained, so it was not evaluated.",
            })  # fmt: skip
        else:
            rows.append({
                "indicator_id": iid, "title": title, "status": "not_met", "polarity": None,
                "strength": None, "evidence_ids": [],
                "detail": "Evaluated on the evidence gathered and did not fire.",
            })  # fmt: skip
    return rows


def _issues(out: dict[str, Any]) -> list[tuple[str, str]]:
    """(reason, what would fix it). Each one lowers the confidence band by a step."""
    rec = out["recommendation"]
    cov = out["coverage"]
    found: list[tuple[str, str]] = []
    missing = [k for k in MANDATORY if cov.get(k) != "ok"]
    if missing:
        found.append((
            f"Required evidence was not obtained: {', '.join(missing)}.",
            f"the missing evidence ({', '.join(missing)}) is retrieved",
        ))  # fmt: skip
    if out["not_evaluated"]:
        ids = ", ".join(out["not_evaluated"])
        found.append((f"Indicators could not be evaluated: {ids}.", f"{ids} can be evaluated"))
    bad = [c for c in out["claims"] if c["verification"] != "verified"]
    if bad:
        found.append((
            f"{len(bad)} claim{'s' if len(bad) != 1 else ''} failed the citation check and "
            "was removed or downgraded.",
            "the claims that failed are rewritten and pass the citation check",
        ))  # fmt: skip
    if rec["floor_applied"]:
        found.append((
            "A policy floor changed what the model proposed.",
            "a person confirms the floor applies to this alert",
        ))  # fmt: skip
    pol = {h["polarity"] for h in out["indicator_hits"] if h["indicator_id"] != "IND-BASE-01"}
    if {"supports_suspicion", "mitigates"} <= pol:
        found.append((
            "Indicators point both ways: some support suspicion and some mitigate it.",
            "a person settles which side outweighs the other",
        ))  # fmt: skip
    if not out["indicator_hits"]:
        found.append((
            "No indicator fired, so there is little for the assistant to go on.",
            "evidence beyond the first pack of indicators is reviewed",
        ))  # fmt: skip
    return found


def confidence(out: dict[str, Any]) -> dict[str, Any]:
    issues = _issues(out)
    band = "high" if not issues else "moderate" if len(issues) == 1 else "low"
    reasons = [r for r, _ in issues] or [
        "Every required source answered, every claim passed the citation check and the "
        "indicators point one way."
    ]
    return {
        "band": band,
        "reasons": reasons,
        "would_be_higher_if": [f"{w[0].upper()}{w[1:]}." for _, w in issues],
        "calibrated": False,
        "basis": "Counted from the reasons above: none is high, one is moderate, two or more is "
        "low. This is a first draft and has not been checked against outcomes.",
    }


def human_checks(out: dict[str, Any]) -> list[str]:
    rec = out["recommendation"]
    checks: list[str] = []
    for g in rec["gaps"]:
        checks.append(f"Look into this gap yourself: {g}.")
    if rec["floor_applied"]:
        checks.append(
            f"A policy floor moved the suggestion from {rec['proposed_disposition']} to "
            f"{rec['disposition']}. Check that the floor ({', '.join(rec['floor_applied'])}) "
            "applies to this alert."
        )
    if rec["needs_human"]:
        checks.append("A claim could not be verified. Read the evidence rather than the summary.")
    pol = {h["polarity"] for h in out["indicator_hits"] if h["indicator_id"] != "IND-BASE-01"}
    if {"supports_suspicion", "mitigates"} <= pol:
        checks.append("Weigh the mitigating indicators against the supporting ones yourself.")
    checks.append(
        "Confirm the key facts in the source system before acting. ELLA cannot see the case system."
    )
    return checks


def claim_checks(out: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "claim_id": c["id"], "text": c["text"], "polarity": c["polarity"],
            "verification": c["verification"], "reason": c.get("reason", "") or "",
            "evidence_ids": list(c["evidence_ids"]), "struck": c["verification"] != "verified",
        }
        for c in out["claims"]
    ]  # fmt: skip


def trace_steps(out: dict[str, Any], model_id: str, prompt_version: str) -> list[dict[str, Any]]:
    """The graph's six steps, with the tools each used and the evidence it produced."""
    ev = out["evidence"]
    first = [e for e in ev if e["tool"] == "get_alert"]
    rest = [e for e in ev if e["tool"] != "get_alert"]
    hits = out["indicator_hits"]
    guard = out["guard_events"]
    rec = out["recommendation"]
    n_met, n_skip = len(hits), len(out["not_evaluated"])
    n_not = len(ALL_INDICATORS) - n_met - n_skip
    rounds = "; ".join(
        f"round {g['round']}: {g['claims']} claims, {g['verified']} verified, "
        f"{len(g['failures'])} failed"
        for g in guard
        if g.get("gate") == "G6"
    )
    detail = {
        "load_alert": "Read the alert from the monitoring feed.",
        "gather_evidence": "Read-only lookups for the customer, transactions, totals by country "
        "and watchlist matches. Each result is stored with a hash.",
        "compute_indicators": f"Plain code, no model. {n_met} met, {n_not} not met, "
        f"{n_skip} could not be evaluated.",
        "draft_recommendation": f"Model {model_id}, prompt {prompt_version}. It sees tokens, "
        f"never real names. {out['repair_rounds'] + 1} draft"
        f"{'s' if out['repair_rounds'] else ''}.",
        "check_citations": rounds or "No check was recorded.",
        "finalise": f"Proposed {rec['proposed_disposition']}, issued {rec['disposition']}."
        + (f" Floor: {', '.join(rec['floor_applied'])}." if rec["floor_applied"] else ""),
    }
    tools = {
        "load_alert": [e["tool"] for e in first],
        "gather_evidence": [e["tool"] for e in rest],
    }
    evidence = {
        "load_alert": [e["evidence_id"] for e in first],
        "gather_evidence": [e["evidence_id"] for e in rest],
        "compute_indicators": sorted({i for h in hits for i in h["evidence_ids"]}),
        "check_citations": sorted({i for c in out["claims"] for i in c["evidence_ids"]}),
    }
    return [
        {
            "step": key, "label": label, "tools": tools.get(key, []),
            "evidence_ids": evidence.get(key, []), "detail": detail[key],
        }
        for key, label in STEPS
    ]  # fmt: skip


def run_line(out: dict[str, Any], rec: dict[str, Any], version: int, tier: str) -> dict[str, Any]:
    pins = out["pins"]
    return {
        "version": version, "run_id": rec["run_id"], "created_at": rec["created_at"],
        "model_id": pins["model_id"], "model_tier": tier,
        "prompt_version": pins["prompt_version"], "rubric_version": pins["rubric_version"],
        "indicator_pack_version": pins["indicator_pack_version"],
        "graph_version": pins["graph_version"],
    }  # fmt: skip


def build_panel(alert_id: str, rec: dict[str, Any], version: int, tier: str) -> dict[str, Any]:
    out = rec["output"]
    r = out["recommendation"]
    pins = out["pins"]
    return {
        "alert_id": alert_id, "run_id": rec["run_id"], "evidence_reviewed": len(out["evidence"]),
        "gaps": list(r["gaps"]), "confidence": confidence(out),
        "indicators": indicator_rows(out), "human_checks": human_checks(out),
        "disposition": r["disposition"], "proposed_disposition": r["proposed_disposition"],
        "floor_applied": list(r["floor_applied"]), "needs_human": r["needs_human"],
        "steps": trace_steps(out, pins["model_id"], pins["prompt_version"]),
        "claims": claim_checks(out), "run": run_line(out, rec, version, tier),
    }  # fmt: skip


def rationale_text(
    ws: dict[str, Any], out: dict[str, Any] | None, rec_meta: dict[str, Any] | None
) -> tuple[str, list[str]]:
    """Plain text for pasting into a case note. Returns the text and the evidence ids it cites.

    The assistant's suggestion is included only when the workspace has revealed it.
    """
    a = ws["alert"]
    lines = [
        f"ELLA rationale for alert {a['alert_id']}. Advisory draft, not a decision. "
        "Nothing was sent to any system.",
        f"Rule: {a['scenario']}. {a['rule_text']}",
        f"Window {a['window_start']} to {a['window_end']}, score {a['score']:.2f}. "
        f"Subject {a['customer']}, account {a['account']} (tokens).",
    ]
    cited: set[str] = set()
    claims = ws["claims"]
    for title, pol in (("Supports suspicion", "supports_suspicion"), ("Mitigates", "mitigates")):
        sel = [c for c in claims if c["polarity"] == pol and c["verification"] == "verified"]
        lines.append(f"{title}:" + ("" if sel else " none found."))
        for c in sel:
            lines.append(f"- {c['text']} [{', '.join(c['evidence_ids'])}]")
            cited.update(c["evidence_ids"])
    not_checked = [k for k, v in ws["coverage"].items() if v != "ok"] + ws["not_evaluated"]
    lines.append("Not checked: " + (", ".join(not_checked) if not_checked else "nothing skipped."))
    if ws["assessment"]:
        lines.append(
            f"Analyst view: {ws['assessment']['view']}. Reason: {ws['assessment']['reason']}"
        )
    if ws["revealed"] and ws["recommendation"] and out is not None:
        conf = confidence(out)
        lines.append(
            f"Assistant suggestion: {ws['recommendation']['disposition']}, confidence "
            f"{conf['band']} (not calibrated)."
        )
        for g in ws["recommendation"]["gaps"]:
            lines.append(f"Gap: {g}")
    if ws["evidence"]:
        lines.append("Evidence:")
        for e in ws["evidence"]:
            lines.append(f"- {e['evidence_id']} {e['tool']}, {e['row_count']} rows, "
                         f"hash {e['content_hash'][:12]}")  # fmt: skip
    if rec_meta:
        lines.append(
            f"Run {rec_meta['run_id']}, model {rec_meta['model_id']}, "
            f"prompt {rec_meta['prompt_version']}."
        )
    return "\n".join(lines) + "\n", sorted(cited)


def text_hash(text: str) -> str:
    return sha256_hex(text)
