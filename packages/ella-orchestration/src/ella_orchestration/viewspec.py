"""View spec validation, completion and degradation.

The model proposes the shape of a view (kind, title, handle, field names). The server fills
everything that can be computed (id, version, row counts, evidence ids, the accessibility
summary), validates against the JSON Schemas under schemas/view-spec/, checks that handles
and fields exist, allows one repair attempt, and otherwise degrades to a plain table.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Any

from ella_domain import hash_json
from ella_tools.query import HandleMeta
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

KINDS = ("table", "stat-tiles", "timeseries", "sankey", "graph", "distribution", "comparison")
MAX_VIEWS = 4
LookupHandle = Callable[[str], HandleMeta | None]


def schema_dir() -> Path:
    env = os.environ.get("ELLA_VIEWSPEC_SCHEMAS")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[4] / "schemas" / "view-spec"


@lru_cache(maxsize=1)
def _registry() -> tuple[Registry, dict[str, dict[str, Any]]]:
    docs: dict[str, dict[str, Any]] = {}
    reg: Registry = Registry()
    for f in sorted(schema_dir().glob("*.schema.json")):
        doc = json.loads(f.read_text(encoding="utf-8"))
        docs[f.name] = doc
        reg = reg.with_resource(f.name, Resource.from_contents(doc))
        reg = reg.with_resource(doc["$id"], Resource.from_contents(doc))
    return reg, docs


def schema_errors(spec: dict[str, Any]) -> list[str]:
    reg, docs = _registry()
    kind = spec.get("kind")
    name = f"{kind}.schema.json"
    if not isinstance(kind, str) or name not in docs:
        return [f"kind {kind!r} is not in the catalogue {list(KINDS)}"]
    v = Draft202012Validator(docs[name], registry=reg)
    errs = sorted(v.iter_errors(spec), key=lambda e: list(e.absolute_path))
    return [
        f"{'/'.join(str(p) for p in e.absolute_path) or '(spec)'}: {e.message}"[:300]
        for e in errs[:12]
    ]


def _handles_of(spec: dict[str, Any]) -> list[str]:
    data = spec.get("data") or {}
    body = spec.get("body") or {}
    hs = [
        v
        for k, v in data.items()
        if k in ("handle", "nodes", "edges", "left", "right") and isinstance(v, str)
    ]
    hs += [t["handle"] for t in body.get("tiles", []) if isinstance(t, dict) and "handle" in t]
    hs += [
        t["compareTo"]["handle"]
        for t in body.get("tiles", [])
        if isinstance(t, dict) and isinstance(t.get("compareTo"), dict)
    ]
    if isinstance(body.get("peerGroup"), dict):
        hs.append(body["peerGroup"]["handle"])
    return hs


def semantic_errors(
    spec: dict[str, Any], lookup: LookupHandle, known_evidence: set[str]
) -> list[str]:
    errs: list[str] = []
    metas: dict[str, HandleMeta] = {}
    for h in _handles_of(spec):
        m = lookup(h)
        if m is None:
            errs.append(f"handle {h} does not exist, has expired, or is not yours")
        else:
            metas[h] = m
    for e in spec.get("evidence", []):
        if e not in known_evidence:
            errs.append(f"evidence {e} is not part of this run")
    if errs:
        return errs
    main = (spec.get("data") or {}).get("handle") or (spec.get("data") or {}).get("left")
    cols = {c["name"] for c in metas[main].schema} if main in metas else set()
    body = spec.get("body") or {}
    wanted: list[str] = []
    for k in ("source", "target", "value", "x", "groupBy", "field", "keyField", "rowEvidenceField"):
        if isinstance(body.get(k), str):
            wanted.append(body[k])
    wanted += [c["field"] for c in body.get("columns", []) + body.get("attributes", [])]
    wanted += [s["field"] for s in body.get("series", [])]
    if isinstance(body.get("sort"), dict):
        wanted.append(body["sort"]["field"])
    if spec.get("kind") != "stat-tiles" and spec.get("kind") != "graph":
        errs += [f"field '{w}' is not a column of {main}" for w in wanted if w not in cols]
    for t in body.get("tiles", []):
        tm = metas.get(t.get("handle", ""))
        if tm and t["field"] not in {c["name"] for c in tm.schema}:
            errs.append(f"field '{t['field']}' is not a column of {t['handle']}")
    if spec.get("kind") == "graph":
        em = metas.get(spec["data"]["edges"])
        for k in ("edgeWeight", "clusterBy"):
            if (
                isinstance(body.get(k), str)
                and em
                and body[k] not in {c["name"] for c in em.schema}
            ):
                errs.append(f"field '{body[k]}' is not a column of the edges handle")
    return errs


def a11y_summary(spec: dict[str, Any], metas: dict[str, HandleMeta]) -> str:
    """Computed from the stored summary, not written by the model."""
    kind = spec.get("kind", "view")
    data = spec.get("data") or {}
    main = metas.get(data.get("handle") or data.get("edges") or data.get("left") or "")
    if kind == "stat-tiles":
        n = len((spec.get("body") or {}).get("tiles", []))
        return f"{n} figure{'s' if n != 1 else ''}, listed with labels."
    if main is None:
        return f"{kind} view."
    n = main.row_count
    cols = ", ".join(c["name"] for c in main.schema[:6])
    label = {
        "table": "Table", "timeseries": "Time series", "sankey": "Flow diagram",
        "graph": "Network", "distribution": "Distribution", "comparison": "Comparison",
    }.get(kind, "View")  # fmt: skip
    extra = ""
    for name, st in main.summary.get("stats", {}).items():
        if (
            isinstance(st, dict)
            and "sum" in st
            and kind in ("timeseries", "sankey", "distribution")
        ):
            extra = f" {name}: total {st['sum']}, from {st['min']} to {st['max']}."
            break
    return f"{label} of {n} row{'s' if n != 1 else ''}. Columns: {cols}.{extra}"[:600]


def complete(
    raw: dict[str, Any],
    *,
    run_id: str,
    node: str,
    engine: str,
    lookup: LookupHandle,
    evidence_of: Callable[[str], str | None],
    ordinal: int,
) -> dict[str, Any]:
    """Fill the server-owned fields. The model's values for them are ignored."""
    spec: dict[str, Any] = {
        k: raw[k] for k in ("kind", "title", "caption", "data", "body") if k in raw
    }
    spec["specVersion"] = "1.0"
    spec.setdefault("body", {})
    spec.setdefault("data", {})
    spec["id"] = "vs_" + hash_json([run_id, ordinal, spec.get("kind", ""), spec["data"]])[:10]
    spec["provenance"] = {"runId": run_id, "node": node, "engine": engine}
    metas: dict[str, HandleMeta] = {}
    for h in _handles_of(spec):
        m = lookup(h)
        if m:
            metas[h] = m
    data = spec["data"]
    if isinstance(data, dict):
        main = data.get("handle")
        if isinstance(main, str) and main in metas:
            data["rowCount"] = metas[main].row_count
            data.setdefault("sampled", False)
        if (
            spec.get("kind") == "graph"
            and isinstance(data.get("edges"), str)
            and data["edges"] in metas
        ):
            data["edgeCount"] = metas[data["edges"]].row_count
            if data.get("nodes") in metas:
                data["nodeCount"] = metas[data["nodes"]].row_count
            data.setdefault("sampled", False)
    spec["evidence"] = sorted({e for h in metas for e in [evidence_of(h)] if e})
    spec["a11y"] = {"summary": a11y_summary(spec, metas)}
    if isinstance(spec.get("title"), str):
        spec["title"] = spec["title"][:200]
    return spec


def validate_view_spec(
    spec: dict[str, Any], lookup: LookupHandle, known_evidence: set[str]
) -> list[str]:
    errs = schema_errors(spec)
    return errs or semantic_errors(spec, lookup, known_evidence)


def degrade_to_table(meta: HandleMeta, *, run_id: str, notice: str, ordinal: int) -> dict[str, Any]:
    cols = meta.schema[:12]
    return {
        "specVersion": "1.0",
        "id": "vs_" + hash_json([run_id, ordinal, "fallback", meta.handle_id])[:10],
        "kind": "table",
        "title": "Result table",
        "notice": notice[:500],
        "data": {"handle": meta.handle_id, "rowCount": meta.row_count, "sampled": False},
        "evidence": [meta.evidence_id],
        "provenance": {"runId": run_id, "node": "choose_views", "engine": "fallback"},
        "a11y": {"summary": f"Table of {meta.row_count} rows."},
        "body": {
            "columns": [{"field": c["name"], "label": c["name"].replace("_", " ")} for c in cols]
        },
    }
