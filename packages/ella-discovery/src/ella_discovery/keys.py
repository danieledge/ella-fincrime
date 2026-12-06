"""Key and join discovery.

Primary-key candidates come from declared keys and from uniqueness on the sample. Join
candidates start from name similarity and value sketches, and are then checked with one
bounded IN query on the parent (a correlated sample), because independent samples of two
tables rarely share keys and would show a real join as unrelated.
"""

from __future__ import annotations

import random
from typing import Any

from ella_connector_sdk import ConnectorError

from .model import JoinCandidate, KeyCandidate, ObjectProfile, ObjectSchema
from .profile import SKETCH_K, ColumnData
from .sampling import BudgetExhausted, CircuitOpen, Sampler
from .text import has_token, tokens

_IDISH = ("id", "number", "reference", "key", "code", "ref")
_GENERIC = {"id", "number", "code", "reference", "key", "no"}


def is_idish(path: str) -> bool:
    return has_token(path, _IDISH)


def key_candidates(schema: ObjectSchema, prof: ObjectProfile) -> list[KeyCandidate]:
    out: list[KeyCandidate] = []
    declared = set(schema.primary_key) | (
        {schema.key} if schema.key and schema.key != "_id" else set()
    )
    for path, c in prof.columns.items():
        if c.null_rate > 0 or c.n < 8 or c.inferred in {"empty", "json", "float", "bool"}:
            continue
        if c.uniqueness >= 0.999 and (path in declared or c.inferred != "datetime"):
            out.append(
                KeyCandidate(
                    object=schema.name,
                    field=path,
                    uniqueness=c.uniqueness,
                    declared=path in declared,
                )
            )
    out.sort(key=lambda k: (not k.declared, not is_idish(k.field), -k.uniqueness, len(k.field)))
    return out


def sketch_containment(child: list[int], parent: list[int]) -> float:
    """Share of the child's values that the parent holds, from two bottom-k sketches."""
    if not child or not parent:
        return 0.0
    a, b = set(child), set(parent)
    if len(child) < SKETCH_K and len(parent) < SKETCH_K:
        return len(a & b) / len(a)
    cut = min(max(child), max(parent))
    a2 = {h for h in a if h <= cut}
    b2 = {h for h in b if h <= cut}
    return len(a2 & b2) / len(a2) if a2 else 0.0


def key_name_score(child: str, parent: str) -> float:
    ct = {t for t in tokens(child)} - _GENERIC
    pt = {t for t in tokens(parent)} - _GENERIC
    if child == parent:
        return 1.0
    if ct and pt:
        inter = ct & pt
        if inter:
            return round(len(inter) / max(len(ct), len(pt)), 3)
        return 0.0
    # only generic tokens left on both sides (id vs id): no evidence either way
    return 0.2 if tokens(child) and tokens(parent) else 0.0


def _compatible(a: Any, b: Any) -> bool:
    ints = {"int", "numeric_string"}
    if a.inferred in ints and b.inferred in ints:
        return True
    return bool(a.inferred == b.inferred == "string")


def find_joins(
    schemas: dict[str, ObjectSchema],
    profiles: dict[str, ObjectProfile],
    data: dict[str, dict[str, ColumnData]],
    keys: dict[str, list[KeyCandidate]],
    sampler: Sampler | None,
    *,
    min_containment: float = 0.6,
    max_probes: int = 12,
    seed: int = 11,
) -> list[JoinCandidate]:
    cands: list[tuple[float, JoinCandidate]] = []
    for pname, pkeys in keys.items():
        for pk in pkeys[:2]:
            pcol = profiles[pname].columns[pk.field]
            for cname, cprof in profiles.items():
                for cpath, ccol in cprof.columns.items():
                    if cname == pname and cpath == pk.field:
                        continue
                    if ccol.inferred in {"empty", "float", "date", "datetime"} or ccol.n < 8:
                        continue
                    if not _compatible(ccol, pcol):
                        continue
                    cont = sketch_containment(ccol.sketch, pcol.sketch)
                    if cont < min_containment:
                        continue
                    name = key_name_score(cpath, pk.field)
                    card = (
                        "1:1"
                        if ccol.uniqueness >= 0.999
                        else ("n:1" if pk.uniqueness >= 0.999 else "n:m")
                    )
                    j = JoinCandidate(
                        child_object=cname, child_field=cpath, parent_object=pname,
                        parent_field=pk.field, name_score=name, containment=round(cont, 4),
                        probed=0, cardinality=card, method="sketch",
                        declared=_declared_fk(schemas.get(cname), cpath, pname, pk.field),
                    )  # fmt: skip
                    # a unique column that is its own table's key is a parent, not a child
                    if cname != pname or cpath != pk.field:
                        cands.append((cont + 0.3 * name + (0.5 if j.declared else 0), j))
    cands.sort(key=lambda t: -t[0])
    rng = random.Random(seed)  # noqa: S311 - sampling, not security
    out: list[JoinCandidate] = []
    seen: set[tuple[str, str]] = set()
    for _, j in cands:
        sig = (f"{j.child_object}.{j.child_field}", f"{j.parent_object}.{j.parent_field}")
        if sig in seen or (sig[1], sig[0]) in seen:
            continue
        seen.add(sig)
        if sampler is not None and len(out) < max_probes:
            vals = list(dict.fromkeys(data[j.child_object][j.child_field].values))
            rng.shuffle(vals)
            try:
                found, probed = sampler.probe_contained(j.parent_object, j.parent_field, vals)
                if probed:
                    j = j.model_copy(
                        update={
                            "containment": round(found / probed, 4),
                            "probed": probed,
                            "method": "bounded in-list",
                        },
                    )
            except (ConnectorError, BudgetExhausted, CircuitOpen):
                pass  # keep the sketch estimate; the method field says which one it is
        if j.containment >= min_containment:
            out.append(j)
    return out


def _declared_fk(schema: ObjectSchema | None, field: str, parent: str, pfield: str) -> bool:
    if schema is None:
        return False
    for fk in schema.foreign_keys:
        if (
            field in fk.get("columns", [])
            and fk.get("ref_table") == parent
            and pfield in fk.get("ref_columns", [])
        ):
            return True
    return False
