"""The evidence tabs of the triage screen: flows, timeline, network and records.

The server builds these from the evidence a triage run already stored. No new source query is
made. Each view is a view spec that names result handles; the rows are cut from the stored
snapshots by plain code, put in the handle store under the caller's name and read back through
`GET /handles/{id}/rows`, which masks them. Every spec carries the evidence id the rows came
from, so each figure on screen traces to a stored, hashed record.
"""

from __future__ import annotations

import time
from collections import defaultdict
from typing import Any

from ella_orchestration import validate_view_spec
from ella_orchestration.ask_nodes import derive_nodes
from ella_orchestration.viewspec import complete, degrade_to_table
from ella_tools.query import HandleMeta, infer_schema

from .deps import Services

_COLS_FLOW = [
    {"name": "source", "role": "id", "type": "text", "surrogate": "by:source_kind"},
    {"name": "source_kind", "role": "dimension", "type": "text", "surrogate": ""},
    {"name": "target", "role": "id", "type": "text", "surrogate": "by:target_kind"},
    {"name": "target_kind", "role": "dimension", "type": "text", "surrogate": ""},
    {"name": "amount", "role": "measure", "type": "number", "surrogate": ""},
    {"name": "payments", "role": "measure", "type": "integer", "surrogate": ""},
]
_COLS_DAY = [
    {"name": "date", "role": "time", "type": "date", "surrogate": ""},
    {"name": "credits", "role": "measure", "type": "number", "surrogate": ""},
    {"name": "debits", "role": "measure", "type": "number", "surrogate": ""},
    {"name": "payments", "role": "measure", "type": "integer", "surrogate": ""},
]
_RECORD_FIELDS = ("ts", "direction", "amount", "counterparty_id", "counterparty_country", "channel")

DOCUMENTS_NOTE = (
    "No document source is connected. Documents such as statements, ID files or adverse media "
    "would appear here once a source is connected and approved. Nothing is shown in its place."
)


def _evidence_by_tool(out: dict[str, Any], svc: Services) -> dict[str, str]:
    for e in out["evidence"]:
        if e["tool"] == "search_transactions":
            return {"transactions": e["evidence_id"]}
    return {}


