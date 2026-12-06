"""Elasticsearch and OpenSearch connector.

Typed requests are compiled to search bodies, validated by the DSL validator, and sent
through the SDK's read-only HTTP client. The model never supplies an endpoint, a method or a
query body. Datasets are indices or aliases inside the configured scope.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ella_connector_sdk import (
    AggregateRequest,
    And,
    Between,
    Cmp,
    Column,
    ConnectorResult,
    DatasetDescription,
    EgressPolicy,
    EnvFileSecretResolver,
    Filter,
    GetRequest,
    HttpxTransport,
    InList,
    InvalidRequest,
    Manifest,
    Not,
    Or,
    Predicate,
    PrivilegeGate,
    PrivilegeMonitor,
    PrivilegeStatus,
    ReadOnlyHttpClient,
    SearchRequest,
    SecretResolver,
    SsrfPolicy,
    UnknownDataset,
    build_auth_headers,
)
from ella_connector_sdk.egress import Transport
from ella_domain import AuditSink, hash_json

from .client import HttpStatusError, SearchIndexClient
from .config import SearchIndexConfig
from .dsl import DslLimits
from .privcheck import elasticsearch_findings, opensearch_findings
from .schema import FieldInfo, merge_fields
from .scope import check_index_expression, hit_in_scope

log = logging.getLogger(__name__)
_MANIFEST = Path(__file__).with_name("manifest.json")
_RANGE = {"gt": "gt", "gte": "gte", "lt": "lt", "lte": "lte"}
_TEXTY = {"text", "match_only_text", "search_as_you_type"}
_NUMERIC = {"long", "integer", "short", "byte", "double", "float", "half_float", "scaled_float"}


class SearchIndexConnector:
    def __init__(
        self,
        config: SearchIndexConfig,
        *,
        audit: AuditSink,
        resolver: SecretResolver | None = None,
        gate: PrivilegeGate | None = None,
        transport: Transport | None = None,
    ) -> None:
        self._cfg = config
        self._audit = audit
        base = Manifest.load(_MANIFEST)
        pit = "pit" in config.side_effects_enabled
        rules = [
            r.model_copy(update={"host": config.host})
            for r in base.egress
            if pit or not r.id.startswith("pit_")
        ]
        self._manifest = base.with_egress(rules)
        headers, self._secrets = build_auth_headers(
            config.auth, resolver or EnvFileSecretResolver()
        )
        if transport is None:
            transport = HttpxTransport(
                ssrf=SsrfPolicy(frozenset({config.host}), allow_loopback=config.allow_loopback),
                timeout_s=config.timeout_s,
                max_bytes=base.limits.max_bytes,
                verify=config.ca_bundle or config.verify_tls,
            )
        self._transport = transport
        http = ReadOnlyHttpClient(
            EgressPolicy(rules),
            base_url=config.base_url,
            transport=transport,
            audit=audit,
            connector_id=base.id,
        )
        self._product: str = config.product
        self._limits = DslLimits(max_size=base.limits.max_rows)
        self._ops = SearchIndexClient(
            http,
            headers=headers,
            scope=config.indices,
            limits=self._limits,
            product=lambda: self._product,
            pit_enabled=pit,
        )
        self._fields: dict[str, list[FieldInfo]] = {}
        if self._product == "auto":
            self._product = self._detect_product()
        self._monitor = PrivilegeMonitor(base.id, gate or PrivilegeGate(audit=audit), self._inspect)
        self._monitor.check()

    # ---- lifecycle ----------------------------------------------------------------------

    @property
    def manifest(self) -> Manifest:
        return self._manifest

    @property
    def status(self) -> PrivilegeStatus:
        return self._monitor.status

    def recheck(self) -> PrivilegeStatus:
        self._fields.clear()
        return self._monitor.check()

    def dispose(self) -> None:
        close = getattr(self._transport, "close", None)
        if callable(close):
            close()

    # ---- product and privileges ---------------------------------------------------------

    def _detect_product(self) -> str:
        try:
            version = self._ops.info().get("version") or {}
        except HttpStatusError as e:
            # A read-only role often cannot read the root document. The security plugin's
            # account endpoint only exists on OpenSearch, so a 200 there settles it.
            if e.status == 403 and self._ops.opensearch_account().status == 200:
                return "opensearch"
            raise InvalidRequest("cannot detect the product; set `product` in the config") from None
        if str(version.get("distribution", "")).lower() == "opensearch":
            return "opensearch"
        if version.get("build_flavor") or version.get("lucene_version"):
            return "elasticsearch"
        raise InvalidRequest("cluster is neither Elasticsearch nor OpenSearch")

    def _inspect(self) -> list[str]:
        scope = list(self._cfg.indices)
        if self._product == "opensearch":
            return opensearch_findings(
                self._ops, scope, self._cfg.attest_read_only, self._cfg.role_definitions
            )
        return elasticsearch_findings(self._ops, scope, self._cfg.attest_read_only)

    # ---- mapping ------------------------------------------------------------------------

    def _dataset_fields(self, dataset: str) -> list[FieldInfo]:
        self._monitor.require_usable()
        if "," in dataset:
            raise InvalidRequest("one dataset at a time")
        try:
            check_index_expression(dataset, self._cfg.indices)
        except Exception as e:
            raise UnknownDataset(dataset) from e
        if dataset not in self._fields:
            self._fields[dataset] = merge_fields(self._ops.mapping(dataset))
        return self._fields[dataset]

    def _field(self, dataset: str, name: str, *, for_sort: bool = False) -> str:
        """Resolve a requested field to the path the query uses (keyword sub-field for text)."""
        if name in {"_id", "_index"} and not for_sort:
            return name
        for f in self._dataset_fields(dataset):
            if f.path == name:
                if f.type in _TEXTY:
                    kw = next((s for s in f.subfields if s.type == "keyword"), None)
                    if kw is None:
                        if for_sort:
                            raise InvalidRequest(f"field {name!r} is text with no keyword form")
                        return name
                    return f"{name}.{kw.name}"
                return name
        raise InvalidRequest(f"unknown field {name!r}")

    def describe(self, dataset: str) -> DatasetDescription:
        fields = self._dataset_fields(dataset)
        return DatasetDescription(
            dataset=dataset,
            columns=[Column(name=f.path, type=f.type) for f in fields if f.type != "object"],
            key="_id",
        )

    # ---- compile ------------------------------------------------------------------------

    def _filters(self, dataset: str, filters: list[Filter]) -> list[dict[str, Any]]:
        must: list[dict[str, Any]] = []
        for f in filters:
            field = self._field(dataset, f.field)
            if f.op == "in":
                if not isinstance(f.value, list):
                    raise InvalidRequest("'in' needs a list")
                must.append({"terms": {field: list(f.value)}})
            elif isinstance(f.value, list):
                raise InvalidRequest(f"{f.op!r} needs a scalar")
            elif f.op == "eq":
                must.append({"term": {field: f.value}})
            elif f.op == "ne":
                must.append({"bool": {"must_not": [{"term": {field: f.value}}]}})
            else:
                must.append({"range": {field: {_RANGE[f.op]: f.value}}})
        return must

    def _tree(self, dataset: str, node: Predicate | None) -> list[dict[str, Any]]:
        """Boolean tree to bool clauses. Relations across datasets cannot be expressed here."""
        if node is None:
            return []

        def go(p: Predicate) -> dict[str, Any]:
            if isinstance(p, Cmp):
                return self._filters(dataset, [Filter(field=p.field, op=p.op, value=p.value)])[0]
            if isinstance(p, InList):
                return {"terms": {self._field(dataset, p.field): list(p.value)}}
            if isinstance(p, Between):
                f = self._field(dataset, p.field)
                return {"range": {f: {"gte": p.low, "lte": p.high}}}
            if isinstance(p, And):
                return {"bool": {"filter": [go(a) for a in p.args]}}
            if isinstance(p, Or):
                return {"bool": {"should": [go(a) for a in p.args], "minimum_should_match": 1}}
            if isinstance(p, Not):
                return {"bool": {"must_not": [go(p.arg)]}}
            raise InvalidRequest("relations across datasets are not supported by search-index")

        return [go(node)]

    def _sort(self, dataset: str, order_by: list[str]) -> list[Any]:
        sort: list[Any] = []
        for o in order_by:
            name = o.lstrip("-")
            sort.append(
                {self._field(dataset, name, for_sort=True): "desc" if o[0] == "-" else "asc"}
            )
        tie = self._cfg.tiebreaker_field
        if tie != "_id":
            tie = self._field(dataset, tie, for_sort=True)
        sort.append({tie: "asc"})
        return sort

    def _run_search(
        self, dataset: str, body: dict[str, Any], limit: int
    ) -> tuple[list[dict[str, Any]], bool, str]:
        """Page with search_after until limit + 1 hits are in hand or the index runs out."""
        hits: list[dict[str, Any]] = []
        page = min(self._cfg.page_size, limit + 1)
        fp = hash_json({"dataset": dataset, "body": body})[:16]
        after: list[Any] | None = None
        while len(hits) < limit + 1:
            req = {**body, "size": min(page, limit + 1 - len(hits))}
            if after is not None:
                req["search_after"] = after
            resp = self._ops.search(dataset, req)
            got = (resp.get("hits") or {}).get("hits") or []
            for h in got:
                if hit_in_scope(str(h.get("_index", "")), self._cfg.indices):
                    hits.append(h)
                else:
                    self._audit.record(
                        "scope.filtered", {"connector": self._manifest.id, "dataset": dataset}
                    )
            if len(got) < req["size"] or not got or "sort" not in got[-1]:
                break
            after = got[-1]["sort"]
        return hits, len(hits) > limit, fp

    # ---- verbs --------------------------------------------------------------------------

    def search(self, request: SearchRequest) -> ConnectorResult:
        ds = request.dataset
        fields = self._dataset_fields(ds)
        names = {f.path for f in fields}
        limit = min(request.limit, self._manifest.limits.max_rows)
        body: dict[str, Any] = {
            "query": {
                "bool": {
                    "filter": self._filters(ds, request.filters) + self._tree(ds, request.where)
                }
            },
            "sort": self._sort(ds, request.order_by),
            "track_total_hits": False,
        }
        if request.fields:
            for c in request.fields:
                if c not in names:
                    raise InvalidRequest(f"unknown field {c!r}")
            body["_source"] = list(request.fields)
        hits, truncated, fp = self._run_search(ds, body, limit)
        rows = [dict(h.get("_source") or {}) for h in hits[:limit]]
        return ConnectorResult(rows=rows, truncated=truncated, fingerprint=fp)

    def get(self, request: GetRequest) -> ConnectorResult:
        ds = request.dataset
        self._dataset_fields(ds)
        body = {"query": {"ids": {"values": [str(request.key)]}}, "size": 1}
        resp = self._ops.search(ds, body)
        hits = [
            h
            for h in (resp.get("hits") or {}).get("hits") or []
            if hit_in_scope(str(h.get("_index", "")), self._cfg.indices)
        ]
        return ConnectorResult(
            rows=[dict(h.get("_source") or {}) for h in hits[:1]],
            fingerprint=hash_json({"dataset": ds, "body": body})[:16],
        )

    def aggregate(self, request: AggregateRequest) -> ConnectorResult:
        ds = request.dataset
        self._dataset_fields(ds)
        limit = min(request.limit, self._manifest.limits.max_rows)
        group = [(g, self._field(ds, g)) for g in request.group_by]
        if len(group) > 3:
            raise InvalidRequest("at most three group fields")
        metrics: dict[str, dict[str, Any]] = {}
        for m in request.metrics:
            if m.field == "*":
                if m.fn != "count":
                    raise InvalidRequest("only count may use *")
                continue
            fn = "value_count" if m.fn == "count" else m.fn
            metrics[m.alias] = {fn: {"field": self._field(ds, m.field)}}
        body: dict[str, Any] = {
            "query": {
                "bool": {
                    "filter": self._filters(ds, request.filters) + self._tree(ds, request.where)
                }
            },
            "size": 0,
            "track_total_hits": True,
        }
        inner = dict(metrics)
        aggs: dict[str, Any] = inner
        for i, (_, path) in reversed(list(enumerate(group))):
            level: dict[str, Any] = {"terms": {"field": path, "size": limit}}
            if aggs:
                level["aggs"] = aggs
            aggs = {f"g{i}": level}
        if aggs:
            body["aggs"] = aggs
        resp = self._ops.search(ds, body)
        rows: list[dict[str, Any]] = []
        truncated = False

        def metric_values(node: dict[str, Any], count: int) -> dict[str, Any]:
            out: dict[str, Any] = {}
            for m in request.metrics:
                out[m.alias] = count if m.field == "*" else (node.get(m.alias) or {}).get("value")
            return out

        def walk(node: dict[str, Any], depth: int, key: dict[str, Any], count: int) -> None:
            nonlocal truncated
            if depth == len(group):
                rows.append({**key, **metric_values(node, count)})
                return
            agg = node.get(f"g{depth}") or {}
            if agg.get("sum_other_doc_count"):
                truncated = True
            for b in agg.get("buckets", []):
                walk(b, depth + 1, {**key, group[depth][0]: b["key"]}, int(b["doc_count"]))

        total = int(((resp.get("hits") or {}).get("total") or {}).get("value", 0))
        walk(resp.get("aggregations") or {}, 0, {}, total)
        rows.sort(key=lambda r: tuple(str(r[g]) for g, _ in group))
        known = {g for g, _ in group} | {m.alias for m in request.metrics}
        for o in reversed(request.order_by):
            key = o.lstrip("-")
            if key not in known:
                raise InvalidRequest(f"unknown order field {key!r}")
            rows.sort(key=_sorter(key), reverse=o.startswith("-"))
        truncated = truncated or len(rows) > limit
        return ConnectorResult(
            rows=rows[:limit],
            truncated=truncated,
            fingerprint=hash_json({"dataset": ds, "body": body})[:16],
        )


def _sorter(key: str) -> Callable[[dict[str, Any]], tuple[bool, Any]]:
    return lambda r: (r[key] is None, r[key])


def create_connector(
    config: dict[str, Any],
    *,
    audit: AuditSink,
    resolver: SecretResolver | None = None,
    gate: PrivilegeGate | None = None,
    transport: Transport | None = None,
) -> SearchIndexConnector:
    return SearchIndexConnector(
        SearchIndexConfig.model_validate(config),
        audit=audit,
        resolver=resolver,
        gate=gate,
        transport=transport,
    )
