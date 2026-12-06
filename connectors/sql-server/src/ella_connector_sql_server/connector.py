"""SQL Server connector. Requests are typed specs; this module compiles them to T-SQL.

The compiled SQL still goes through the validator and the driver gate in the session. The
compiler being careful is not what the read-only claim rests on, and neither is the
account: if the account can write, the connector starts only with an administrator's
acknowledgement and keeps showing the warning (docs/adr/0006).
"""

from __future__ import annotations

import datetime as dt
import decimal
import re
import uuid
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
    SearchRequest,
    Secret,
    UnknownDataset,
)
from ella_domain import AuditSink

from .config import SqlServerConfig
from .introspect import SchemaProfileInput, read_columns, read_schema
from .predicate import compile_where
from .privileges import inspect_privileges
from .session import DbApi, ReadOnlySqlServerSession, Validator
from .validator import validate_tsql_select

_MANIFEST = Path(__file__).with_name("manifest.json")
_OPS = {"eq": "=", "ne": "<>", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}
_ALIAS = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,30}$")


def _q(name: str) -> str:
    return "[" + name.replace("]", "]]") + "]"


def _norm(v: Any) -> Any:
    """JSON-friendly values. A decimal becomes a float when that loses nothing, and its exact
    text otherwise (a decimal(38,10) holds more digits than a float can)."""
    if isinstance(v, decimal.Decimal):
        f = float(v)
        return f if decimal.Decimal(repr(f)) == v else str(v)
    if isinstance(v, dt.datetime | dt.date | dt.time):
        return v.isoformat()
    if isinstance(v, bytes | bytearray):
        return bytes(v).hex()
    if isinstance(v, uuid.UUID):
        return str(v)
    return v


