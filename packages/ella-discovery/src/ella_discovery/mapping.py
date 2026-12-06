"""The versioned declarative mapping: model, YAML, diff, version class and semantic model.

One YAML document per source connector. It lists, per source object, the canonical entity it
holds and each field's target, transform and review status, plus the links between objects,
the assumptions the proposal made and the open items. It carries no credentials, host names
or sampled values. The format and where it departs from docs/data-model-and-semantic-layer.md
are in docs/adr/0060.
"""

from __future__ import annotations

from typing import Any, Literal

import yaml
from ella_domain import canonical_json, sha256_hex
from ella_tools.query import Col, Dataset, Relation, SemanticModel
from pydantic import BaseModel, ConfigDict, Field

from .canonical import BY_ID, CANONICAL_VERSION, CATALOGUE, PLANNER_ENTITIES, Attr
from .model import Transform

API_VERSION = "ella/v1"
FieldStatus = Literal["accepted", "edited", "pending", "rejected"]
EFFECTIVE = ("accepted", "edited")


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FieldMap(_M):
    target: str  # attribute name inside the object's entity
    source: str
    transform: Transform = Transform()
    status: FieldStatus = "pending"
    confidence: float = 0.0
    band: str = "low"
    critical: bool = False
    pii_class: str = "unknown"
    evidence: list[str] = []
    note: str = ""
    by: str | None = None


class ObjectMap(_M):
    object: str
    entity: str
    kind: str = "table"
    key: str | None = None  # the source field holding the entity key
    time_field: str | None = None  # the source field behind the entity's main time attribute
    executable: bool = True
    flags: list[str] = []
    fields: list[FieldMap] = []

    def effective(self) -> list[FieldMap]:
        return [f for f in self.fields if f.status in EFFECTIVE]


class LinkMap(_M):
    child: str  # "transactions.account_id"
    parent: str  # "accounts.account_id"
    containment: float = 0.0
    cardinality: str = "n:1"
    status: Literal["proposed", "accepted", "rejected"] = "proposed"


class Unmapped(_M):
    object: str
    field: str
    pii_class: str = "unknown"
    reason: str = ""


class MappingDoc(_M):
    connector: str
    version: str = "0.1.0"
    canonical_model: str = CANONICAL_VERSION
    discovery_run: str = ""
    source_class: str = ""
    read_only: dict[str, Any] = Field(default_factory=dict)
    objects: list[ObjectMap] = []
    links: list[LinkMap] = []
    assumptions: list[str] = []
    open_items: list[str] = []
    unmapped: list[Unmapped] = []
    schema_fingerprint: dict[str, str] = Field(
        default_factory=dict
    )  # object -> hash of its columns
    scope: list[str] = []
    schema_types: dict[str, dict[str, str]] = Field(default_factory=dict)  # object -> {field: type}

    def object_for(self, entity: str) -> ObjectMap | None:
        return next(
            (o for o in self.objects if o.entity == entity and o.executable and o.effective()), None
        )

    def entity_objects(self) -> dict[str, ObjectMap]:
        out: dict[str, ObjectMap] = {}
        for o in self.objects:
            if o.executable and o.effective():
                out.setdefault(o.entity, o)
        return out

    @property
    def content_hash(self) -> str:
        return sha256_hex(canonical_json(self.model_dump(mode="json", exclude={"discovery_run"})))


# ---- YAML ----------------------------------------------------------------------------------
def to_yaml(doc: MappingDoc, approval: dict[str, Any] | None = None) -> str:
    body = doc.model_dump(mode="json", exclude_defaults=False)
    objects = []
    for o in body["objects"]:
        fields = []
        for f in o["fields"]:
            f = dict(f)
            tr = {k: v for k, v in f["transform"].items() if v not in (None, "", {})}
            f["transform"] = tr or {"kind": "identity"}
            fields.append(f)
        objects.append({**o, "fields": fields})
    out: dict[str, Any] = {
        "apiVersion": API_VERSION,
        "kind": "SourceMapping",
        "metadata": {
            "id": doc.connector, "version": doc.version, "canonical_model": doc.canonical_model,
            "discovery_run": doc.discovery_run, "content_hash": doc.content_hash,
        },
        "spec": {
            "source": {"connector": doc.connector, "class": doc.source_class, "read_only": doc.read_only},
            "objects": objects, "links": body["links"], "assumptions": doc.assumptions,
            "open_items": doc.open_items, "unmapped": body["unmapped"],
            "schema_fingerprint": doc.schema_fingerprint, "scope": doc.scope,
            "schema_types": doc.schema_types,
        },
    }  # fmt: skip
    if approval:
        out["approval"] = approval
    return yaml.safe_dump(out, sort_keys=False, allow_unicode=False, width=100)


def from_yaml(text: str) -> MappingDoc:
    raw = yaml.safe_load(text)
    if (
        not isinstance(raw, dict)
        or raw.get("apiVersion") != API_VERSION
        or raw.get("kind") != "SourceMapping"
    ):
        raise ValueError("not an ella/v1 SourceMapping")
    meta, spec = raw["metadata"], raw["spec"]
    return MappingDoc(
        connector=meta["id"], version=str(meta["version"]), canonical_model=meta["canonical_model"],
        discovery_run=meta.get("discovery_run", ""), source_class=spec["source"].get("class", ""),
        read_only=spec["source"].get("read_only", {}), objects=spec["objects"],
        links=spec.get("links", []), assumptions=spec.get("assumptions", []),
        open_items=spec.get("open_items", []), unmapped=spec.get("unmapped", []),
        schema_fingerprint=spec.get("schema_fingerprint", {}), scope=spec.get("scope", []),
        schema_types=spec.get("schema_types", {}),
    )  # fmt: skip


