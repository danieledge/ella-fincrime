"""Downloadable reports: the data dictionary and the data-quality findings.

Both are built from a run's statistics and the reviewers' decisions. They carry names, types,
formats as masks, code lists only for fields cleared to show values, and counts. No sampled
value of a personal field is in either.
"""

from __future__ import annotations

from typing import Any

from .canonical import BY_ID
from .draft import effective_target
from .model import Decision, FieldProposal, RunResult

DICT_COLUMNS = (
    "object",
    "object_kind",
    "entity",
    "source_field",
    "source_type",
    "canonical_target",
    "description",
    "status",
    "confidence",
    "needs_you",
    "transform",
    "personal_data_class",
    "null_rate",
    "distinct",
    "formats",
    "code_values",
    "notes",
)
DQ_COLUMNS = ("object", "dimension", "severity", "field", "finding", "affects")


def _transform_text(p: FieldProposal, d: Decision | None) -> str:
    tgt, tr, _ = effective_target(p, d)
    if tgt is None:
        return ""
    if tr.kind == "identity":
        return "none"
    bits: list[str] = [tr.kind]
    if tr.divisor:
        bits.append(f"divide by {tr.divisor}")
    if tr.currency_field:
        bits.append(f"exponent of {tr.currency_field}")
    if tr.mapping:
        bits.append(", ".join(f"{k}={v}" for k, v in list(tr.mapping.items())[:8]))
    return "; ".join(bits)


def dictionary(result: RunResult, decisions: dict[str, Decision]) -> list[dict[str, Any]]:
    by_col: dict[tuple[str, str], FieldProposal] = {}
    p: FieldProposal | None
    for p in result.proposals:  # the primary entity's proposal wins over an embedded one
        k = (p.object, p.source_field)
        if k not in by_col or "@" in by_col[k].key:
            by_col[k] = p
    kinds = {o.name: o.kind for o in result.schema_snapshot.objects}
    types = {
        (o.name, f.path.replace("[]", "")): f.type
        for o in result.schema_snapshot.objects
        for f in o.fields
    }
    codes = {(c.object, c.field): c for c in result.codes}
    rows: list[dict[str, Any]] = []
    for obj, prof in result.profiles.items():
        for path, cp in prof.columns.items():
            p = by_col.get((obj, path))
            d = decisions.get(p.key) if p else None
            tgt, _, status = effective_target(p, d) if p else (None, None, "unmapped")
            attr = BY_ID.get(tgt or "")
            cl = codes.get((obj, path))
            rows.append(
                {
                    "object": obj,
                    "object_kind": kinds.get(obj, ""),
                    "entity": (attr.entity if attr else (p.entity if p else "")) or "",
                    "source_field": path,
                    "source_type": types.get((obj, path.replace("[]", "")), cp.declared_type),
                    "canonical_target": tgt or "",
                    "description": (attr.description or attr.name.replace("_", " "))
                    if attr
                    else "",
                    "status": status,
                    "confidence": p.confidence if p else "",
                    "needs_you": bool(p.needs_you) if p else "",
                    "transform": _transform_text(p, d) if p else "",
                    "personal_data_class": result.pii[obj][path].data_class,
                    "null_rate": cp.null_rate,
                    "distinct": cp.distinct,
                    "formats": " | ".join(m for m, _ in cp.masks[:3]),
                    "code_values": ", ".join(f"{v.value}({v.count})" for v in cl.values[:20])
                    if cl and cl.values
                    else "",
                    "notes": "; ".join((p.flags if p else cp.flags)[:3]),
                }
            )
    return rows


def dq_rows(result: RunResult) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for o in result.dq.objects:
        for dim, score in o.scores.items():
            out.append(
                {
                    "object": o.object,
                    "dimension": dim,
                    "severity": "score",
                    "field": "",
                    "finding": f"{score}",
                    "affects": "",
                }
            )
        for f in o.findings:
            out.append(
                {
                    "object": f.object,
                    "dimension": f.dimension,
                    "severity": f.severity,
                    "field": f.field or "",
                    "finding": f.text,
                    "affects": ", ".join(f.impact),
                }
            )
    return out
