"""From a run's proposals and the reviewers' decisions to a mapping document.

A proposal the reviewer has not touched stays `pending` and is not part of the usable mapping.
An accepted proposal is used as proposed. An edit changes the target (and with it the
transform); a rejection leaves the source field unmapped. Nothing here activates anything.
"""

from __future__ import annotations

from collections import Counter

from .canonical import BY_ID
from .codes import code_map_for
from .introspect import schema_fingerprint
from .mapping import FieldMap, LinkMap, MappingDoc, ObjectMap, Unmapped
from .matching import Col, ObjCtx, propose_transform
from .model import (
    ColumnProfile,
    Decision,
    FieldProposal,
    ObjectSchema,
    PiiFinding,
    RunResult,
    SamplingLimits,
    Transform,
)
from .profile import ColumnData


def band(conf: float) -> str:
    return "high" if conf >= 0.85 else ("medium" if conf >= 0.6 else "low")


def effective_target(p: FieldProposal, d: Decision | None) -> tuple[str | None, Transform, str]:
    """(target attr id or None, transform, status) after the reviewer's decision."""
    if d is None:
        return p.target, p.transform, "pending"
    if d.action == "reject":
        return None, Transform(), "rejected"
    if d.action == "accept":
        return p.target, p.transform, "accepted"
    tr = d.transform or p.transform
    return d.target, tr, "edited"


def code_counts(result: RunResult, obj: str, path: str) -> Counter[str]:
    c: Counter[str] = Counter()
    for cl in result.codes:
        if cl.object == obj and cl.field == path:
            for v in cl.values:
                c[v.value] = v.count
    return c


def derive_transform(
    result: RunResult, obj: str, path: str, attr_id: str, limits: SamplingLimits | None = None
) -> tuple[Transform, list[str]]:
    """A transform for an edited target, from the stored profile and the shown code counts."""
    attr = BY_ID[attr_id]
    prof: ColumnProfile = result.profiles[obj].columns[path]
    pii: PiiFinding = result.pii[obj][path]
    lim = limits or SamplingLimits()
    cols: dict[str, Col] = {}
    for p, cp in result.profiles[obj].columns.items():
        cols[p] = Col(
            obj, p, cp, ColumnData(counts=code_counts(result, obj, p)), result.pii[obj][p]
        )
    ctx = ObjCtx(obj, cols, limits=lim)
    flags: list[str] = []
    from .text import has_token

    if attr.type == "amount" and has_token(
        path, ("minor", "cents", "cent", "pence", "penny", "subunit")
    ):
        flags.append("minor_units")
    col = cols.get(path) or Col(obj, path, prof, ColumnData(), pii)
    tr, _, more = propose_transform(col, attr, ctx, flags)
    if attr.value_kind == "enum" and tr.kind == "identity" and col.data.counts:
        mapping, _, _ = code_map_for(attr, col.data.counts)
        if mapping:
            tr = Transform(kind="code_map", mapping=mapping)
    return tr, more


def build_doc(
    connector_id: str,
    run_id: str,
    result: RunResult,
    decisions: dict[str, Decision],
    scope: list[str],
    *,
    version: str = "0.1.0",
) -> MappingDoc:
    objects: list[ObjectMap] = []
    unmapped: list[Unmapped] = []
    by_obj: dict[tuple[str, str], list[FieldProposal]] = {}
    for p in result.proposals:
        by_obj.setdefault((p.object, p.entity or ""), []).append(p)
    for op in result.objects:
        if op.entity is None:
            continue
        fields: list[FieldMap] = []
        key = None
        time_field = None
        for p in by_obj.get((op.object, op.entity), []):
            tgt, tr, status = effective_target(p, decisions.get(p.key))
            if tgt is None:
                unmapped.append(
                    Unmapped(
                        object=op.object,
                        field=p.source_field,
                        pii_class=p.pii_class,
                        reason="rejected by a reviewer"
                        if status == "rejected"
                        else "no canonical target",
                    )
                )
                continue
            attr = BY_ID[tgt]
            if attr.entity != op.entity:
                continue
            fm = FieldMap(
                target=attr.name,
                source=p.source_field,
                transform=tr,
                status=status,  # type: ignore[arg-type]
                confidence=p.confidence,
                band=band(p.confidence),
                critical=p.critical or attr.critical,
                pii_class=p.pii_class,
                evidence=[e.text for e in p.evidence if e.polarity == "for"][:4],
                note="; ".join(p.flags[:3]),
                by=(decisions[p.key].by if p.key in decisions else None),
            )
            fields.append(fm)
            if attr.key:
                key = p.source_field
            if attr.role == "time" and (time_field is None or attr.critical):
                time_field = p.source_field
        objects.append(
            ObjectMap(
                object=op.object,
                entity=op.entity,
                kind=op.kind,
                key=key or op.key_field,
                time_field=time_field or op.time_field,
                executable=op.executable,
                flags=op.flags,
                fields=fields,
            )
        )
    links = [
        LinkMap(
            child=lk.child,
            parent=lk.parent,
            containment=lk.containment,
            cardinality=lk.cardinality,
            status=lk.status,
        )
        for lk in result.links
    ]
    snap = result.schema_snapshot
    types = {o.name: {f.path: f.type for f in o.fields} for o in snap.objects if o.visible}
    prints = {o.name: schema_fingerprint(o) for o in snap.objects if o.visible}
    priv = result.privilege
    return MappingDoc(
        connector=connector_id,
        version=version,
        discovery_run=run_id,
        source_class=snap.source_class,
        read_only={
            "verified": bool(priv.get("verified", True)),
            "write_access": bool(priv.get("write_access", False)),
            "state": priv.get("state", "ok"),
        },
        objects=objects,
        links=links,
        assumptions=result.assumptions,
        open_items=result.open_items,
        unmapped=unmapped,
        schema_fingerprint=prints,
        scope=scope,
        schema_types=types,
    )


def schema_of(result: RunResult, obj: str) -> ObjectSchema | None:
    return result.schema_snapshot.get(obj)
