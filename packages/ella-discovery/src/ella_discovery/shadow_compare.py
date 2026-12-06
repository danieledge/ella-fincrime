"""Running one request down two paths and comparing what comes back.

The request is a planned query from a real ask, already resolved to the canonical names the
connectors answer in. The reference path (the live mapping, or the oracle when nothing is live)
and the candidate mapping each run it, side by side, at the same moment, so that a source that
changes between two reads is not counted as a disagreement.

Nothing here keeps a source value. What leaves this module is counts, timings and examples whose
cells are shown as shapes ("AA{3}-9{4}") unless the field is a plain non-personal category.
"""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from ella_connector_sdk import ConnectorResult, ReadOnlyConnector
from ella_tools.query import QueryIR
from ella_tools.query.tools import build_query_tools

from .canonical import BY_ID, is_critical
from .text import mask

ROUND = 4
MAX_EXAMPLES = 3  # per compared query
MAX_ROWS_COMPARED = 1000


class CountingConnector:
    """A pass-through that counts the read verbs a path issues, and the rows they return."""

    def __init__(self, inner: ReadOnlyConnector) -> None:
        self._inner = inner
        self.queries = 0
        self.rows = 0

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def _count(self, res: ConnectorResult) -> ConnectorResult:
        self.rows += len(res.rows)
        return res

    def search(self, request: Any) -> ConnectorResult:
        self.queries += 1
        return self._count(self._inner.search(request))

    def get(self, request: Any) -> ConnectorResult:
        self.queries += 1
        return self._count(self._inner.get(request))

    def aggregate(self, request: Any) -> ConnectorResult:
        self.queries += 1
        return self._count(self._inner.aggregate(request))


@dataclass
class PathRun:
    ok: bool
    rows: list[dict[str, Any]] = field(default_factory=list)
    error: str = ""
    queries: int = 0
    source_rows: int = 0
    ms: float = 0.0


@dataclass
class Outcome:
    outcome: str  # agree | disagree | reference_error
    kind: str = ""
    examples: list[dict[str, Any]] = field(
        default_factory=list
    )  # a note on an agreement is allowed


def _error_text(e: Exception) -> str:
    return f"{type(e).__name__}: {str(e)[:160]}"


def run_path(
    build: Callable[[], tuple[ReadOnlyConnector, CountingConnector]], ir: QueryIR, tool: str
) -> PathRun:
    """One request down one path. Never raises: a refusal is a result the report counts."""
    t0 = time.perf_counter()
    counter: CountingConnector | None = None
    try:
        conn, counter = build()
        spec = next(s for s in build_query_tools(conn) if s.name == tool)
        res: ConnectorResult = getattr(conn, spec.verb)(spec.build(ir))
        return PathRun(
            True, res.rows[:MAX_ROWS_COMPARED], "", counter.queries, counter.rows,
            (time.perf_counter() - t0) * 1000,
        )  # fmt: skip
    except Exception as e:
        return PathRun(
            False, [], _error_text(e), counter.queries if counter else 0,
            counter.rows if counter else 0, (time.perf_counter() - t0) * 1000,
        )  # fmt: skip


def run_both(
    reference: Callable[[], tuple[ReadOnlyConnector, CountingConnector]],
    candidate: Callable[[], tuple[ReadOnlyConnector, CountingConnector]],
    ir: QueryIR,
    tool: str,
) -> tuple[PathRun, PathRun]:
    """Both paths at once, so neither waits for the other and both see the same source."""
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="shadow-path") as ex:
        a = ex.submit(run_path, reference, ir, tool)
        b = ex.submit(run_path, candidate, ir, tool)
        return a.result(), b.result()


# ---- normalising and comparing --------------------------------------------------------------
def _norm(v: Any) -> Any:
    if isinstance(v, bool):
        return v
    if isinstance(v, int | float):
        return round(float(v), ROUND)
    if v is None:
        return None
    return str(v)


def _key(row: dict[str, Any], names: list[str]) -> tuple[Any, ...]:
    return tuple(_norm(row.get(n)) for n in names)


def _sortable(t: tuple[Any, ...]) -> tuple[str, ...]:
    return tuple("" if x is None else str(x) for x in t)


def show(entity: str, name: str, value: Any, *, literal: bool = False) -> str:
    """A cell for an example. A shape for anything that could identify; a plain code only for a
    non-personal category field, which holds values such as a status or a country."""
    if value is None:
        return "null"
    attr = BY_ID.get(f"{entity}.{name}")
    if (
        isinstance(value, str)
        and attr is not None
        and attr.data_class == "category"
        and not is_critical(attr)
        and len(value) <= 16
    ):
        return value
    if literal and isinstance(value, int | float) and not isinstance(value, bool):
        n = _norm(value)
        return str(int(n)) if float(n).is_integer() else str(n)
    return mask(str(value))


def _cells(entity: str, row: dict[str, Any], names: list[str], literal: set[str]) -> dict[str, str]:
    return {n: show(entity, n, row.get(n), literal=n in literal) for n in names[:8]}


