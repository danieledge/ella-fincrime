"""The model's part in mapping: rank within the shortlist and explain. It cannot add a field.

The model receives safe cards only (see privacy.py) and answers in a fixed JSON shape. A
choice outside the deterministic shortlist fails schema validation, gets one repair attempt
and is then dropped. The effect on a proposal is deliberately one-sided: agreement changes
nothing (the calibrated confidence stays what was measured), a near-tie can be broken
towards the model's choice with a lower confidence, and a disagreement only raises a flag.
"""

from __future__ import annotations

import json
from typing import Any

from ella_domain import AuditSink
from ella_llm import (
    ChatMessage,
    ChatModelPort,
    ChatRequest,
    StructuredOutputError,
    generate_structured,
)

from .model import FieldProposal, ObjectEntity
from .privacy import LeakGate

PROMPT_VERSION = "discovery-map/1"
BATCH = 40
UNMAPPED = "UNMAPPED"

SYSTEM = (
    "You help map the fields of a data source to a canonical model for financial-crime "
    "investigation. You see field names, types, statistics, format masks and, for codes, "
    "frequent values. You never see raw data. For each field choose exactly one target from "
    "its shortlist, or UNMAPPED when none fits. Do not invent targets. Reply with JSON only, "
    "in the schema given. Keep each rationale under 200 characters and cite only the facts "
    "you were given."
)


def schema_for(entity_choices: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["fields"],
        "properties": {
            "entity": {
                "type": "object",
                "additionalProperties": False,
                "required": ["choice", "confidence", "rationale"],
                "properties": {
                    "choice": {"type": ["string", "null"], "enum": [*entity_choices, None]},
                    "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                    "rationale": {"type": "string", "maxLength": 300},
                },
            },
            "fields": {
                "type": "array",
                "maxItems": 200,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["ref", "choice", "confidence", "rationale"],
                    "properties": {
                        "ref": {"type": "string", "maxLength": 12},
                        "choice": {"type": "string", "maxLength": 80},
                        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                        "rationale": {"type": "string", "maxLength": 300},
                    },
                },
            },
        },
    }


def _semantic(allowed: dict[str, set[str]], entities: list[str]) -> Any:
    def check(data: Any) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for f in data.get("fields", []):
            ref = f["ref"]
            if ref not in allowed:
                out.append(f"unknown field ref {ref}")
                continue
            if ref in seen:
                out.append(f"field {ref} answered twice")
            seen.add(ref)
            if f["choice"] != UNMAPPED and f["choice"] not in allowed[ref]:
                out.append(f"{ref}: {f['choice']} is not in its shortlist")
        ent = data.get("entity")
        if ent and ent.get("choice") is not None and ent["choice"] not in entities:
            out.append(f"entity {ent['choice']} is not a candidate")
        return out

    return check


class LlmOutcome:
    def __init__(self) -> None:
        self.fields: dict[str, dict[str, Any]] = {}  # "object::field" -> answer
        self.entities: dict[str, dict[str, Any]] = {}
        self.rejected = 0
        self.calls = 0
        self.errors: list[str] = []


def run_llm(
    model: ChatModelPort,
    *,
    run_id: str,
    objects: list[dict[str, Any]],
    gate: LeakGate,
    audit: AuditSink | None,
) -> LlmOutcome:
    """`objects` items: {object, entity_candidates, entity_scores, cards: [(key, card)]}."""
    out = LlmOutcome()
    for obj in objects:
        cards: list[tuple[str, dict[str, Any]]] = obj["cards"]
        for i in range(0, max(1, len(cards)), BATCH):
            batch = cards[i : i + BATCH]
            refs = {f"c{i + n}": (key, c) for n, (key, c) in enumerate(batch)}
            payload: dict[str, Any] = {
                "task": "map_fields",
                "prompt_version": PROMPT_VERSION,
                "object": obj["safe_name"],
                "entity_candidates": obj["entity_scores"],
                "fields": [{"ref": r, **c} for r, (_, c) in refs.items()],
            }
            allowed = {r: {s["target"] for s in c["shortlist"]} for r, (_, c) in refs.items()}
            entities = [s["entity"] for s in obj["entity_scores"]]
            text = json.dumps(payload, sort_keys=True)
            gate.check(text, f"llm:{obj['safe_name']}")
            req = ChatRequest(
                messages=(ChatMessage("system", SYSTEM), ChatMessage("user", text)),
                prompt_version=PROMPT_VERSION, run_id=run_id, task="discovery.map",
                label="tokenised", max_tokens=4096,
            )  # fmt: skip
            out.calls += 1
            try:
                res = generate_structured(
                    model,
                    req,
                    schema_for(entities),
                    semantic=_semantic(allowed, entities),
                    schema_name="discovery_map",
                )
            except StructuredOutputError as e:
                out.rejected += len(refs)
                out.errors.append(f"{obj['object']}: {str(e)[:160]}")
                if audit:
                    audit.record(
                        "discovery.llm_rejected", {"run_id": run_id, "object": obj["object"]}
                    )
                continue
            for f in res.data.get("fields", []):
                key, _ = refs[f["ref"]]
                out.fields[key] = f
            ent = res.data.get("entity")
            if ent and i == 0:
                out.entities[obj["object"]] = ent
    return out


def apply_llm(
    proposals: list[FieldProposal], entities: dict[str, ObjectEntity], out: LlmOutcome
) -> list[FieldProposal]:
    """Fold the answers in. One-sided: see the module note."""
    res: list[FieldProposal] = []
    for p in proposals:
        ans = out.fields.get(p.key)
        if ans is None:
            res.append(p)
            continue
        choice = None if ans["choice"] == UNMAPPED else ans["choice"]
        note = {
            "choice": ans["choice"], "confidence": ans["confidence"],
            "rationale": ans["rationale"], "agrees": choice == p.target,
        }  # fmt: skip
        upd: dict[str, Any] = {"llm": note, "explanation": ans["rationale"]}
        if choice != p.target:
            alts = {a.target: a.score for a in p.alternatives}
            near_tie = (
                p.alternatives
                and (
                    p.raw_score
                    - max((a.score for a in p.alternatives if a.target != p.target), default=0)
                )
                < 0.08
            )
            if choice in alts and near_tie and choice is not None:
                upd.update(
                    target=choice, confidence=min(p.confidence, 0.6), needs_you=True,
                    flags=[*p.flags, f"model broke a near tie towards {choice}"],
                )  # fmt: skip
            else:
                upd.update(
                    confidence=round(p.confidence * 0.85, 4), needs_you=True,
                    flags=[*p.flags, f"model suggests {choice or 'leave unmapped'}"],
                )  # fmt: skip
        res.append(p.model_copy(update=upd))
    for name, e in out.entities.items():
        cur = entities.get(name)
        if cur and e["choice"] != cur.entity:
            entities[name] = cur.model_copy(
                update={
                    "needs_you": True,
                    "llm_note": f"model suggests {e['choice']}: {e['rationale']}",
                }
            )
    return res
