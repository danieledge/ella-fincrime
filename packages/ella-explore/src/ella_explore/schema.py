"""Object profiles for sources nobody modelled: what each column is, decided from a sample.

A profile is computed once per object and kept in a `SchemaCache`, so every query in an
investigation, and every subtask, masks a column the same way. The cache holds the raw sample
values of identifier-like columns for join inference. They stay in memory on the trusted side
and are never put in a result; only column names and overlap ratios are reported.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any

from .masking import SAMPLE_VALUES, ColumnClass, classify_column
from .sources import ExploreSource, Scope

STRICT_DEFAULT = ColumnClass("token", "VAL", "not profiled; treated as the strictest class")


@dataclass
class ObjectProfile:
    source: str
    obj: str
    row_count: int | None
    classes: dict[str, ColumnClass] = field(default_factory=dict)
    profiles: dict[str, dict[str, Any]] = field(default_factory=dict)
    types: dict[str, str] = field(default_factory=dict)
    sample: list[dict[str, Any]] = field(default_factory=list)  # raw, trusted side only
    values: dict[str, set[str]] = field(default_factory=dict)  # raw identifier values, same


class SchemaCache:
    """Profiles are keyed by (source, object, the columns denied to the caller on that object).

    Two callers with different restrictions never share an entry, and an entry only ever holds
    columns its callers may read: their classes, their sample values, their join values. Nothing
    is filtered on the way out, so there is no read path that could forget to filter. The cost
    is one extra profile per distinct restriction set.
    """

    def __init__(self, sample_size: int = SAMPLE_VALUES) -> None:
        self._lock = threading.RLock()
        self._objs: dict[tuple[str, str, frozenset[str]], ObjectProfile] = {}
        self._n = sample_size

    @staticmethod
    def _key(source: str, obj: str, scope: Scope) -> tuple[str, str, frozenset[str]]:
        return (source, obj, scope.denied_for(obj))

    def profile(
        self, source: ExploreSource, obj: str, scope: Scope, *, row_count: int | None = None
    ) -> ObjectProfile:
        key = self._key(source.name, obj, scope)
        with self._lock:
            hit = self._objs.get(key)
            if hit is not None:
                return hit
        denied = key[2]
        visible = [(c, t) for c, t in source.columns(obj) if c not in denied]
        rows = source.sample(obj, [c for c, _ in visible], self._n, scope)
        rows = [{k: v for k, v in r.items() if k not in denied} for r in rows]
        prof = ObjectProfile(source.name, obj, row_count, sample=rows)
        for c, t in visible:
            vals = [r.get(c) for r in rows]
            cls, p = classify_column(c, t, vals)
            prof.classes[c] = cls
            prof.profiles[c] = p
            prof.types[c] = t
            if cls.kind == "token":
                prof.values[c] = {str(v) for v in vals if v is not None}
        with self._lock:
            return self._objs.setdefault(key, prof)

    def cls(self, source: str, obj: str, column: str, scope: Scope) -> ColumnClass:
        """The class of a column for this caller, or the strictest class if it was never
        profiled for this caller's restrictions."""
        p = self._objs.get(self._key(source, obj, scope))
        if p is None:
            return STRICT_DEFAULT
        return p.classes.get(column, STRICT_DEFAULT)

    def profiled(self, source: str, obj: str, column: str, scope: Scope) -> bool:
        """True if this column has a class from a profile made under this caller's restrictions.
        `cls` answers with the strictest class otherwise, and a caller that reads that as "this is
        an identifying column" would be trusting a guess."""
        p = self._objs.get(self._key(source, obj, scope))
        return p is not None and column in p.classes

    def known(self, source: str, obj: str, scope: Scope) -> bool:
        return self._key(source, obj, scope) in self._objs

    def likely_joins(
        self, source: str, scope: Scope, min_overlap: float = 0.5
    ) -> list[dict[str, Any]]:
        """Pairs of identifier-like columns whose sampled values overlap, over the objects this
        caller can read and only from profiles made under this caller's restrictions. Names and
        ratios only."""
        with self._lock:
            cols = [
                (p.obj, c, v)
                for (s, o, d), p in self._objs.items()
                if s == source and o in scope.objects and d == scope.denied_for(o)
                for c, v in p.values.items()
                if len(v) >= 5
            ]
        out: list[dict[str, Any]] = []
        for i, (o1, c1, v1) in enumerate(cols):
            for o2, c2, v2 in cols[i + 1 :]:
                if o1 == o2 and c1 == c2:
                    continue
                inter = len(v1 & v2)
                ratio = inter / min(len(v1), len(v2))
                if inter >= 3 and ratio >= min_overlap:
                    out.append(
                        {"left": f"{o1}.{c1}", "right": f"{o2}.{c2}", "overlap": round(ratio, 2)}
                    )
        return sorted(out, key=lambda j: -float(j["overlap"]))[:20]