def compose(
    svc: Services, *, subject: str, run_id: str, out: dict[str, Any], alert: dict[str, Any]
) -> list[dict[str, Any]]:
    """The four tab slots. A slot with nothing to show says why instead of drawing an empty chart."""
    assert svc.handles is not None  # noqa: S101
    handles = svc.handles
    ev = _evidence_by_tool(out, svc)
    run_evidence = {e["evidence_id"] for e in out["evidence"]}
    slots: list[dict[str, Any]] = []
    if "transactions" not in ev:
        why = "The transactions could not be retrieved, so there is nothing to draw."
        return [
            {"id": i, "label": label, "spec": None, "empty_reason": why}
            for i, label in _LABELS.items()
        ]
    eid = ev["transactions"]
    rows = svc.ledger.snapshot(eid)
    ws, we = alert["window_start"], alert["window_end"]
    in_window = [r for r in rows if ws <= r["ts"] <= we]
    bucket = int(time.time() // max(1, svc.settings.handle_ttl_s)) % 1000
    base = 2000 + bucket * 10

    def make(
        ordinal: int, data: list[dict[str, Any]], schema: list[dict[str, str]], label: str
    ) -> HandleMeta:
        prov = {
            "run_id": run_id, "label": label, "tool": "search_transactions",
            "definition_basis": "approved", "assumption": False, "as_of": svc.as_of,
            "derived_from_evidence": eid, "composed_by": "triage-views",
        }  # fmt: skip
        return handles.create(
            owner=subject, run_id=run_id, evidence_id=eid, ordinal=base + ordinal,
            rows=data, schema=schema, provenance=prov, assumption=False, salt=subject,
        )  # fmt: skip

    def finish(raw: dict[str, Any], main: HandleMeta, ordinal: int) -> dict[str, Any] | None:
        spec = complete(
            raw, run_id=run_id, node="triage_views", engine="triage-views",
            lookup=handles.meta, evidence_of=lambda h: (handles.meta(h) or main).evidence_id,
            ordinal=ordinal,
        )  # fmt: skip
        errs = validate_view_spec(spec, handles.meta, run_evidence)
        if errs:
            return degrade_to_table(
                main, run_id=run_id, notice="The view was replaced by a table.", ordinal=ordinal
            )
        return spec

    # Flows: money in to the account, money out of it, summed per counterparty.
    flows: dict[tuple[str, str, str, str], list[float]] = defaultdict(lambda: [0.0, 0])
    for r in in_window:
        cp = r["counterparty_id"]
        if r["direction"] == "credit":
            key = (cp, "merchant", r["account_id"], "acct")
        else:
            key = (r["account_id"], "acct", cp, "merchant")
        flows[key][0] += float(r["amount"])
        flows[key][1] += 1
    if flows:
        frows = [
            {"source": k[0], "source_kind": k[1], "target": k[2], "target_kind": k[3],
             "amount": round(v[0], 2), "payments": int(v[1])}
            for k, v in sorted(flows.items())
        ]  # fmt: skip
        m = make(1, frows, _COLS_FLOW, "flows")
        raw = {
            "kind": "sankey", "title": "Where the money came from and where it went",
            "caption": f"Payments from {ws} to {we}, summed per counterparty.",
            "data": {"handle": m.handle_id},
            "body": {"source": "source", "target": "target", "value": "amount",
                     "valueFormat": "currency"},
        }  # fmt: skip
        slots.append(
            {"id": "flows", "label": "Flows", "spec": finish(raw, m, 1), "empty_reason": None}
        )
    else:
        slots.append(_empty("flows", "No payments on this account in the alert window."))

    # Timeline: credits and debits per day over the whole period that was read.
    by_day: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0, 0])
    for r in rows:
        d = by_day[r["ts"]]
        d[0 if r["direction"] == "credit" else 1] += float(r["amount"])
        d[2] += 1
    if by_day:
        drows = [
            {"date": d, "credits": round(v[0], 2), "debits": round(v[1], 2), "payments": int(v[2])}
            for d, v in sorted(by_day.items())
        ]  # fmt: skip
        m = make(2, drows, _COLS_DAY, "timeline")
        raw = {
            "kind": "timeseries", "title": "Credits and debits by day",
            "caption": "The whole period that was read, with the alert window marked.",
            "data": {"handle": m.handle_id},
            "body": {
                "x": "date",
                "series": [
                    {"field": "credits", "label": "Credits", "mark": "bar", "format": "currency"},
                    {"field": "debits", "label": "Debits", "mark": "bar", "format": "currency"},
                ],
                "annotations": [
                    {"at": ws, "label": "Alert window starts"},
                    {"at": we, "label": "Alert window ends"},
                ],
            },
        }  # fmt: skip
        slots.append(
            {"id": "timeline", "label": "Timeline", "spec": finish(raw, m, 2), "empty_reason": None}
        )
    else:
        slots.append(_empty("timeline", "No payments were read for this account."))

    # Network: who this account paid or was paid by, as the ask path builds a graph, so
    # "expand links" works on it in the same way.
    pairs: dict[tuple[str, str], list[float]] = defaultdict(lambda: [0, 0.0])
    for r in rows:
        p = pairs[(r["account_id"], r["counterparty_id"])]
        p[0] += 1
        p[1] += float(r["amount"])
    if pairs and svc.semantic is not None:
        erows = [
            {"account_id": a, "counterparty_id": c, "n": int(v[0]), "total": round(v[1], 2)}
            for (a, c), v in sorted(pairs.items(), key=lambda kv: -kv[1][1])
        ]  # fmt: skip
        schema = infer_schema(erows, svc.semantic, "transactions", {})
        edges = make(3, erows, schema, "network edges")
        derived = derive_nodes(schema, erows)
        if derived:
            nrows, nschema = derived
            nodes = make(4, nrows, nschema, "network nodes")
            raw = {
                "kind": "graph", "title": "Who the account deals with",
                "caption": "Account and counterparties over the whole period that was read.",
                "data": {"nodes": nodes.handle_id, "edges": edges.handle_id},
                "body": {"layout": "force", "edgeWeight": "total"},
            }  # fmt: skip
            slots.append(
                {
                    "id": "network",
                    "label": "Network",
                    "spec": finish(raw, edges, 3),
                    "empty_reason": None,
                }
            )
        else:
            slots.append(_empty("network", "The graph could not be built from this evidence."))
    else:
        slots.append(_empty("network", "No counterparties were found for this account."))

    # Records: the transactions themselves, as a table.
    if rows:
        recs = [{k: r.get(k) for k in _RECORD_FIELDS} for r in in_window or rows]
        schema = infer_schema(recs, svc.semantic, "transactions", {}) if svc.semantic else []
        m = make(5, recs, schema, "records")
        raw = {
            "kind": "table",
            "title": "Payments in the alert window" if in_window else "Payments that were read",
            "data": {"handle": m.handle_id},
            "body": {"columns": [{"field": f, "label": f.replace("_", " ")} for f in _RECORD_FIELDS]},
        }  # fmt: skip
        slots.append(
            {"id": "records", "label": "Records", "spec": finish(raw, m, 5), "empty_reason": None}
        )
    else:
        slots.append(_empty("records", "No payments were read for this account."))
    order = list(_LABELS)
    slots.sort(key=lambda s: order.index(s["id"]))
    return slots


_LABELS = {"flows": "Flows", "timeline": "Timeline", "network": "Network", "records": "Records"}


def _empty(slot: str, why: str) -> dict[str, Any]:
    return {"id": slot, "label": _LABELS[slot], "spec": None, "empty_reason": why}
