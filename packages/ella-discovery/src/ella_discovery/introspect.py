"""Schema introspection through the connectors' describe verbs, with metadata enrichment.

`describe` is the contract every connector has. Where the connector package offers a richer
metadata sweep (search-index mappings with aliases, data streams, field capabilities and
document counts; SQL Server keys, foreign keys and row estimates), it is used as well. All of
it is metadata: no document or row is read here. What a credential cannot see is recorded as a
gap, so the coverage report can tell "absent in the source" from "not visible to this account".
"""

from __future__ import annotations

import fnmatch
import hashlib
import re
from typing import Any

from ella_connector_sdk import (
    ConnectorError,
    PermissionDenied,
    ReadOnlyConnector,
    UnknownDataset,
    WriteCapabilityDetected,
)

from .model import FieldSchema, ObjectSchema, SchemaSnapshot, ScopeSpec

_VIEW_NAME = re.compile(r"(^|_)(vw|v|view)($|_)", re.I)
_ROLLOVER = re.compile(r"(\d{4}[.\-]\d{2}([.\-]\d{2})?|\d{6})$")


def unwrap(connector: ReadOnlyConnector) -> Any:
    """The connector behind a `ManagedConnector`-style wrapper, for the metadata helpers."""
    seen = connector
    for _ in range(4):
        inner = getattr(seen, "_inner", None)
        if inner is None:
            break
        seen = inner
    return seen


def source_class(connector: ReadOnlyConnector) -> str:
    try:
        return str(connector.manifest.connector_class)
    except Exception:  # a blocked wrapper cannot read its manifest
        return ""


def _search_enrichment(conn: Any) -> Any | None:
    try:
        from ella_connector_search_index import SearchIndexConnector, introspect
    except ImportError:
        return None
    if isinstance(conn, SearchIndexConnector):
        try:
            return introspect(conn)
        except ConnectorError:
            return None
    return None


def _sql_server_enrichment(conn: Any) -> Any | None:
    try:
        from ella_connector_sql_server import SqlServerConnector, introspect_schema
    except ImportError:
        return None
    if isinstance(conn, SqlServerConnector):
        try:
            return introspect_schema(conn)
        except ConnectorError:
            return None
    return None


def schema_fingerprint(obj: ObjectSchema) -> str:
    text = "|".join(sorted(f"{f.path}:{f.type}" for f in obj.fields))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def introspect_schema(
    connector: ReadOnlyConnector, scope: ScopeSpec, connector_id: str
) -> SchemaSnapshot:
    conn = unwrap(connector)
    search = _search_enrichment(conn)
    mssql = _sql_server_enrichment(conn)
    snap = SchemaSnapshot(connector_id=connector_id, source_class=source_class(connector))
    for name in scope.datasets:
        obj = ObjectSchema(name=name)
        try:
            desc = connector.describe(name)
        except WriteCapabilityDetected:
            raise
        except UnknownDataset:
            obj.visible = False
            obj.missing_reason = "not in this connector's scope, or not visible to this account"
            snap.objects.append(obj)
            snap.gaps.append(f"{name}: not visible (outside the connector scope or no permission)")
            continue
        except PermissionDenied as e:
            obj.visible = False
            obj.missing_reason = f"permission denied: {e}"
            snap.objects.append(obj)
            snap.gaps.append(f"{name}: permission denied")
            continue
        except ConnectorError as e:
            obj.visible = False
            obj.missing_reason = f"{type(e).__name__}: {e}"
            snap.objects.append(obj)
            snap.gaps.append(f"{name}: could not be described ({type(e).__name__})")
            continue
        obj.fields = [FieldSchema(path=c.name, type=c.type) for c in desc.columns]
        obj.key = desc.key if desc.key and desc.key != "_id" else None
        obj.kind = scope.kinds.get(name) or _guess_kind(name, search)
        _flag_object(obj, scope)
        if search is not None:
            _enrich_search(obj, search)
        if mssql is not None:
            _enrich_mssql(obj, mssql, snap.gaps)
        snap.objects.append(obj)
    snap.gaps.extend(g for g in (getattr(search, "gaps", None) or []) if g not in snap.gaps)
    return snap


def _guess_kind(name: str, search: Any | None) -> str:
    if search is not None:
        return "alias" if "*" in name else "index"
    return "view" if _VIEW_NAME.search(name) else "table"


