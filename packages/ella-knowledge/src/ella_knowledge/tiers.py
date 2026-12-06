"""Confidence from signals, review tier from confidence and impact, and the QA sample.

Confidence is computed from what was observed, never reported by the model. The signals and
their effects are stored on the item, so the reviewer can see why a number is what it is.

Tiers (docs/knowledge-bootstrap.md 6.6, with the owner's decisions of 2026-12-06):
  A  extracted by code or read from a structured source, checked against data, no conflict, no
     flag: eligible for bulk accept with a QA sample;
  B  one-key accept after looking at the source and the check;
  C  individual review: any conflict, injection flag, failed or missing check on an executable
     item, anything that could not be translated, or low confidence.

Machine-drafted descriptions do not demote an item (owner decision, as recorded: they may be
bulk accepted with sampling and are labelled machine-drafted until a person edits them), unless
the run was started with `bulk_machine_text=False`.
"""

from __future__ import annotations

import math
import random
from typing import Any

from ella_domain import sha256_hex

from .model import Band, Batch, Item, Signal, Tier

BASE = {"static_code": 0.70, "structured": 0.75, "static_doc": 0.50}
FLAG_EFFECT = {
    "injection": -0.20, "redacted_content": -0.10, "long_literal": -0.05, "joined": -0.10,
    "opaque": -0.20, "unsupported": -0.30, "unmapped": -0.30,
}  # fmt: skip


def _band(x: float) -> Band:
    return "high" if x >= 0.8 else "medium" if x >= 0.55 else "low"


def score(item: Item, *, bulk_machine_text: bool = True, open_conflict: bool = False) -> None:
    sig: list[Signal] = [Signal(name="origin " + item.origin, effect=BASE[item.origin])]
    v = item.validation or {}
    status = v.get("status")
    executable = item.type in ("concept", "code_list", "field_def", "lineage")
    if status == "ok":
        sig.append(
            Signal(
                name="checked against data", effect=0.15, note="the live schema and values agree"
            )
        )
    elif status == "flagged":
        sig.append(
            Signal(
                name="check against data flagged it",
                effect=-0.25,
                note=", ".join(v.get("flags", [])),
            )
        )
    elif executable and item.type != "term":
        sig.append(
            Signal(
                name="not checked against data", effect=0.0, note=v.get("reason", "no check ran")
            )
        )
    for f in item.flags:
        if f in FLAG_EFFECT:
            sig.append(Signal(name=f, effect=FLAG_EFFECT[f]))
    agree = [ln for ln in item.links if ln.get("agrees")]
    if agree:
        sig.append(Signal(name="a document says the same", effect=0.05))
    if open_conflict:
        sig.append(Signal(name="document and code disagree", effect=-0.25))
    if item.machine_drafted and not bulk_machine_text:
        sig.append(Signal(name="machine-drafted text", effect=-0.10))
    total = max(0.0, min(1.0, sum(s.effect for s in sig)))
    # without a data check an executable item stays at medium at best
    if executable and status not in ("ok", "flagged") and total > 0.74:
        total = 0.74
        sig.append(Signal(name="capped at medium: no data check", effect=0.0))
    item.signals, item.confidence, item.band = sig, round(total, 3), _band(total)
    item.tier = _tier(item, status, open_conflict, bulk_machine_text)


def _tier(item: Item, status: Any, open_conflict: bool, bulk_machine_text: bool) -> Tier:
    blockers = {"injection", "unsupported", "unmapped", "opaque"}
    if open_conflict or blockers & set(item.flags) or item.band == "low" or status == "flagged":
        return "C"
    if item.type == "concept" and not item.payload.get("expr"):
        return "C"
    if item.type == "term":
        return "B"
    if item.machine_drafted and not bulk_machine_text:
        return "B"
    soft = {"joined", "long_literal", "redacted_content"}
    if status == "ok" and item.band == "high" and not soft & set(item.flags):
        return "A"
    return "B"


def impact_of(item: Item, dependants: int) -> int:
    return 1 + len(item.links) + dependants + (2 if item.conflict_ids else 0)


def qa_sample_size(n: int) -> int:
    """The larger of 20 and 1.5 x sqrt(n), capped at 60; the whole batch when it has 20 or fewer."""
    if n <= 20:
        return n
    return min(60, max(20, math.ceil(1.5 * math.sqrt(n))), n)


def allowed_errors(n: int) -> int:
    return 0 if n < 200 else 1


def draw_sample(item_ids: list[str], seed: int) -> list[str]:
    """Reproducible from the seed and the frozen membership; the reviewer cannot choose."""
    ids = sorted(item_ids)
    k = qa_sample_size(len(ids))
    return sorted(random.Random(seed).sample(ids, k))  # noqa: S311  (sampling, not security)


def form_batches(run_id: str, items: list[Item]) -> list[Batch]:
    groups: dict[tuple[str, str], list[Item]] = {}
    for i in items:
        if i.tier == "A" and i.state == "pending":
            groups.setdefault((i.type, i.citations[0].path), []).append(i)
    out = []
    for (typ, src), members in sorted(groups.items()):
        ids = sorted(m.id for m in members)
        out.append(
            Batch(
                id="bt_" + sha256_hex(f"{run_id}|{typ}|{src}")[:10],
                run_id=run_id,
                type=typ,  # type: ignore[arg-type]
                source=src,
                item_ids=ids,
                allowed_errors=allowed_errors(len(ids)),
            )
        )
    return out


def queue_key(item: Item) -> tuple[int, int, float, str]:
    rank = {"C": 0, "B": 1, "A": 2}[item.tier]
    return (rank, -item.impact, item.confidence, item.id)