def compare(ir: QueryIR, label: str, ref: PathRun, cand: PathRun) -> Outcome:
    entity = ir.entity
    if not ref.ok:
        return Outcome("reference_error", "reference_error")
    if not cand.ok:
        ex = {
            "kind": "shadow_error", "label": label, "entity": entity, "reference": None,
            "shadow": None, "note": cand.error,
        }  # fmt: skip
        return Outcome("disagree", "shadow_error", [ex])

    group = [g.replace("@", "_") for g in ir.group_by]
    metrics = [a.alias for a in ir.aggregates]
    # Counts are not personal data; other numbers are shown as shapes.
    literal = {a.alias for a in ir.aggregates if a.fn == "count"}
    skipped: list[str] = []
    if ir.is_aggregate:
        names = [*group, *metrics]
    elif ir.fields:
        names = list(ir.fields)
    else:
        # A full-row read: compare what both paths carry. An attribute the reviewed mapping left
        # out is a coverage gap the coverage report already shows, not a wrong answer.
        every = list(ref.rows[0].keys()) if ref.rows else []
        names = [n for n in every if not cand.rows or n in cand.rows[0]]
        skipped = [n for n in every if n not in names]
    missing = [n for n in names if cand.rows and n not in cand.rows[0]]
    if missing:
        ex = {
            "kind": "missing_fields", "label": label, "entity": entity, "reference": None,
            "shadow": None, "note": "the mapping returns no value for " + ", ".join(missing[:6]),
        }  # fmt: skip
        return Outcome("disagree", "missing_fields", [ex])

    if ir.is_aggregate:
        return _compare_groups(ir, label, ref, cand, group, metrics, literal)
    out = _compare_rows(ir, label, ref, cand, names, literal)
    if skipped and out.outcome == "agree":
        out.examples.append(
            {
                "kind": "fields_not_mapped", "label": label, "entity": entity, "reference": None,
                "shadow": None, "note": ", ".join(skipped[:12]),
            }
        )  # fmt: skip
    return out


def _compare_groups(
    ir: QueryIR, label: str, ref: PathRun, cand: PathRun, group: list[str], metrics: list[str],
    literal: set[str],
) -> Outcome:  # fmt: skip
    entity = ir.entity
    a = {_key(r, group): r for r in ref.rows}
    b = {_key(r, group): r for r in cand.rows}
    examples: list[dict[str, Any]] = []
    kinds: Counter[str] = Counter()
    names = [*group, *metrics]
    for k in sorted(a.keys() | b.keys(), key=_sortable):
        ra, rb = a.get(k), b.get(k)
        if ra is None or rb is None:
            kinds["row_count"] += 1
            side = "shadow_only" if ra is None else "reference_only"
            if len(examples) < MAX_EXAMPLES:
                examples.append(
                    {
                        "kind": side, "label": label, "entity": entity,
                        "reference": _cells(entity, ra, names, literal) if ra else None,
                        "shadow": _cells(entity, rb, names, literal) if rb else None,
                        "note": "a group present on one path only",
                    }
                )  # fmt: skip
            continue
        if _key(ra, metrics) != _key(rb, metrics):
            kinds["values"] += 1
            if len(examples) < MAX_EXAMPLES:
                examples.append(
                    {
                        "kind": "value_differs", "label": label, "entity": entity,
                        "reference": _cells(entity, ra, names, literal),
                        "shadow": _cells(entity, rb, names, literal),
                        "note": _ratio_note(ra, rb, metrics),
                    }
                )  # fmt: skip
    if not kinds:
        return Outcome("agree")
    return Outcome("disagree", "row_count" if "row_count" in kinds else "values", examples)


def _ratio_note(ra: dict[str, Any], rb: dict[str, Any], metrics: list[str]) -> str:
    parts = []
    for m in metrics:
        x, y = ra.get(m), rb.get(m)
        if (
            isinstance(x, int | float)
            and isinstance(y, int | float)
            and x
            and round(float(x), ROUND) != round(float(y), ROUND)
        ):
            parts.append(f"{m}: shadow is {float(y) / float(x):.3g} times the reference")
    return "; ".join(parts) or "values differ"


def _compare_rows(
    ir: QueryIR, label: str, ref: PathRun, cand: PathRun, names: list[str], literal: set[str]
) -> Outcome:  # fmt: skip
    entity = ir.entity
    ca = Counter(_key(r, names) for r in ref.rows)
    cb = Counter(_key(r, names) for r in cand.rows)
    only_ref, only_cand = ca - cb, cb - ca
    if not only_ref and not only_cand:
        return Outcome("agree")
    by_key_ref: dict[tuple[Any, ...], dict[str, Any]] = {_key(r, names): r for r in ref.rows}
    by_key_cand: dict[tuple[Any, ...], dict[str, Any]] = {_key(r, names): r for r in cand.rows}
    examples: list[dict[str, Any]] = []
    for k in sorted(only_ref, key=_sortable)[:MAX_EXAMPLES]:
        examples.append(
            {
                "kind": "reference_only", "label": label, "entity": entity,
                "reference": _cells(entity, by_key_ref[k], names, literal), "shadow": None,
                "note": "a row the reference returns and the mapping does not",
            }
        )  # fmt: skip
    for k in sorted(only_cand, key=_sortable)[: max(0, MAX_EXAMPLES - len(examples))]:
        examples.append(
            {
                "kind": "shadow_only", "label": label, "entity": entity, "reference": None,
                "shadow": _cells(entity, by_key_cand[k], names, literal),
                "note": "a row the mapping returns and the reference does not",
            }
        )  # fmt: skip
    kind = "row_count" if len(ref.rows) != len(cand.rows) else "values"
    if kind == "values" and not ir.order_by and len(ref.rows) >= ir.limit:
        kind = "unordered_limit"  # the cut at the limit may differ by tie-break alone
    return Outcome("disagree", kind, examples)
