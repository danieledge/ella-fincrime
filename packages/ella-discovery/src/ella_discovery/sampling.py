"""Bounded sampling through the connector's read verbs.

Never a full scan: every call is a `search` with a row limit, a sort on a time field so the
newest rows come first, and a budget (queries, rows, seconds) that the run cannot exceed. The
connector's own validators, read-only session and timeouts apply to every call. Each call is
written to the run's query log, which is also what the audit trail records (no values).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from ella_connector_sdk import ConnectorError, Filter, ReadOnlyConnector, SearchRequest

from .model import ObjectSchema, QueryLogEntry, SamplingLimits

Row = dict[str, Any]


class BudgetExhausted(Exception):
    """A limit of the run was reached. What was read so far is kept."""


class CircuitOpen(Exception):
    """Three source calls in a row failed. The run stops touching the source."""


def flatten(doc: dict[str, Any], prefix: str = "") -> Row:
    """Nested document to dotted paths. A list of objects becomes `path[].leaf` holding a list."""
    out: Row = {}
    for k, v in doc.items():
        path = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(flatten(v, path + "."))
        elif isinstance(v, list):
            if any(isinstance(x, dict) for x in v):
                for x in v:
                    if isinstance(x, dict):
                        for p, val in flatten(x, f"{path}[].").items():
                            out.setdefault(p, []).extend(val if isinstance(val, list) else [val])
            else:
                out[path + "[]"] = list(v)
        else:
            out[path] = v
    return out


class _Spent:
    """What a run has used so far. One of these is shared by every sampler of the run, so a
    second view of the source (the mapped one used for validation) draws on the same budget and
    waits out the same throttle instead of starting its own."""

    def __init__(self, t0: float) -> None:
        self.t0 = t0
        self.queries = 0
        self.rows = 0
        self.failures = 0
        self.log: list[QueryLogEntry] = []


class Sampler:
    def __init__(
        self,
        connector: ReadOnlyConnector,
        limits: SamplingLimits,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        on_query: Callable[[QueryLogEntry], None] | None = None,
        spent: _Spent | None = None,
    ) -> None:
        self._c = connector
        self.limits = limits
        self._clock = clock
        self._sleep = sleep
        self._on_query = on_query
        self._spent = spent or _Spent(clock())

    def over(self, connector: ReadOnlyConnector, limits: SamplingLimits | None = None) -> Sampler:
        """A sampler for another connector (the mapped view of this source) on the same budget."""
        return Sampler(
            connector, limits or self.limits, clock=self._clock, sleep=self._sleep,
            on_query=self._on_query, spent=self._spent,
        )  # fmt: skip

    @property
    def queries(self) -> int:
        return self._spent.queries

    @queries.setter
    def queries(self, v: int) -> None:
        self._spent.queries = v

    @property
    def rows(self) -> int:
        return self._spent.rows

    @rows.setter
    def rows(self, v: int) -> None:
        self._spent.rows = v

    @property
    def log(self) -> list[QueryLogEntry]:
        return self._spent.log

    @property
    def _failures(self) -> int:
        return self._spent.failures

    @_failures.setter
    def _failures(self, v: int) -> None:
        self._spent.failures = v

    @property
    def _t0(self) -> float:
        return self._spent.t0

    @property
    def elapsed(self) -> float:
        return self._clock() - self._t0

    def _check(self) -> None:
        if self.queries >= self.limits.max_queries:
            raise BudgetExhausted("query budget used")
        if self.rows >= self.limits.max_rows_total:
            raise BudgetExhausted("row budget used")
        if self.elapsed > self.limits.timeout_s:
            raise BudgetExhausted("run time budget used")
        if self._failures >= 3:
            raise CircuitOpen("three source calls failed in a row")

    def search(self, stage: str, req: SearchRequest, detail: str) -> tuple[list[Row], bool]:
        """One bounded read. Returns (rows, truncated). Raises on budget, circuit or source error."""
        self._check()
        if self.queries and self.limits.throttle_s:
            self._sleep(self.limits.throttle_s)
        started = self._clock()
        err = ""
        rows: list[Row] = []
        truncated = False
        fp = ""
        try:
            res = self._c.search(req)
            rows, truncated, fp = res.rows, res.truncated, res.fingerprint
            self._failures = 0
        except ConnectorError as e:
            err = type(e).__name__
            self._failures += 1
            raise
        finally:
            self.queries += 1
            self.rows += len(rows)
            entry = QueryLogEntry(
                n=self.queries, stage=stage, verb="search", dataset=req.dataset, detail=detail,
                duration_ms=int((self._clock() - started) * 1000), rows=len(rows),
                truncated=truncated, fingerprint=fp, error=err,
            )  # fmt: skip
            self.log.append(entry)
            if self._on_query:
                self._on_query(entry)
        return rows, truncated

    def count(self, stage: str, dataset: str) -> int | None:
        """Row count by the aggregate verb, for sources that give no metadata estimate."""
        from ella_connector_sdk import AggregateRequest, Metric

        self._check()
        started = self._clock()
        err = ""
        n: int | None = None
        try:
            res = self._c.aggregate(
                AggregateRequest(dataset=dataset, metrics=[Metric(fn="count", alias="n")], limit=1)
            )
            if res.rows:
                n = int(res.rows[0]["n"])
            self._failures = 0
        except ConnectorError as e:
            err = type(e).__name__
            self._failures += 1
        finally:
            self.queries += 1
            entry = QueryLogEntry(
                n=self.queries, stage=stage, verb="aggregate", dataset=dataset, detail="count",
                duration_ms=int((self._clock() - started) * 1000), rows=0, error=err,
            )  # fmt: skip
            self.log.append(entry)
            if self._on_query:
                self._on_query(entry)
        return n

    # ---- per object ----------------------------------------------------------------------

    def sample_object(
        self, obj: ObjectSchema, time_field: str | None, key_field: str | None
    ) -> tuple[list[Row], list[dict[str, Any]]]:
        """Newest rows first, then the oldest by key. Returns (rows, strata description)."""
        per = max(10, -(-self.limits.rows_per_object // max(1, self.limits.strata)))
        names = {f.path for f in obj.fields}
        strata: list[dict[str, Any]] = []
        rows: list[Row] = []
        plans: list[tuple[str, list[str]]] = []
        guarded = (
            time_field is not None
            and obj.indexed is not None
            and time_field not in obj.indexed
            and (obj.row_estimate or 0) >= self.limits.scan_guard_rows
        )
        if guarded and key_field and key_field in names:
            plans.append(
                (
                    f"recent by key ({time_field} has no index on a table of about "
                    f"{obj.row_estimate:,} rows; ordering by it would read the whole table)",
                    [f"-{key_field}"],
                )
            )
        elif time_field and time_field in names:
            plans.append(("recent by " + time_field, [f"-{time_field}"]))
        elif key_field and key_field in names:
            plans.append(("recent by key (no time field found)", [f"-{key_field}"]))
        else:
            plans.append(("source default order", []))
        if self.limits.strata >= 2 and key_field and key_field in names:
            plans.append(("oldest by key " + key_field, [key_field]))
        for label, order in plans:
            try:
                got, trunc = self.search(
                    "sample",
                    SearchRequest(dataset=obj.name, order_by=order, limit=per),
                    f"{label}, limit {per}",
                )
            except BudgetExhausted:
                strata.append({"slice": label, "rows": 0, "note": "budget"})
                break
            except ConnectorError as e:
                strata.append({"slice": label, "rows": 0, "note": type(e).__name__})
                continue
            strata.append({"slice": label, "rows": len(got), "truncated": trunc})
            rows.extend(got)
        return _dedupe(rows, key_field), strata

    def probe_contained(self, dataset: str, field: str, values: list[Any]) -> tuple[int, int]:
        """How many of `values` exist in dataset.field: one bounded IN query on the parent.

        This is the correlated sample: the child's values are looked up in the parent, not
        compared with an independent parent sample, which would look unrelated.
        """
        vals = list(dict.fromkeys(values))[: self.limits.key_probe_values]
        if not vals:
            return 0, 0
        got, _ = self.search(
            "keys",
            SearchRequest(
                dataset=dataset,
                fields=[field],
                filters=[Filter(field=field, op="in", value=vals)],
                limit=len(vals) + 1,
            ),
            f"in-list probe of {len(vals)} values on {field}",
        )
        found = {r.get(field) for r in got}
        return sum(1 for v in vals if v in found), len(vals)


def _dedupe(rows: list[Row], key: str | None) -> list[Row]:
    if not key:
        return rows
    seen: set[Any] = set()
    out: list[Row] = []
    for r in rows:
        k = r.get(key)
        if k is not None and k in seen:
            continue
        seen.add(k)
        out.append(r)
    return out
