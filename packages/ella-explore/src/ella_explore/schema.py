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
    def __init__(self, sample_size: int = SAMPLE_VALUES) -> None:
        self._lock = threading.RLock()
        self._objs: dict[tuple[str, str], ObjectProfile] = {}
        self._n = sample_size

    def profile(
        self, source: ExploreSource, obj: str, scope: Scope, *, row_count: int | None = None
    ) -> ObjectProfile:
        key = (source.name, obj)
        with self._lock:
            hit = self._objs.get(key)
            if hit is not None:
                return hit
        cols = source.columns(obj)
        denied = {c for o, c in scope.denied if o == obj}
        visible = [(c, t) for c, t in cols if c not in denied]
        rows = source.sample(obj, [c for c, _ in visible], self._n, scope)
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

    def cls(self, source: str, obj: str, column: str) -> ColumnClass:
        """The class of a column, or the strictest class if it was never profiled."""
        p = self._objs.get((source, obj))
        if p is None:
            return STRICT_DEFAULT
        return p.classes.get(column, STRICT_DEFAULT)

    def known(self, source: str, obj: str) -> bool:
        return (source, obj) in self._objs

    def likely_joins(self, source: str, min_overlap: float = 0.5) -> list[dict[str, Any]]:
        """Pairs of identifier-like columns whose sampled values overlap. Names and ratios only."""
        with self._lock:
            cols = [
                (p.obj, c, v)
                for (s, _), p in self._objs.items()
                if s == source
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