class SqlServerConnector:
    def __init__(
        self,
        cfg: SqlServerConfig,
        *,
        db: DbApi,
        audit: AuditSink,
        gate: PrivilegeGate | None = None,
        secrets: tuple[Secret, ...] = (),
        validator: Validator = validate_tsql_select,
    ) -> None:
        self._manifest = Manifest.load(_MANIFEST)
        self._cfg = cfg
        lim = self._manifest.limits
        self._max_rows = min(cfg.max_rows or lim.max_rows, lim.max_rows)
        self._session = ReadOnlySqlServerSession(
            db,
            connector_id=self._manifest.id,
            allowed_tables=cfg.allowed_tables,
            max_rows=self._max_rows,
            audit=audit,
            secrets=secrets,
            validator=validator,
        )
        self._monitor = PrivilegeMonitor(
            self._manifest.id,
            gate or PrivilegeGate(audit=audit),
            lambda: inspect_privileges(self._session, [d.qualified for d in cfg.datasets.values()]),
        )
        try:
            self._monitor.check()
            self._columns = {
                n: [
                    (c.name, c.type)
                    for c in read_columns(self._session, s.schema_name, s.table)
                    if c.selectable  # a column the account cannot select would fail every query
                ]
                for n, s in cfg.datasets.items()
            }
        except Exception:
            self._session.close()
            raise
        for n, cols in self._columns.items():
            if not cols:
                self._session.close()
                raise InvalidRequest(f"dataset {n!r} has no visible columns")

    @property
    def manifest(self) -> Manifest:
        return self._manifest

    @property
    def status(self) -> PrivilegeStatus:
        return self._monitor.status

    def recheck(self) -> PrivilegeStatus:
        return self._monitor.check()

    # ---- helpers ------------------------------------------------------------------------

    def _cols(self, dataset: str) -> set[str]:
        self._monitor.require_usable()
        if dataset not in self._cfg.datasets:
            raise UnknownDataset(dataset)
        return {c for c, _ in self._columns[dataset]}

    def _from(self, dataset: str) -> str:
        d = self._cfg.datasets[dataset]
        return f"{_q(d.schema_name)}.{_q(d.table)}"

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
                    parts.append("1 = 0")
                    continue
                if len(f.value) > 1000:
                    raise InvalidRequest("'in' list is too long")
                parts.append(f"{_q(f.field)} IN ({', '.join('?' for _ in f.value)})")
                params.extend(f.value)
            else:
                if isinstance(f.value, list):
                    raise InvalidRequest(f"{f.op!r} needs a scalar")
                parts.append(f"{_q(f.field)} {_OPS[f.op]} ?")
                params.append(f.value)
        return (" WHERE " + " AND ".join(parts)) if parts else "", params

    def _where_all(
        self, dataset: str, request: SearchRequest | AggregateRequest
    ) -> tuple[str, list[Any]]:
        """Flat filters and the predicate tree, joined with AND, as one WHERE clause."""
        where, params = self._where(dataset, request.filters)
        if request.where is None:
            return where, params
        frag, more = compile_where(request.where, dataset, self._cols, self._from)
        joined = f"{where} AND {frag}" if where else f" WHERE {frag}"
        return joined, [*params, *more]

    def _run(self, sql: str, params: list[Any], limit: int) -> ConnectorResult:
        cols, rows, fp = self._session.query(sql, params)
        out = [{c: _norm(v) for c, v in zip(cols, r, strict=True)} for r in rows]
        return ConnectorResult(rows=out[:limit], truncated=len(out) > limit, fingerprint=fp)

    # ---- verbs --------------------------------------------------------------------------

    def describe(self, dataset: str) -> DatasetDescription:
        self._cols(dataset)
        return DatasetDescription(
            dataset=dataset,
            columns=[Column(name=c, type=t) for c, t in self._columns[dataset]],
            key=self._cfg.datasets[dataset].key,
        )

    def search(self, request: SearchRequest) -> ConnectorResult:
        cols = self._cols(request.dataset)
        fields = request.fields or [c for c, _ in self._columns[request.dataset]]
        for c in fields:
            if c not in cols:
                raise InvalidRequest(f"unknown field {c!r}")
        order = request.order_by or [self._cfg.datasets[request.dataset].key]
        order_sql = []
        for o in order:
            name = o.lstrip("-")
            if name not in cols:
                raise InvalidRequest(f"unknown order field {name!r}")
            order_sql.append(_q(name) + (" DESC" if o.startswith("-") else ""))
        where, params = self._where_all(request.dataset, request)
        limit = min(request.limit, self._max_rows)
        sql = (
            f"SELECT TOP {limit + 1} {', '.join(_q(c) for c in fields)} "  # noqa: S608
            f"FROM {self._from(request.dataset)}{where} ORDER BY {', '.join(order_sql)}"
        )
        return self._run(sql, params, limit)

    def get(self, request: GetRequest) -> ConnectorResult:
        cols = self._cols(request.dataset)
        key = self._cfg.datasets[request.dataset].key
        names = ", ".join(_q(c) for c in sorted(cols))
        sql = f"SELECT TOP 1 {names} FROM {self._from(request.dataset)} WHERE {_q(key)} = ?"  # noqa: S608
        return self._run(sql, [request.key], 1)

    def aggregate(self, request: AggregateRequest) -> ConnectorResult:
        if request.order_by:
            raise InvalidRequest("this connector does not support ordering an aggregate")
        cols = self._cols(request.dataset)
        for g in request.group_by:
            if g not in cols:
                raise InvalidRequest(f"unknown group field {g!r}")
        selects = [_q(g) for g in request.group_by]
        for m in request.metrics:
            if not _ALIAS.match(m.alias):
                raise InvalidRequest(f"bad alias {m.alias!r}")
            if m.field == "*":
                if m.fn != "count":
                    raise InvalidRequest("only count may use *")
                arg = "*"
            elif m.field in cols:
                arg = _q(m.field)
                if m.fn == "avg":
                    arg = f"CAST({arg} AS float)"  # AVG on integers truncates otherwise
            else:
                raise InvalidRequest(f"unknown metric field {m.field!r}")
            selects.append(f"{m.fn.upper()}({arg}) AS {m.alias}")
        where, params = self._where_all(request.dataset, request)
        grp = ", ".join(_q(g) for g in request.group_by)
        group = f" GROUP BY {grp} ORDER BY {grp}" if grp else ""
        limit = min(request.limit, self._max_rows)
        sql = (
            f"SELECT TOP {limit + 1} {', '.join(selects)} "  # noqa: S608
            f"FROM {self._from(request.dataset)}{where}{group}"
        )
        return self._run(sql, params, limit)

    def dispose(self) -> None:
        self._session.close()

    def _schema(self) -> SchemaProfileInput:
        self._monitor.require_usable()
        return read_schema(self._session, self._cfg)


def introspect_schema(connector: SqlServerConnector) -> SchemaProfileInput:
    """Columns, types, keys, foreign keys and row estimates, for the self-discovery profiler."""
    return connector._schema()
