"""Which entity does a field belong to? Groups of fields, and copies of another entity.

A search document often carries a copy of another entity: a transaction with the customer's
name and country under `cust_ref`, or as `cust_name`, `cust_country`. Read one field at a time,
`cust_ref.ctry_cd` looks just like the counterparty's country. The path prefix, the fields next
to it and what the values are contained in say what it is.

A group is a set of fields that share a path prefix (nested) or a leading name word that only
some of the columns use (flat). For each group the entities other than the object's own are
credited with evidence:

  name       the group's name says the other entity (customer, client, party, holder)
  join       values of a member are held by the other entity's key
  exclusive  a member fits an attribute of the other entity and none of the object's own
  duplicate  members repeat attributes the object already carries at its top level

A group is a copy of entity X when X has at least one of the first three and two or more of
all four are present. One piece of evidence, or a duplicate with no entity behind it, leaves
the group unclear. Members of a copy are not mapped onto the object's own entity; members of an
unclear group are mapped but always go to a person. Nothing here uses a field's confidence:
the groups are judged on what sits beside them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from .canonical import ENTITIES, ENTITY_NAME_WORDS
from .matching import MIN_CANDIDATE, Col, ObjCtx, score_pair
from .text import has_token

Verdict = Literal["own", "copy", "unclear"]
MIN_MEMBERS = 2
MAX_MEMBERS = 40
FLAT_MIN = 3  # a flat prefix needs this many columns to count as a group
FLAT_MAX_SHARE = 0.6  # a prefix on most of a table's columns is its naming style, not a group
FIT = 0.5  # a member fits an attribute when its raw score is at least this
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


@dataclass
class Group:
    prefix: str
    kind: Literal["nested", "flat"]
    members: list[str]
    verdict: Verdict = "own"
    entity: str | None = None  # the other entity, when the evidence names one
    evidence: dict[str, list[str]] = field(default_factory=dict)

    def describe(self) -> str:
        of = f"a copy of {self.entity}" if self.entity else "fields the object already has"
        return f"group {self.prefix!r} ({len(self.members)} fields) looks like {of}"


def _leaf(path: str) -> str:
    return path.replace("[]", "").rsplit(".", 1)[-1]


def find_groups(paths: list[str]) -> list[Group]:
    """Nested groups by path prefix, then flat groups by a shared leading word."""
    nested: dict[str, list[str]] = {}
    for p in paths:
        clean = p.replace("[]", "")
        if "." in clean:
            nested.setdefault(clean.rsplit(".", 1)[0], []).append(p)
    out = [
        Group(prefix, "nested", members)
        for prefix, members in nested.items()
        if MIN_MEMBERS <= len(members) <= MAX_MEMBERS
    ]
    in_nested = {m for g in out for m in g.members}
    flat: dict[str, list[str]] = {}
    loose = [p for p in paths if p not in in_nested and "." not in p]
    for p in loose:
        first = _CAMEL.sub("_", p).split("_")[0].lower()
        if len(first) >= 2 and not first.isdigit() and "_" in _CAMEL.sub("_", p):
            flat.setdefault(first, []).append(p)
    for prefix, members in flat.items():
        if FLAT_MIN <= len(members) <= MAX_MEMBERS and len(members) <= FLAT_MAX_SHARE * max(
            1, len(loose)
        ):
            out.append(Group(prefix, "flat", members))
    return out


def _leaf_col(c: Col) -> Col:
    """The column read by its own last word only, so the group's prefix cannot speak for it."""
    return Col(c.obj, _leaf(c.path), c.prof, c.data, c.pii)


def _flat_leaf(c: Col, prefix: str) -> Col:
    rest = re.sub(rf"^{re.escape(prefix)}[_\-]?", "", c.path, flags=re.I) or c.path
    return Col(c.obj, rest, c.prof, c.data, c.pii)


def _best(col: Col, entity: str, ctx: ObjCtx) -> tuple[float, str]:
    best, name = 0.0, ""
    for a in ENTITIES.get(entity, ()):
        r = score_pair(col, a, ctx).raw
        if r > best:
            best, name = r, a.id
    return best, name


def analyse(obj: ObjCtx, primary: str | None) -> list[Group]:
    """Every group of the object with its verdict. Groups judged `own` are returned too, so a
    caller can show what was looked at."""
    if primary is None or primary not in ENTITIES:
        return []
    groups = find_groups(list(obj.cols))
    plain = ObjCtx(obj.name, obj.cols, limits=obj.limits)
    others = [e for e in ENTITIES if e != primary]
    for g in groups:
        inside = set(g.members)
        outside = [c for p, c in obj.cols.items() if p not in inside]
        leafed = {
            m: (_flat_leaf(obj.cols[m], g.prefix) if g.kind == "flat" else _leaf_col(obj.cols[m]))
            for m in g.members
        }
        ev: dict[str, dict[str, list[str]]] = {e: {} for e in others}
        # the group's own name
        last = g.prefix.rsplit(".", 1)[-1]
        if has_token(last, ENTITY_NAME_WORDS.get(primary, ())):
            g.verdict, g.evidence = "own", {primary: ["name"]}
            continue
        for e in others:
            if has_token(last, ENTITY_NAME_WORDS.get(e, ())):
                ev[e].setdefault("name", []).append(f"the group is called {last}")
        # joins and exclusive fits, per member
        dup = 0
        for m in g.members:
            lc = leafed[m]
            for e in others:
                for j in obj.joins:
                    if (
                        j.child_field == m
                        and obj.entity_of(j.parent_object) == e
                        and j.parent_field == obj.key_of(j.parent_object)
                    ):
                        ev[e].setdefault("join", []).append(
                            f"{m} is held by {j.parent_object}.{j.parent_field}"
                        )
                fit_other, other_attr = _best(lc, e, plain)
                fit_own, _ = _best(lc, primary, plain)
                if fit_other >= FIT and fit_own < MIN_CANDIDATE:
                    ev[e].setdefault("exclusive", []).append(f"{m} fits {other_attr} only")
            fit_own, own_attr = _best(lc, primary, plain)
            if fit_own >= FIT:
                attr = next(a for a in ENTITIES[primary] if a.id == own_attr)
                if any(score_pair(c, attr, plain).raw >= FIT for c in outside):
                    dup += 1
        has_dup = dup >= 2
        best_e, best_n = None, 0
        tie = False
        for e in others:
            n = len([k for k in ("name", "join", "exclusive") if k in ev[e]])
            if n > best_n:
                best_e, best_n, tie = e, n, False
            elif n == best_n and n > 0:
                tie = True
        if best_e and not tie:
            points = best_n + (1 if has_dup else 0)
            g.entity = best_e
            g.evidence = {k: v[:3] for k, v in ev[best_e].items()}
            if has_dup:
                g.evidence["duplicate"] = [f"{dup} members repeat attributes of the object"]
            g.verdict = "copy" if points >= 2 else "unclear"
        elif best_e or has_dup:
            g.verdict = "unclear"
            if has_dup:
                g.evidence["duplicate"] = [f"{dup} members repeat attributes of the object"]
        else:
            g.verdict = "own"
    return groups


def scope_of(groups: list[Group]) -> dict[str, Group]:
    """Column path to the group that makes it a copy or unclear. Own groups are left out."""
    return {m: g for g in groups if g.verdict != "own" for m in g.members}
