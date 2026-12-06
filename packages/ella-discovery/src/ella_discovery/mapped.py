"""A connector that answers in canonical terms over a source that does not use them.

`MappedConnector` wraps a read-only connector and an approved mapping. A canonical request
(dataset `transactions`, field `amount`) is translated to the source's own object and field
names, values in a filter are converted to the source's representation, and the rows that come
back are converted to the canonical ones. It issues only the four read verbs of the wrapped
connector, so every statement still goes through that connector's validator, session and
privilege gate. It is the only thing the planner and the tools see once a mapping is active.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from ella_connector_sdk import (
    AggregateRequest,
    And,
    Between,
    Cmp,
    Column,
    ConnectorResult,
    DatasetDescription,
    Filter,
    GetRequest,
    InList,
    InvalidRequest,
    Metric,
    Not,
    Or,
    Predicate,
    PrivilegeStatus,
    ReadOnlyConnector,
    Related,
    SearchRequest,
    UnknownDataset,
)

from .canonical import CURRENCY_EXPONENT, currency_exponent
from .mapping import MappingDoc
from .model import Transform
from .sampling import flatten

Scalar = str | int | float
_END = "23:59:59.999999"


@dataclass(frozen=True)
class _F:
    canonical: str
    source: str
    tr: Transform
    ptype: str


@dataclass(frozen=True)
class _DS:
    canonical: str
    source: str
    fields: dict[str, _F]
    key: str


def _num(x: float) -> int | float:
    return int(x) if float(x).is_integer() else x


class MappedConnector:
    def __init__(self, inner: ReadOnlyConnector, doc: MappingDoc) -> None:
        from .mapping import attr_of

        self._inner = inner
        self.doc = doc
        self._ds: dict[str, _DS] = {}
        for entity, obj in doc.entity_objects().items():
            fields: dict[str, _F] = {}
            key = ""
            for f in obj.effective():
                a = attr_of(entity, f.target)
                if a is None:
                    continue
                fields[a.name] = _F(a.name, f.source, f.transform, a.planner_type)
                if a.key:
                    key = a.name
            if key:
                self._ds[entity] = _DS(entity, obj.object, fields, key)

    # ---- lifecycle: delegated ---------------------------------------------------------------
    @property
    def manifest(self) -> Any:
        return self._inner.manifest

    @property
    def status(self) -> PrivilegeStatus:
        st: PrivilegeStatus = self._inner.status
        return st

    def recheck(self) -> PrivilegeStatus:
        st: PrivilegeStatus = self._inner.recheck()
        return st

    def dispose(self) -> None:
        self._inner.dispose()

    @property
    def datasets(self) -> list[str]:
        return sorted(self._ds)

    # ---- helpers ----------------------------------------------------------------------------
    def _dataset(self, name: str) -> _DS:
        ds = self._ds.get(name)
        if ds is None:
            raise UnknownDataset(name)
        return ds

    def _field(self, ds: _DS, name: str) -> _F:
        f = ds.fields.get(name)
        if f is None:
            raise InvalidRequest(f"unknown field {name!r} on {ds.canonical!r}")
        return f

    # ---- value conversion -------------------------------------------------------------------
    @staticmethod
    def forward(f: _F, v: Any, row: dict[str, Any]) -> Any:
        if v is None:
            return None
        k = f.tr.kind
        if k == "identity":
            return v
        if k == "scale":
            return float(v) / (f.tr.divisor or 1)
        if k == "scale_by_currency":
            cur = row.get(f.tr.currency_field or "")
            return float(v) / (10 ** currency_exponent(str(cur))) if cur else float(v) / 100
        if k == "code_map":
            return f.tr.mapping.get(str(v), v)
        if k == "date_prefix":
            return str(v)[:10]
        if k in {"epoch_s", "epoch_ms"}:
            secs = float(v) / (1000 if k == "epoch_ms" else 1)
            return datetime.fromtimestamp(secs, UTC).date().isoformat()
        return v

    def _epoch_bounds(self, f: _F, d: str) -> tuple[int, int]:
        day = datetime.fromisoformat(d).replace(tzinfo=UTC)
        mult = 1000 if f.tr.kind == "epoch_ms" else 1
        start = int(day.timestamp()) * mult
        return start, start + 86_400 * mult - 1

    def _sources_for(self, f: _F, value: Scalar) -> list[Scalar]:
        m = f.tr.mapping
        out: list[Scalar] = [k for k, v in m.items() if v == value]
        if str(value) not in m:
            out.append(value)
        return out

    def _cmp(self, ds: _DS, f: _F, op: str, value: Scalar) -> Predicate:
        k = f.tr.kind
        src = f.source
        if k == "identity":
            return Cmp(op=op, field=src, value=value)  # type: ignore[arg-type]
        if k == "scale":
            return Cmp(op=op, field=src, value=_num(float(value) * (f.tr.divisor or 1)))  # type: ignore[arg-type]
        if k == "scale_by_currency":
            return self._ccy_cmp(f, op, float(value))
        if k == "code_map":
            if op not in {"eq", "ne"}:
                raise InvalidRequest(
                    f"{f.canonical}: ordering comparisons on a coded field are not supported"
                )
            vals = self._sources_for(f, value)
            node: Predicate = InList(field=src, value=vals)
            return node if op == "eq" else Not(arg=node)
        if k == "date_prefix":
            d = str(value)
            end = d + (f.tr.separator or "T") + _END
            if op == "eq":
                return Between(field=src, low=d, high=end)
            if op == "ne":
                return Not(arg=Between(field=src, low=d, high=end))
            return Cmp(op=op, field=src, value=d if op in {"gte", "lt"} else end)  # type: ignore[arg-type]
        if k in {"epoch_s", "epoch_ms"}:
            lo, hi = self._epoch_bounds(f, str(value))
            if op == "eq":
                return Between(field=src, low=lo, high=hi)
            if op == "ne":
                return Not(arg=Between(field=src, low=lo, high=hi))
            return Cmp(op=op, field=src, value=lo if op in {"gte", "lt"} else hi)  # type: ignore[arg-type]
        raise InvalidRequest(f"unsupported transform {k}")

    def _ccy_cmp(self, f: _F, op: Any, value: float) -> Predicate:
        """Minor units with a per-row currency exponent: one clause per exponent group."""
        ccy = f.tr.currency_field or ""
        groups: dict[int, list[str]] = {}
        for code, e in CURRENCY_EXPONENT.items():
            groups.setdefault(e, []).append(code)
        clauses: list[Predicate] = []
        for e, codes in sorted(groups.items()):
            clauses.append(
                And(
                    args=[
                        InList(field=ccy, value=[*sorted(codes)]),
                        Cmp(op=op, field=f.source, value=_num(value * 10**e)),
                    ]
                )
            )
        others = sorted(c for cs in groups.values() for c in cs)
        clauses.append(
            And(
                args=[
                    Not(arg=InList(field=ccy, value=[*others])),
                    Cmp(op=op, field=f.source, value=_num(value * 100)),
                ]
            )
        )
        return Or(args=clauses)

    def _between(self, ds: _DS, f: _F, lo: Scalar, hi: Scalar) -> Predicate:
        k = f.tr.kind
        if k == "identity":
            return Between(field=f.source, low=lo, high=hi)
        if k == "scale":
            d = f.tr.divisor or 1
            return Between(field=f.source, low=_num(float(lo) * d), high=_num(float(hi) * d))
        if k == "date_prefix":
            return Between(
                field=f.source, low=str(lo), high=str(hi) + (f.tr.separator or "T") + _END
            )
        if k in {"epoch_s", "epoch_ms"}:
            return Between(
                field=f.source,
                low=self._epoch_bounds(f, str(lo))[0],
                high=self._epoch_bounds(f, str(hi))[1],
            )
        return And(args=[self._cmp(ds, f, "gte", lo), self._cmp(ds, f, "lte", hi)])

    # ---- predicate translation --------------------------------------------------------------
    def _pred(self, ds: _DS, p: Predicate) -> Predicate:
        if isinstance(p, Cmp):
            return self._cmp(ds, self._field(ds, p.field), p.op, p.value)
        if isinstance(p, InList):
            f = self._field(ds, p.field)
            if f.tr.kind == "identity":
                return InList(field=f.source, value=p.value)
            if f.tr.kind == "code_map":
                return InList(
                    field=f.source, value=[s for v in p.value for s in self._sources_for(f, v)]
                )
            return (
                Or(args=[self._cmp(ds, f, "eq", v) for v in p.value])
                if p.value
                else InList(field=f.source, value=[])
            )
        if isinstance(p, Between):
            return self._between(ds, self._field(ds, p.field), p.low, p.high)
        if isinstance(p, And):
            return And(args=[self._pred(ds, a) for a in p.args])
        if isinstance(p, Or):
            return Or(args=[self._pred(ds, a) for a in p.args])
        if isinstance(p, Not):
            return Not(arg=self._pred(ds, p.arg))
        if isinstance(p, Related):
            other = self._dataset(p.dataset)
            return Related(
                dataset=other.source, local=self._field(ds, p.local).source,
                remote=self._field(other, p.remote).source,
                where=self._pred(other, p.where) if p.where is not None else None,
            )  # fmt: skip
        raise InvalidRequest("unsupported predicate")

    def _filters(self, ds: _DS, filters: list[Filter]) -> list[Filter]:
        out: list[Filter] = []
        for flt in filters:
            f = self._field(ds, flt.field)
            if f.tr.kind == "identity":
                out.append(Filter(field=f.source, op=flt.op, value=flt.value))
            elif f.tr.kind == "scale" and not isinstance(flt.value, list):
                out.append(
                    Filter(
                        field=f.source,
                        op=flt.op,
                        value=_num(float(flt.value) * (f.tr.divisor or 1)),
                    )
                )
            elif f.tr.kind == "code_map" and flt.op in {"eq", "in"}:
                vals = [flt.value] if not isinstance(flt.value, list) else flt.value
                out.append(
                    Filter(
                        field=f.source,
                        op="in",
                        value=[s for v in vals for s in self._sources_for(f, v)],
                    )
                )
            else:
                raise InvalidRequest(
                    f"filters on {flt.field!r} need a predicate tree, which this source may not support"
                )
        return out

    # ---- verbs ------------------------------------------------------------------------------
    def describe(self, dataset: str) -> DatasetDescription:
        ds = self._dataset(dataset)
        # the wrapped connector must still be able to describe the source object
        self._inner.describe(ds.source)
        return DatasetDescription(
            dataset=dataset,
            columns=[Column(name=n, type=f.ptype) for n, f in ds.fields.items()],
            key=ds.key,
        )

    def _rows(self, ds: _DS, rows: list[dict[str, Any]], names: list[str]) -> list[dict[str, Any]]:
        out = []
        for r in rows:
            out.append(
                {n: self.forward(ds.fields[n], r.get(ds.fields[n].source), r) for n in names}
            )
        return out

    @property
    def inner(self) -> ReadOnlyConnector:
        """The source connector this one translates for. Cost accounting wraps it."""
        return self._inner

    def search(self, request: SearchRequest) -> ConnectorResult:
        ds = self._dataset(request.dataset)
        names = list(request.fields or ds.fields)
        src_fields = [self._field(ds, n).source for n in names]
        extra = [
            f.tr.currency_field for n in names
            if (f := ds.fields[n]).tr.kind == "scale_by_currency" and f.tr.currency_field
        ]  # fmt: skip
        fetch = list(dict.fromkeys([*src_fields, *(x for x in extra if x)]))
        order = []
        for o in request.order_by:
            f = self._field(ds, o.lstrip("-"))
            if f.tr.kind in {"code_map", "scale_by_currency"}:
                raise InvalidRequest(
                    f"cannot order by {f.canonical!r}: its order differs in the source"
                )
            order.append(("-" if o.startswith("-") else "") + f.source)
        order = order or [ds.fields[ds.key].source]
        res = self._inner.search(
            SearchRequest(
                dataset=ds.source,
                filters=self._filters(ds, request.filters),
                where=self._pred(ds, request.where) if request.where is not None else None,
                fields=fetch,
                order_by=order,
                limit=request.limit,
            )
        )
        # a search index returns nested documents; the mapping names their fields by dotted path
        src_rows = [
            flatten(r) if any(isinstance(x, dict) for x in r.values()) else r for r in res.rows
        ]
        return ConnectorResult(
            rows=self._rows(ds, src_rows, names),
            truncated=res.truncated,
            fingerprint=res.fingerprint,
        )

    def get(self, request: GetRequest) -> ConnectorResult:
        ds = self._dataset(request.dataset)
        res = self.search(
            SearchRequest(
                dataset=request.dataset,
                filters=[Filter(field=ds.key, op="eq", value=request.key)],
                limit=1,
            )
        )
        return ConnectorResult(rows=res.rows[:1], truncated=False, fingerprint=res.fingerprint)

    def aggregate(self, request: AggregateRequest) -> ConnectorResult:
        ds = self._dataset(request.dataset)
        groups: list[
            tuple[str, str, str, _F]
        ] = []  # (canonical out name, source out name, bucket, field)
        src_groups: list[str] = []
        for g in request.group_by:
            name, _, bucket = g.partition("@")
            f = self._field(ds, name)
            if f.tr.kind in {"epoch_s", "epoch_ms", "scale_by_currency"} or (
                f.tr.kind == "date_prefix" and not bucket
            ):
                raise InvalidRequest(
                    f"cannot group by {name!r} without a day, month or year bucket"
                    if f.tr.kind == "date_prefix"
                    else f"cannot group by {name!r}: its representation differs in the source"
                )
            src = f"{f.source}@{bucket}" if bucket else f.source
            src_groups.append(src)
            groups.append(
                (
                    f"{name}_{bucket}" if bucket else name,
                    f"{f.source}_{bucket}" if bucket else f.source,
                    bucket,
                    f,
                )
            )
        metrics: list[Metric] = []
        div: dict[str, int] = {}
        for m in request.metrics:
            if m.field == "*":
                metrics.append(m)
                continue
            f = self._field(ds, m.field)
            if f.tr.kind == "scale_by_currency" and m.fn != "count":
                raise InvalidRequest(
                    f"{m.fn} over {m.field!r} mixes currency exponents; group by currency first"
                )
            if f.tr.kind in {"code_map", "date_prefix", "epoch_s", "epoch_ms"} and m.fn != "count":
                raise InvalidRequest(f"{m.fn} over {m.field!r} is not meaningful")
            if f.tr.kind == "scale" and m.fn != "count":
                div[m.alias] = f.tr.divisor or 1
            metrics.append(Metric(fn=m.fn, field=f.source, alias=m.alias))
        order: list[str] = []
        rename = {c: s for c, s, _, _ in groups}
        for o in request.order_by:
            name = o.lstrip("-")
            order.append(("-" if o.startswith("-") else "") + rename.get(name, name))
        res = self._inner.aggregate(
            AggregateRequest(
                dataset=ds.source, group_by=src_groups, metrics=metrics,
                filters=self._filters(ds, request.filters),
                where=self._pred(ds, request.where) if request.where is not None else None,
                order_by=order, limit=request.limit,
            )
        )  # fmt: skip
        rows: list[dict[str, Any]] = []
        for r in res.rows:
            new: dict[str, Any] = {}
            for cname, sname, bucket, f in groups:
                v = r.get(sname)
                new[cname] = self.forward(f, v, r) if not bucket else v
            for m in request.metrics:
                v = r.get(m.alias)
                new[m.alias] = (
                    (float(v) / div[m.alias]) if (m.alias in div and v is not None) else v
                )
            rows.append(new)
        return ConnectorResult(rows=rows, truncated=res.truncated, fingerprint=res.fingerprint)
