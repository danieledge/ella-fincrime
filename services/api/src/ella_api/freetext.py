"""The free-text gate of this deployment, built from configuration (docs/adr/0040, 0080).

Out of the box no pipeline and no qualification are configured, so every free-text field is
withheld from a model. A deployment opens the gate by naming a redaction pipeline and pointing at
the qualification file that `python -m ella_vault.freetext_eval --qualify` wrote for it. The
file is read once at start-up. A file that is named but cannot be used stops the service from
starting: a gate that quietly fell back to closed would look like a working deployment to
whoever set it up, and a gate that fell back to open would be worse.

A pipeline whose fingerprint no longer matches the file is not an error. The gate is then
closed and says why, which is what `FreeTextGate.decision` does on its own.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any, Literal

from ella_llm import RoutePolicy
from ella_vault import FreeTextGate, Qualification, ReleaseGate
from ella_vault.freetext_eval import build_pipelines
from ella_vault.redact import RedactionPipeline

from .settings import Settings

log = logging.getLogger("ella.api.freetext")

# The wording the web app shows is in web/app; these are the codes it keys on.
CODES = ("free_text_withheld", "free_text_redacted", "free_text_redactor_failed")
FREE_TEXT_CHANGED = (
    "The free-text pipeline or its qualification is not the one this run used, so the prompts "
    "would differ. Replay it under the original configuration."
)


class FreeTextConfigError(Exception):
    """The free-text settings cannot be used. The service does not start."""


@dataclass(frozen=True)
class FreeTextSetup:
    gate: FreeTextGate
    route_policy: RoutePolicy


def _pipeline(name: str, ner_models: tuple[str, ...]) -> RedactionPipeline:
    try:
        available = build_pipelines(ner_models=ner_models)
    except Exception as e:  # a model that is not installed, an extra that is missing
        raise FreeTextConfigError(f"the redaction pipeline cannot be built: {e}") from e
    if name not in available:
        raise FreeTextConfigError(
            f"ELLA_FREE_TEXT_PIPELINE {name!r} is not a known pipeline; known: "
            + ", ".join(sorted(available))
        )
    return available[name]


def build_free_text(settings: Settings) -> FreeTextSetup:
    bound, instr = settings.free_text_bound, settings.free_text_instruction
    if bound == "point":
        release_bound: Literal["point", "wilson_lower"] = "point"
    elif bound == "wilson_lower":
        release_bound = "wilson_lower"
    else:
        raise FreeTextConfigError(
            f"ELLA_FREE_TEXT_BOUND must be point or wilson_lower, not {bound!r}"
        )
    if instr not in ("scrub", "gate"):
        raise FreeTextConfigError(
            f"ELLA_FREE_TEXT_INSTRUCTION must be scrub or gate, not {instr!r}"
        )
    release = ReleaseGate(
        min_recall={"NAME": settings.free_text_min_recall},
        min_samples=settings.free_text_min_samples,
        bound=release_bound,
        instruction_text="gate" if instr == "gate" else "scrub",
    )
    path, name = settings.free_text_qualification, settings.free_text_pipeline
    if path is None and not name:
        gate = FreeTextGate.closed(release)
    else:
        if not name:
            raise FreeTextConfigError(
                "ELLA_FREE_TEXT_QUALIFICATION is set but ELLA_FREE_TEXT_PIPELINE is not; "
                "the file says how a pipeline was measured, not which one to run"
            )
        pipeline = _pipeline(name, settings.free_text_ner_models)
        qual: Qualification | None = None
        if path is not None:
            try:
                qual = Qualification.load(path)
            except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as e:
                raise FreeTextConfigError(
                    f"the qualification file {path} cannot be used: {type(e).__name__}: {e}"
                ) from e
        gate = FreeTextGate(pipeline, qual, release)
        ok, why = gate.decision("T1")
        if ok:
            log.info("free-text gate open on pipeline %s", pipeline.fingerprint())
        else:
            log.warning("free-text gate closed: %s", why)
    return FreeTextSetup(gate, RoutePolicy(free_text=gate))


# ---- what the API and the web app show ----------------------------------------------------------
_RANK = {"free_text_redactor_failed": 3, "free_text_withheld": 2, "free_text_redacted": 1}
_STATE = {
    "free_text_redactor_failed": "redactor_failed",
    "free_text_withheld": "withheld",
    "free_text_redacted": "redacted",
}


def notice_view(report: dict[str, Any] | None) -> dict[str, Any]:
    """The structured notice for one run, from the `free_text` report the graphs return
    (`status` and `notices`). It holds codes, field names, counts and reasons, never text from the
    case, so a viewer may have it. `state` is the worst thing that happened to any field."""
    report = report or {}
    status = report.get("status") or {}
    items = []
    for n in report.get("notices") or []:
        item = {
            "code": n["code"], "source": n["source"], "chars": int(n.get("chars", 0)),
            "occurrences": int(n.get("occurrences", 1)), "reason": n.get("reason", ""),
        }  # fmt: skip
        if n.get("replaced"):
            item["replaced"] = dict(n["replaced"])
        items.append(item)
    items.sort(key=lambda i: (-_RANK.get(i["code"], 0), i["source"]))
    state = _STATE[items[0]["code"]] if items and items[0]["code"] in _STATE else "none"
    return {
        "state": state,
        "qualified": bool(status.get("qualified", False)),
        "gate_reason": str(status.get("reason", "")),
        "instruction_text": str(status.get("instruction_text", "scrub")),
        "pipeline": status.get("pipeline"),
        "notices": items,
    }


def gate_view(gate: FreeTextGate, *, detail: bool) -> dict[str, Any]:
    """The gate itself, for the status strip. Administrators also get the measurement and the
    threshold, which is what they need to decide whether to qualify a redactor."""
    s = gate.status("T1")
    out: dict[str, Any] = {
        "qualified": s["qualified"], "reason": s["reason"],
        "instruction_text": s["instruction_text"], "pipeline": s["pipeline"],
    }  # fmt: skip
    if detail:
        out["gate"] = s["gate"]
        out["components"] = s["components"]
        if "measured" in s:
            out["measured"] = s["measured"]
    return out


def policy_changed(stored: dict[str, Any] | None, gate: FreeTextGate) -> bool:
    """True when a stored run was made under a different pipeline or qualified state than the
    gate has now. Same test as `ReplayChatModel`."""
    then = (stored or {}).get("status") or {}
    if not then:
        return False
    now = gate.status("T1")
    return (then.get("pipeline"), then.get("qualified")) != (now["pipeline"], now["qualified"])
