"""Entity-type inference for each object, and the assignment of its columns to attributes.

Stage 1 is deterministic: an object is scored against every canonical entity by how well its
columns fit that entity's attributes, with a bonus when the object's own name says what it is.
The model may add a second opinion (`llm.py`); a disagreement is shown, never resolved
silently.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .canonical import ENTITIES, ENTITY_LABELS, ENTITY_NAME_WORDS, Attr
from .matching import MIN_CANDIDATE, Col, ObjCtx, Scored, score_pair
from .model import EntityScore, ObjectEntity
from .scope import Group
from .text import has_token

NAME_BONUS = 0.18
MIN_ENTITY = 0.32
COMPETES = 0.5  # a second field this close to an attribute is a rival for it
COMPETES_KEY = MIN_CANDIDATE  # for a key chosen on uniqueness alone, any candidate is
ALIAS_MATCH = 0.99  # share of sampled values two columns must repeat to count as one field


def entity_scores(obj: ObjCtx) -> list[EntityScore]:
    out: list[EntityScore] = []
    # no join information yet: parents are not known until entities are
    plain = ObjCtx(
        name=obj.name, cols=obj.cols, declared_key=obj.declared_key, key_fields=obj.key_fields,
        joins=[], limits=obj.limits,
    )  # fmt: skip
    cache: dict[tuple[str, str], Scored] = {}
    for entity, attrs in ENTITIES.items():
        total = weight = 0.0
        ev: list[str] = []
        strong = 0
        for a in attrs:
            best = 0.0
            best_col = ""
            for c in obj.cols.values():
                k = (c.path, a.id)
                if k not in cache:
                    cache[k] = score_pair(c, a, plain)
                if cache[k].raw > best:
                    best, best_col = cache[k].raw, c.path
            w = 2.0 if a.critical else 1.0
            total += w * best
            weight += w
            if best >= 0.6:
                strong += 1
                ev.append(f"{best_col} fits {a.name} ({best:.2f})")
        score = total / weight if weight else 0.0
        if has_token(obj.name, ENTITY_NAME_WORDS[entity]):
            score = min(1.0, score + NAME_BONUS)
            ev.append(f"object name suggests {ENTITY_LABELS[entity]}")
        ev.append(f"{strong} of {len(attrs)} attributes fit strongly")
        out.append(EntityScore(entity=entity, score=round(score, 4), evidence=ev[:8]))
    out.sort(key=lambda s: -s.score)
    return out


def infer_entity(obj: ObjCtx, row_estimate: int | None = None) -> ObjectEntity:
    scores = entity_scores(obj)
    top, second = scores[0], scores[1]
    gap = top.score - second.score
    conf = min(0.99, top.score * (0.6 + 0.4 * min(1.0, gap / 0.2)))
    entity: str | None = top.entity
    needs = False
    if top.score < MIN_ENTITY:
        entity, needs = None, True
        if len(obj.cols) <= 4 and (row_estimate is None or row_estimate <= 500):
            conf = 0.5  # small, unmatched: most likely reference data
    elif conf < 0.55 or gap < 0.06:
        needs = True
    return ObjectEntity(
        object=obj.name,
        entity=entity,
        confidence=round(conf, 4),
        scores=scores[:4],
        needs_you=needs,
    )


def embedded_entities(obj: ObjCtx, primary: str | None, asg: list[Assignment]) -> list[str]:
    """Entities whose attributes sit in this object beside the primary one (a denormalised
    table). Only columns the primary entity did not claim count, and at least three attributes
    of the other entity must each find a strongly fitting column among them."""
    if primary is None:
        return []
    free = [a.col for a in asg if a.chosen is None]
    plain = ObjCtx(obj.name, obj.cols, limits=obj.limits)
    out: list[str] = []
    for ent in ("customers", "accounts", "transactions"):
        if ent == primary:
            continue
        hits = sum(
            1
            for a in ENTITIES[ent]
            if not a.key and max((score_pair(c, a, plain).raw for c in free), default=0.0) >= 0.6
        )
        if hits >= 3:
            out.append(ent)
    return out


@dataclass
class Assignment:
    col: Col
    ranked: list[Scored]
    chosen: Scored | None
    margin: float = 0.0
    contested: str = ""  # path of the competing column, when two columns want one attribute
    flags: list[str] = field(default_factory=list)


def _weak_key(s: Scored) -> bool:
    """A key picked because it is unique, not because its name says so."""
    return s.attr.key and s.parts.get("name", 0.0) < 0.5


def is_alias(a: Col, b: Col) -> bool:
    """Two columns holding the same values row for row: a duplicate of one field, not two."""
    va, vb = a.data.values, b.data.values
    if len(va) < 8 or len(va) != len(vb):
        return False
    return bool(sum(x == y for x, y in zip(va, vb, strict=True)) / len(va) >= ALIAS_MATCH)


def assign_columns(
    obj: ObjCtx, entity: str | None, scopes: dict[str, Group] | None = None, *,
    only: set[str] | None = None,
) -> list[Assignment]:  # fmt: skip
    """Greedy one-to-one assignment, best scores first. Everything else stays unmapped.

    `scopes` maps a column to the group that makes it a copy of another entity or unclear (see
    scope.py). A copy is not a candidate for this entity at all. `only` limits the columns that
    may be assigned, for the pass that reads a copy as its own entity.

    A second column that fits the same attribute about as well is a rival, and both are flagged
    unless they hold the same values row for row, which makes one an alias of the other."""
    scopes = scopes or {}
    attrs: tuple[Attr, ...] = ENTITIES.get(entity or "", ())
    ranked: dict[str, list[Scored]] = {}
    pairs: list[tuple[float, str, Scored]] = []
    for c in obj.cols.values():
        rs = sorted((score_pair(c, a, obj) for a in attrs), key=lambda s: -s.raw)
        ranked[c.path] = rs
        g = scopes.get(c.path)
        if (g is not None and g.verdict == "copy") or (only is not None and c.path not in only):
            continue
        pairs.extend((s.raw, c.path, s) for s in rs if s.raw >= MIN_CANDIDATE)
    pairs.sort(key=lambda t: -t[0])
    taken_cols: dict[str, Scored] = {}
    taken_attrs: dict[str, str] = {}
    for _raw, path, s in pairs:
        if path in taken_cols or s.attr.id in taken_attrs:
            continue
        taken_cols[path] = s
        taken_attrs[s.attr.id] = path
    out: list[Assignment] = []
    rivals: dict[str, str] = {}  # column -> a rival that also fits what it was given
    for path, held in taken_cols.items():
        for other_path in obj.cols:
            if (
                other_path == path
                or other_path in taken_cols
                or (only is not None and other_path not in only)
            ):
                continue
            og = scopes.get(other_path)
            if og is not None and og.verdict == "copy":
                continue
            rival = next((s for s in ranked[other_path] if s.attr.id == held.attr.id), None)
            if (
                rival
                and rival.raw >= (COMPETES_KEY if _weak_key(held) else COMPETES)
                and not is_alias(obj.cols[path], obj.cols[other_path])
            ):
                rivals.setdefault(path, other_path)
    for path, col in obj.cols.items():
        rs = ranked[path]
        chosen = taken_cols.get(path)
        margin = 0.0
        contested = ""
        flags: list[str] = []
        g = scopes.get(path)
        if g is not None and g.verdict == "copy":
            flags.append(f"copy of {g.entity}: {g.describe()}")
        elif g is not None:
            flags.append(f"scope unclear: {g.describe()}")
        if chosen is not None:
            others = [s for s in rs if s.attr.id != chosen.attr.id]
            margin = chosen.raw - (others[0].raw if others else 0.0)
            for other_path in obj.cols:
                if other_path == path or other_path in taken_cols:
                    continue
                rival = next((s for s in ranked[other_path] if s.attr.id == chosen.attr.id), None)
                if rival and rival.raw >= chosen.raw - 0.12 and rival.raw >= MIN_CANDIDATE:
                    contested = other_path
                    flags.append(f"{other_path} fits {chosen.attr.name} almost as well")
                    break
            if path in rivals and not contested:
                contested = rivals[path]
                flags.append(
                    f"competes with {contested}: both fit {chosen.attr.name}, only one can be it"
                )
        else:
            if rs and rs[0].raw >= MIN_CANDIDATE and not (g is not None and g.verdict == "copy"):
                holder = taken_attrs.get(rs[0].attr.id)
                flags.append(f"best fit {rs[0].attr.name} went to {holder}")
        out.append(Assignment(col, rs, chosen, round(margin, 4), contested, flags))
    return out