def _flag_object(obj: ObjectSchema, scope: ScopeSpec) -> None:
    if obj.kind in {"view", "synonym"}:
        obj.flags.append(
            f"{obj.kind}: cost is unpredictable and the base tables are not visible; "
            "sampled lightly with a tighter limit"
        )
    wide = len(obj.fields)
    if wide > 60:
        obj.flags.append(f"wide: {wide} columns, sent to the model in batches")


def _enrich_search(obj: ObjectSchema, schema: Any) -> None:
    match = [i for i in schema.indices if i.name == obj.name or fnmatch.fnmatch(i.name, obj.name)]
    if not match:
        return
    obj.row_estimate = (
        sum(i.doc_count or 0 for i in match) if any(i.doc_count for i in match) else None
    )
    obj.row_estimate_basis = "index document counts (metadata)"
    obj.backing = sorted(i.name for i in match if i.name != obj.name)
    kinds = {i.kind for i in match}
    if "data_stream" in kinds:
        obj.kind = "data_stream"
    elif any(i.aliases for i in match) or obj.kind == "alias":
        obj.kind = "alias" if obj.name in {a for i in match for a in i.aliases} else obj.kind
    if len(match) > 1 or "*" in obj.name:
        stems = {_ROLLOVER.sub("", i.name).rstrip("-_.") for i in match}
        if len(match) > 1 and any(_ROLLOVER.search(i.name) for i in match):
            obj.flags.append(
                f"time-based rollover: {len(match)} generations behind the pattern; the mapping "
                "stores the pattern or alias, never concrete index names"
            )
        if len(stems) > 1:
            obj.flags.append(f"pattern spans {len(stems)} different index families")
    by_path = {f.path: f for f in obj.fields}
    for info in match:
        for f in info.fields:
            tgt = by_path.get(f.path)
            if tgt is None:
                continue
            tgt.nested = tgt.nested or f.nested
            if f.caps_types and len(f.caps_types) > 1:
                tgt.caps_types = sorted(set(tgt.caps_types) | set(f.caps_types))
            if f.searchable is False or f.aggregatable is False:
                note = "not searchable" if f.searchable is False else "not aggregatable"
                if note not in tgt.notes:
                    tgt.notes.append(note)
    # type conflicts across indices of one pattern
    types: dict[str, set[str]] = {}
    for info in match:
        for f in info.fields:
            types.setdefault(f.path, set()).add(f.type)
    for path, ts in types.items():
        if len(ts) > 1 and path in by_path:
            by_path[path].caps_types = sorted(set(by_path[path].caps_types) | ts)
    for f in obj.fields:
        if len(f.caps_types) > 1:
            f.notes.append(f"type conflict across indices: {', '.join(f.caps_types)}")
    n_conf = sum(1 for f in obj.fields if len(f.caps_types) > 1)
    if n_conf:
        obj.flags.append(f"{n_conf} fields have conflicting types across the pattern")
    nested = [f.path for f in obj.fields if f.nested]
    if nested:
        obj.flags.append(f"nested documents: {len(nested)} fields sit under a nested object")
        # the server's document counts include every nested document, so they overstate the rows
        obj.row_estimate = None
        obj.row_estimate_basis = ""
    dotted = [f.path for f in obj.fields if "." in f.path]
    if dotted and not nested:
        obj.flags.append(f"object fields: {len(dotted)} dotted paths")


def _enrich_mssql(obj: ObjectSchema, schema: Any, snap_gaps: list[str]) -> None:
    for t in schema.tables:
        if t.dataset != obj.name:
            continue
        obj.row_estimate = t.row_estimate
        obj.row_estimate_basis = "sys.partitions estimate (metadata)"
        obj.indexed = list(t.indexed_columns) if t.indexed_columns is not None else None
        obj.primary_key = list(t.primary_key)
        obj.foreign_keys = [fk.model_dump() for fk in t.foreign_keys]
        if t.primary_key and not obj.key:
            obj.key = t.primary_key[0]
        if t.hidden_columns:
            snap_gaps.append(
                f"{obj.name}: {len(t.hidden_columns)} columns exist but this account may not select "
                f"them, so they are not described, sampled or mapped: {', '.join(t.hidden_columns[:20])}"
            )
        nul = {c.name: c.nullable for c in t.columns}
        for f in obj.fields:
            f.nullable = nul.get(f.path)
        return
