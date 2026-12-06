"""File-drop connector: CSV and JSON files in one directory, read-only.

Files are only ever opened for reading. A dataset name maps to a file name through
configuration, and the resolved path must stay inside the drop directory.
"""

from __future__ import annotations

import csv
import io
import json
import operator
from pathlib import Path
from typing import Any

from ella_connector_sdk import (
    AggregateRequest,
    Column,
    ConnectorResult,
    DatasetDescription,
    Filter,
    GetRequest,
    InvalidRequest,
    Manifest,
    PrivilegeGate,
    PrivilegeMonitor,
    PrivilegeStatus,
    ReadOnlyViolation,
    SearchRequest,
    UnknownDataset,
    refuse_where,
)
from ella_domain import AuditSink, sha256_hex

# dataset -> (file name, key column)
DEFAULT_DATASETS: dict[str, tuple[str, str]] = {
    "alerts": ("tm_alerts.json", "alert_id"),
    "watchlist": ("watchlist.csv", "id"),
}
_MANIFEST = Path(__file__).with_name("manifest.json")


_OPS = {
    "eq": operator.eq,
    "ne": operator.ne,
    "gt": operator.gt,
    "gte": operator.ge,
    "lt": operator.lt,
    "lte": operator.le,
}


def _matches(row: dict[str, Any], f: Filter) -> bool:
    if f.field not in row:
        raise InvalidRequest(f"unknown field {f.field!r}")
    v = row[f.field]
    try:
        if f.op == "in":
            return isinstance(f.value, list) and v in f.value
        if isinstance(f.value, list):
            raise InvalidRequest(f"{f.op!r} needs a scalar")
        return bool(_OPS[f.op](v, f.value))
    except TypeError as e:
        raise InvalidRequest(f"cannot compare field {f.field!r} with that value") from e


class FileDropConnector:
    def __init__(
        self,
        root: str | Path,
        *,
        audit: AuditSink,
        datasets: dict[str, tuple[str, str]] | None = None,
        gate: PrivilegeGate | None = None,
    ) -> None:
        self._manifest = Manifest.load(_MANIFEST)
        self._root = Path(root).resolve()
        self._datasets = dict(datasets or DEFAULT_DATASETS)
        self._audit = audit
        self._monitor = PrivilegeMonitor(
            self._manifest.id, gate or PrivilegeGate(audit=audit), self._writable
        )
        self._monitor.check()

    def _writable(self) -> list[str]:
        """Files the connector reads that the process could also write. Looks at mode bits only."""
        out = []
        for _, (name, _) in sorted(self._datasets.items()):
            path = self._root / name
            if path.is_file() and path.stat().st_mode & 0o222:
                out.append(f"write permission bits set on {name}")
        return out

    @property
    def status(self) -> PrivilegeStatus:
        return self._monitor.status

    def recheck(self) -> PrivilegeStatus:
        return self._monitor.check()

    @property
    def manifest(self) -> Manifest:
        return self._manifest

    def _load(self, dataset: str) -> list[dict[str, Any]]:
        self._monitor.require_usable()
        if dataset not in self._datasets:
            raise UnknownDataset(dataset)
        name, _ = self._datasets[dataset]
        path = (self._root / name).resolve()
        if not path.is_relative_to(self._root):
            self._audit.record(
                "file.denied",
                {
                    "connector": self._manifest.id,
                    "dataset": dataset,
                    "reason": "outside drop directory",
                },
            )
            raise ReadOnlyViolation("path escapes the drop directory")
        with path.open("rb") as fh:
            raw = fh.read(self._manifest.limits.max_bytes + 1)
        if len(raw) > self._manifest.limits.max_bytes:
            raise InvalidRequest("file exceeds the size limit")
        text = raw.decode("utf-8")
        if path.suffix == ".json":
            data = json.loads(text)
            rows = data["records"] if isinstance(data, dict) else data
        elif path.suffix == ".csv":
            rows = list(csv.DictReader(io.StringIO(text)))
        else:
            raise InvalidRequest(f"unsupported file type {path.suffix!r}")
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise InvalidRequest("file does not hold a list of records")
        return rows

    def describe(self, dataset: str) -> DatasetDescription:
        rows = self._load(dataset)
        first = rows[0] if rows else {}
        return DatasetDescription(
            dataset=dataset,
            columns=[Column(name=k, type=type(v).__name__) for k, v in first.items()],
            key=self._datasets[dataset][1],
        )

    def search(self, request: SearchRequest) -> ConnectorResult:
        refuse_where(request)
        rows = self._load(request.dataset)
        key = self._datasets[request.dataset][1]
        rows = [r for r in rows if all(_matches(r, f) for f in request.filters)]
        for o in reversed(request.order_by or [key]):
            name = o.lstrip("-")
            if rows and name not in rows[0]:
                raise InvalidRequest(f"unknown order field {name!r}")
            rows.sort(key=lambda r, n=name: r[n], reverse=o.startswith("-"))  # type: ignore[misc]
        limit = min(request.limit, self._manifest.limits.max_rows)
        if request.fields:
            rows = [{k: r[k] for k in request.fields} for r in rows]
        return ConnectorResult(
            rows=rows[:limit], truncated=len(rows) > limit, fingerprint=self._fp("search", request)
        )

    def get(self, request: GetRequest) -> ConnectorResult:
        key = self._datasets[request.dataset][1] if request.dataset in self._datasets else ""
        rows = [r for r in self._load(request.dataset) if r.get(key) == request.key]
        return ConnectorResult(rows=rows[:1], fingerprint=self._fp("get", request))

    def aggregate(self, request: AggregateRequest) -> ConnectorResult:
        refuse_where(request)
        rows = [
            r for r in self._load(request.dataset) if all(_matches(r, f) for f in request.filters)
        ]
        groups: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
        for r in rows:
            for g in request.group_by:
                if g not in r:
                    raise InvalidRequest(f"unknown group field {g!r}")
            groups.setdefault(tuple(r[g] for g in request.group_by), []).append(r)
        out: list[dict[str, Any]] = []
        for gkey in sorted(groups, key=lambda t: tuple(str(x) for x in t)):
            rec: dict[str, Any] = dict(zip(request.group_by, gkey, strict=True))
            for m in request.metrics:
                vals: list[Any] = (
                    [r[m.field] for r in groups[gkey]] if m.field != "*" else list(groups[gkey])
                )
                if m.fn == "count":
                    rec[m.alias] = len(vals)
                elif m.fn == "sum":
                    rec[m.alias] = sum(vals)
                elif m.fn == "avg":
                    rec[m.alias] = sum(vals) / len(vals)
                elif m.fn == "min":
                    rec[m.alias] = min(vals)
                else:
                    rec[m.alias] = max(vals)
            out.append(rec)
        limit = min(request.limit, self._manifest.limits.max_rows)
        return ConnectorResult(
            rows=out[:limit], truncated=len(out) > limit, fingerprint=self._fp("aggregate", request)
        )

    def _fp(self, verb: str, request: Any) -> str:
        return sha256_hex(verb + request.model_dump_json())[:16]

    def dispose(self) -> None:
        return None
