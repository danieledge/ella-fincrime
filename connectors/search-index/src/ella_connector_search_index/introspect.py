"""Metadata sweep for the profiler. GET requests only; documents are never read."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import Any

from ella_connector_sdk import ConnectorError

from .connector import SearchIndexConnector
from .schema import (
    ClusterInfo,
    FieldInfo,
    IndexInfo,
    SearchIndexSchema,
    dynamic_template_names,
    merge_fields,
)


def introspect(conn: SearchIndexConnector) -> SearchIndexSchema:
    conn._monitor.require_usable()  # same fail-closed rule as the verbs
    ops, cfg = conn._ops, conn._cfg
    gaps: list[str] = []

    def tolerant(what: str, fn: Callable[[], Any], default: Any) -> Any:
        try:
            return fn()
        except ConnectorError as e:
            gaps.append(f"{what}: {e}")
            return default

    expr = ",".join(cfg.indices)
    info = tolerant("cluster info", ops.info, {})
    version = info.get("version") or {}
    cat = {
        r["index"]: r
        for r in tolerant("index list", lambda: ops.cat_indices(expr), [])
        if "index" in r
    }
    alias_map: dict[str, list[str]] = {}
    for index, body in tolerant("aliases", lambda: ops.aliases(expr), {}).items():
        for a in (body.get("aliases") or {}) if isinstance(body, dict) else {}:
            alias_map.setdefault(a, []).append(index)
    streams = {
        s["name"]: s
        for s in tolerant("data streams", lambda: ops.data_streams(expr), [])
        if "name" in s
    }
    if not cat and not alias_map and not streams:  # no listing rights: fall back to the scope
        cat = {p: {} for p in cfg.indices if "*" not in p}
    out: list[IndexInfo] = []
    names: list[tuple[str, str]] = (
        [(n, "index") for n in sorted(cat) if not n.startswith(".ds-")]
        + [(n, "alias") for n in sorted(alias_map)]
        + [(n, "data_stream") for n in sorted(streams)]
    )
    for name, kind in names:
        mappings: dict[str, Any] = tolerant(f"mapping of {name}", partial(ops.mapping, name), {})
        fields: list[FieldInfo] = merge_fields(mappings)
        caps = tolerant(f"field capabilities of {name}", partial(ops.field_caps, name), {})
        enriched = []
        for f in fields:
            c = caps.get(f.path) or {}
            types = sorted(c)
            first = c[types[0]] if types else {}
            enriched.append(
                f.model_copy(
                    update={
                        "searchable": first.get("searchable"),
                        "aggregatable": first.get("aggregatable"),
                        "caps_types": types if len(types) > 1 else f.caps_types,
                    }
                )
            )
        row = cat.get(name, {})
        out.append(
            IndexInfo(
                name=name,
                kind=kind,
                aliases=sorted(a for a, idx in alias_map.items() if name in idx),
                doc_count=int(row["docs.count"]) if row.get("docs.count") else None,
                store_size=row.get("store.size"),
                fields=enriched,
                dynamic_templates=dynamic_template_names(mappings),
            )
        )
    return SearchIndexSchema(
        connector_id=conn.manifest.id,
        cluster=ClusterInfo(
            product=conn._product,
            version=str(version.get("number", "")),
            cluster_name=info.get("cluster_name"),
        ),
        scope=list(cfg.indices),
        indices=out,
        gaps=gaps,
    )
