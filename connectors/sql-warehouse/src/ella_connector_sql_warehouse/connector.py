"""SQLite connector. Requests are typed specs; this module compiles them to SQL.

The compiled SQL still goes through the validator and the read-only session. The compiler
being careful is not what the read-only claim rests on.
"""

from __future__ import annotations

import re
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
    PrivilegeStatus,
    ReadOnlySqlSession,
    SearchRequest,
    UnknownDataset,
    connect_with_monitor,
    validate_select,
)
from ella_connector_sdk.sqlsession import Validator
from ella_domain import AuditSink

DEFAULT_DATASETS: dict[str, str] = {
    "customers": "customer_id",
    "accounts": "account_id",
    "transactions": "txn_id",
}
_OPS = {"eq": "=", "ne": "<>", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}
_ALIAS = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,30}$")
_MANIFEST = Path(__file__).with_name("manifest.json")


def _q(name: str) -> str:
    return f'"{name}"'


class SqlWarehouseConnector:
    def __init__(
        self,
        db_path: str | Path,
        *,
        audit: AuditSink,
        datasets: dict[str, str] | None = None,
        validator: Validator = validate_select,
        gate: PrivilegeGate | None = None,
    ) -> None:
        self._manifest = Manifest.load(_MANIFEST)
        self._datasets = dict(datasets or DEFAULT_DATASETS)
        conn, self._monitor = connect_with_monitor(
            db_path, audit=audit, connector_id=self._manifest.id, gate=gate
        )
        self._session = ReadOnlySqlSession(
            conn,
            connector_id=self._manifest.id,
            allowed_tables=frozenset(self._datasets),
            max_rows=self._manifest.limits.max_rows,
            timeout_s=self._manifest.limits.timeout_s,
            audit=audit,
            validator=validator,
        )
        self._columns = {d: self._session.table_columns(d) for d in self._datasets}

    @property
    def manifest(self) -> Manifest:
        return self._manifest

    @property
    def status(self) -> PrivilegeStatus:
        return self._monitor.status

    def recheck(self) -> PrivilegeStatus:
        return self._monitor.check()

    def _cols(self, dataset: str) -> set[str]:
        self._monitor.require_usable()
        if dataset not in self._datasets:
            raise UnknownDataset(dataset)
        return {c for c, _ in self._columns[dataset]}

    def describe(self, dataset: str) -> DatasetDescription:
        self._cols(dataset)
        return DatasetDescription(
            dataset=dataset,
            columns=[Column(name=c, type=t) for c, t in self._columns[dataset]],
            key=self._datasets[dataset],
        )

    def _where(self, dataset: str, filters: list[Filter]) -> tuple[str, list[Any]]:
        cols = self._cols(dataset)
        parts: list[str] = []
        params: list[Any] = []
        for f in filters:
            if f.field not in cols:
                raise InvalidRequest(f"unknown field {f.field!r}")
            if f.op == "in":
                if not isinstance(f.value, list):
                    raise InvalidRequest("'in' needs a list")
                if not f.value:
                    parts.append("0 = 1")
                    continue
                parts.append(f'"{f.field}" IN ({", ".join("?" for _ in f.value)})')
                params.extend(f.value)
            else:
                if isinstance(f.value, list):
                    raise InvalidRequest(f"{f.op!r} needs a scalar")
                parts.append(f'"{f.field}" {_OPS[f.op]} ?')
                params.append(f.value)
        return (" WHERE " + " AND ".join(parts)) if parts else "", params

    def _run(self, sql: str, params: list[Any], limit: int) -> ConnectorResult:
        self._monitor.require_usable()
        cols, rows, fp = self._session.query(sql, params)
        out = [dict(zip(cols, r, strict=True)) for r in rows]
        return ConnectorResult(rows=out[:limit], truncated=len(out) > limit, fingerprint=fp)

    def search(self, request: SearchRequest) -> ConnectorResult:
        cols = self._cols(request.dataset)
        fields = request.fields or [c for c, _ in self._columns[request.dataset]]
        for c in fields:
            if c not in cols:
                raise InvalidRequest(f"unknown field {c!r}")
        order = request.order_by or [self._datasets[request.dataset]]
        order_sql = []
        for o in order:
            name = o.lstrip("-")
            if name not in cols:
                raise InvalidRequest(f"unknown order field {name!r}")
            order_sql.append(f'"{name}"' + (" DESC" if o.startswith("-") else ""))
        where, params = self._where(request.dataset, request.filters)
        limit = min(request.limit, self._manifest.limits.max_rows)
        sql = (
            f'SELECT {", ".join(_q(c) for c in fields)} FROM "{request.dataset}"'  # noqa: S608
            f"{where} ORDER BY {', '.join(order_sql)} LIMIT {limit + 1}"
        )
        return self._run(sql, params, limit)

    def get(self, request: GetRequest) -> ConnectorResult:
        cols = self._cols(request.dataset)
        key = self._datasets[request.dataset]
        names = ", ".join(f'"{c}"' for c in sorted(cols))
        sql = f'SELECT {names} FROM "{request.dataset}" WHERE "{key}" = ? LIMIT 1'  # noqa: S608
        return self._run(sql, [request.key], 1)

    def aggregate(self, request: AggregateRequest) -> ConnectorResult:
        cols = self._cols(request.dataset)
        for g in request.group_by:
            if g not in cols:
                raise InvalidRequest(f"unknown group field {g!r}")
        selects = [f'"{g}"' for g in request.group_by]
        for m in request.metrics:
            if not _ALIAS.match(m.alias):
                raise InvalidRequest(f"bad alias {m.alias!r}")
            if m.field == "*":
                if m.fn != "count":
                    raise InvalidRequest("only count may use *")
                arg = "*"
            elif m.field in cols:
                arg = f'"{m.field}"'
            else:
                raise InvalidRequest(f"unknown metric field {m.field!r}")
            selects.append(f"{m.fn.upper()}({arg}) AS {m.alias}")
        where, params = self._where(request.dataset, request.filters)
        group = (
            (" GROUP BY " + ", ".join(f'"{g}"' for g in request.group_by))
            if request.group_by
            else ""
        )
        order = (
            (" ORDER BY " + ", ".join(f'"{g}"' for g in request.group_by))
            if request.group_by
            else ""
        )
        limit = min(request.limit, self._manifest.limits.max_rows)
        sql = f'SELECT {", ".join(selects)} FROM "{request.dataset}"{where}{group}{order} LIMIT {limit + 1}'  # noqa: S608
        return self._run(sql, params, limit)

    def dispose(self) -> None:
        self._session.close()