# ---- diff and version class ----------------------------------------------------------------
class Change(_M):
    kind: Literal["added", "removed", "changed"]
    where: str  # "customers.country" or "object cust_mst" or "link a -> b"
    detail: str = ""
    critical: bool = False


class MappingDiff(_M):
    changes: list[Change] = []
    change_class: Literal["initial", "major", "minor", "patch", "none"] = "none"


def _eff(doc: MappingDoc | None) -> dict[str, tuple[str, FieldMap, ObjectMap]]:
    out: dict[str, tuple[str, FieldMap, ObjectMap]] = {}
    if doc is None:
        return out
    for o in doc.objects:
        for f in o.fields:
            if f.status in EFFECTIVE:
                out[f"{o.entity}.{f.target}"] = (o.object, f, o)
    return out


def diff_mappings(prev: MappingDoc | None, new: MappingDoc) -> MappingDiff:
    a, b = _eff(prev), _eff(new)
    ch: list[Change] = []
    for k in sorted(b.keys() - a.keys()):
        ch.append(
            Change(
                kind="added",
                where=k,
                detail=f"from {b[k][0]}.{b[k][1].source}",
                critical=b[k][1].critical,
            )
        )
    for k in sorted(a.keys() - b.keys()):
        ch.append(
            Change(
                kind="removed",
                where=k,
                detail=f"was {a[k][0]}.{a[k][1].source}",
                critical=a[k][1].critical,
            )
        )
    for k in sorted(a.keys() & b.keys()):
        (oa, fa, _), (ob, fb, _) = a[k], b[k]
        bits = []
        if (oa, fa.source) != (ob, fb.source):
            bits.append(f"source {oa}.{fa.source} -> {ob}.{fb.source}")
        if fa.transform != fb.transform:
            bits.append(f"transform {fa.transform.kind} -> {fb.transform.kind}")
        if fa.pii_class != fb.pii_class:
            bits.append(f"class {fa.pii_class} -> {fb.pii_class}")
        if bits:
            ch.append(
                Change(
                    kind="changed",
                    where=k,
                    detail="; ".join(bits),
                    critical=fb.critical or fa.critical,
                )
            )
    pa = {(o.object, o.entity) for o in (prev.objects if prev else [])}
    pb = {(o.object, o.entity) for o in new.objects}
    for o, e in sorted(pb - pa):
        ch.append(Change(kind="added", where=f"object {o}", detail=f"as {e}", critical=True))
    for o, e in sorted(pa - pb):
        ch.append(Change(kind="removed", where=f"object {o}", detail=f"was {e}", critical=True))
    la = {(x.child, x.parent, x.status) for x in (prev.links if prev else [])}
    lb = {(x.child, x.parent, x.status) for x in new.links}
    for c, p, s in sorted(lb - la):
        ch.append(Change(kind="added", where=f"link {c} -> {p}", detail=s))
    for c, p, s in sorted(la - lb):
        ch.append(Change(kind="removed", where=f"link {c} -> {p}", detail=s))
    if prev is None:
        return MappingDiff(changes=ch, change_class="initial")
    if not ch:
        meta = prev.model_dump(mode="json", exclude={"discovery_run", "version"}) != new.model_dump(
            mode="json", exclude={"discovery_run", "version"}
        )
        return MappingDiff(changes=ch, change_class="patch" if meta else "none")
    cls: Literal["major", "minor"] = "major" if any(c.critical for c in ch) else "minor"
    return MappingDiff(changes=ch, change_class=cls)


def next_version(prev: str | None, change_class: str) -> str:
    if prev is None or change_class == "initial":
        return "1.0.0"
    major, minor, patch = (int(x) for x in prev.split("."))
    if change_class == "major":
        return f"{major + 1}.0.0"
    if change_class == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


# ---- semantic model for the planner --------------------------------------------------------
def attr_of(entity: str, name: str) -> Attr | None:
    return BY_ID.get(f"{entity}.{name}")


def semantic_from_mapping(doc: MappingDoc) -> SemanticModel:
    """The planner's view of the active mapping: only mapped canonical fields exist in it."""
    datasets: dict[str, Dataset] = {}
    for entity, obj in doc.entity_objects().items():
        if entity not in PLANNER_ENTITIES:
            continue
        cols: dict[str, Col] = {}
        key = None
        for f in obj.effective():
            a = attr_of(entity, f.target)
            if a is None:
                continue
            cols[a.name] = Col(a.role, a.planner_type, a.surrogate)  # type: ignore[arg-type]
            if a.key:
                key = a.name
        if key is None:
            continue
        time = next(
            (
                a.name
                for a in CATALOGUE
                if a.entity == entity and a.role == "time" and a.name in cols
            ),
            None,
        )
        datasets[entity] = Dataset(key, cols, time_field=time)
    rel_ok = {(x.child, x.parent) for x in doc.links if x.status != "rejected"}
    relations: list[Relation] = []
    for a in CATALOGUE:
        if not a.ref or a.entity not in datasets:
            continue
        pe, _, pf = a.ref.partition(".")
        if pe in datasets and a.name in datasets[a.entity].columns and pf in datasets[pe].columns:
            if (
                any(
                    x.status == "rejected" and x.child == a.id and x.parent == a.ref
                    for x in doc.links
                )
                and (a.id, a.ref) not in rel_ok
            ):
                continue
            relations.append(Relation(pe, pf, a.entity, a.name))
    return SemanticModel(datasets, relations)
