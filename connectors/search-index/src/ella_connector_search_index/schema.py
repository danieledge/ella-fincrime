"""Mapping introspection, shaped for the self-discovery profiler.

`flatten_mapping` turns an index mapping into one record per field path. `introspect` builds
the whole picture of what the account can see: cluster, indices, aliases, data streams,
fields with analyser, multi-fields and nesting, and field capabilities. It reads metadata
only and never samples documents.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SubField(_M):
    name: str
    type: str


class FieldInfo(_M):
    path: str
    type: str
    nested: bool = False  # sits under a `nested` object, so it needs a nested query
    nested_path: str | None = None  # the closest `nested` ancestor, which that query names
    analyzer: str | None = None
    index: bool = True
    ignore_above: int | None = None
    format: str | None = None
    subfields: list[SubField] = []
    searchable: bool | None = None  # from _field_caps
    aggregatable: bool | None = None
    caps_types: list[str] = []  # more than one means conflicting mappings across indices


class IndexInfo(_M):
    name: str
    kind: str  # index | alias | data_stream
    aliases: list[str] = []
    doc_count: int | None = None
    store_size: str | None = None
    fields: list[FieldInfo] = []
    dynamic_templates: list[str] = []  # template names only


class ClusterInfo(_M):
    product: str
    version: str
    cluster_name: str | None = None


class SearchIndexSchema(_M):
    """Input for the self-discovery profiler's schema stage."""

    connector_id: str
    cluster: ClusterInfo
    scope: list[str]
    indices: list[IndexInfo]
    gaps: list[str] = []  # what the account could not read, so nothing is silently missing


def flatten_mapping(
    props: dict[str, Any], prefix: str = "", nested: bool = False, nested_path: str | None = None
) -> list[FieldInfo]:
    out: list[FieldInfo] = []
    for name, spec in sorted(props.items()):
        if not isinstance(spec, dict):
            continue
        path = f"{prefix}{name}"
        ftype = str(spec.get("type", "object"))
        sub = [
            SubField(name=k, type=str(v.get("type", "?")))
            for k, v in sorted((spec.get("fields") or {}).items())
            if isinstance(v, dict)
        ]
        child_nested = nested or ftype == "nested"
        child_path = path if ftype == "nested" else nested_path
        if "properties" in spec:
            out.append(FieldInfo(path=path, type=ftype, nested=nested, nested_path=nested_path))
            out += flatten_mapping(spec["properties"], path + ".", child_nested, child_path)
            continue
        out.append(
            FieldInfo(
                path=path,
                type=ftype,
                nested=nested,
                nested_path=nested_path,
                analyzer=spec.get("analyzer"),
                index=bool(spec.get("index", True)),
                ignore_above=spec.get("ignore_above"),
                format=spec.get("format"),
                subfields=sub,
            )
        )
    return out


def merge_fields(mappings: dict[str, Any]) -> list[FieldInfo]:
    """Merge the mappings of several concrete indices behind one name. Type conflicts are kept."""
    merged: dict[str, FieldInfo] = {}
    conflicts: dict[str, set[str]] = {}
    for body in mappings.values():
        props = (body.get("mappings") or {}).get("properties") or {}
        for f in flatten_mapping(props):
            conflicts.setdefault(f.path, set()).add(f.type)
            merged.setdefault(f.path, f)
    for path, types in conflicts.items():
        if len(types) > 1:
            merged[path] = merged[path].model_copy(update={"caps_types": sorted(types)})
    return [merged[k] for k in sorted(merged)]


def dynamic_template_names(mappings: dict[str, Any]) -> list[str]:
    names: set[str] = set()
    for body in mappings.values():
        for t in (body.get("mappings") or {}).get("dynamic_templates") or []:
            names.update(t.keys())
    return sorted(names)
