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
    cat: dict[str, dict[str, Any]] = {}
    alias_map: dict[str, list[str]] = {}
    streams: dict[str, dict[str, Any]] = {}
    counts: dict[str, int] = {}
    try:  # the full listing needs cluster-level rights that a data reader often lacks
        cat = {r["index"]: r for r in ops.cat_indices(expr) if "index" in r}
        counts = {k: int(r["docs.count"]) for k, r in cat.items() if r.get("docs.count")}
        for index, body in ops.aliases(expr).items():
            for a in (body.get("aliases") or {}) if isinstance(body, dict) else {}:
                alias_map.setdefault(a, []).append(index)
        streams = {s["name"]: s for s in ops.data_streams(expr) if "name" in s}
    except ConnectorError:
        # what read rights do allow: names from the resolve API, counts from the stats API. Asked
        # one scope entry at a time, so an entry the account cannot read does not hide the rest.
        cat, alias_map, streams, counts = {}, {}, {}, {}
        for entry in cfg.indices:
            resolved = tolerant(f"name resolution of {entry}", partial(ops.resolve, entry), {})
            for r in resolved.get("indices") or []:
                if r.get("name"):
                    cat[r["name"]] = {}
            for a in resolved.get("aliases") or []:
                for backing in a.get("indices") or []:
                    if a.get("name"):
                        alias_map.setdefault(a["name"], []).append(backing)
            for d in resolved.get("data_streams") or []:
                if d.get("name"):
                    streams[d["name"]] = {"name": d["name"]}
            counts.update(
                tolerant(f"document counts of {entry}", partial(ops.doc_counts, entry), {})
            )
        # an alias also resolves its backing indices as indices; list only the alias
        hidden = {b for backing in alias_map.values() for b in backing}
        cat = {k: v for k, v in cat.items() if k not in hidden or k in cfg.indices}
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
        n_docs = counts.get(name)
        if n_docs is None and kind == "alias":
            backing_counts = [counts[b] for b in alias_map.get(name, []) if b in counts]
            n_docs = sum(backing_counts) if backing_counts else None
        out.append(
            IndexInfo(
                name=name,
                kind=kind,
                aliases=sorted(a for a, idx in alias_map.items() if name in idx),
                doc_count=n_docs,
                store_size=row.get("store.size"),
                fields=enriched,
                dynamic_templates=dynamic_template_names(mappings),
            )
        )
    gaps.extend(_security_notes(cfg.role_definitions))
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


def _security_notes(roles: dict[str, dict[str, object]]) -> list[str]:
    """What the account's own role definitions (supplied by its administrator) hide from it.

    Field-level security removes fields from both the mapping and the documents, so the client
    cannot see that anything is missing; the role definition is the only place that says so.
    """
    out: list[str] = []
    for name, d in sorted(roles.items()):
        perms = d.get("index_permissions")
        for ip in perms if isinstance(perms, list) else []:
            if not isinstance(ip, dict):
                continue
            where = ", ".join(str(x) for x in ip.get("index_patterns") or [])
            fls = [str(x) for x in ip.get("fls") or []]
            masked = [str(x) for x in ip.get("masked_fields") or []]
            if fls:
                out.append(
                    f"role {name}: field-level security on {where} ({', '.join(fls)}); fields "
                    "excluded this way are absent from mappings and documents and cannot be "
                    "profiled or mapped"
                )
            if masked:
                out.append(
                    f"role {name}: masked fields on {where} ({', '.join(masked)}); values are "
                    "hashed for this account, so their format and codes cannot be read"
                )
            if ip.get("dls"):
                out.append(
                    f"role {name}: document-level security on {where}; the account sees a subset "
                    "of the documents, so counts and distributions describe that subset only"
                )
    return out
