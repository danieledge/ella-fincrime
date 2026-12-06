"""Search request validator. Allow-list based, applied right before the wire.

A body passes only if every query clause, aggregation and top-level key is on a known list.
Scripts, runtime mappings, stored scripts, templates, term lookups, regular expressions and
leading wildcards are refused, along with anything this module does not recognise. What is
returned is a copy with `size` tightened and a `timeout` set.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from ella_connector_sdk import ReadOnlyViolation

from .scope import check_index_expression


class DslRejected(ReadOnlyViolation):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class DslLimits:
    max_size: int = 1000
    max_window: int = 10_000
    max_aggs: int = 20
    max_agg_depth: int = 3
    max_buckets: int = 1000
    max_terms: int = 1000
    max_query_depth: int = 8
    timeout: str = "5s"


# Banned at any depth, as a key. Over-broad on purpose: a document field that happens to be
# called "script" cannot be queried, which is the safe direction.
FORBIDDEN_KEYS = frozenset(
    {
        "script",
        "script_fields",
        "script_score",
        "scripted_metric",
        "runtime_mappings",
        "_script",
        "stored_script",
        "source",
        "inline",
        "template",
        "params",
        "indexed_shape",
        "lang",
        "pipeline",
        "scroll",
        "stored_fields",
        "docvalue_fields",
        "highlight",
        "suggest",
        "rescore",
        "collapse",
        "knn",
        "retriever",
        "sub_searches",
    }
)
_TOP = {
    "query",
    "aggs",
    "aggregations",
    "sort",
    "_source",
    "fields",
    "size",
    "from",
    "search_after",
    "track_total_hits",
    "timeout",
    "pit",
    "terminate_after",
}
_FIELD_QUERIES = {"match", "match_phrase", "term", "prefix", "wildcard", "range"}
_METRIC_AGGS = {"sum", "avg", "min", "max", "value_count", "cardinality", "stats"}
_BUCKET_AGGS = {"terms", "date_histogram", "histogram", "range", "filter", "filters"}
_AGG_OPTS = {
    "field",
    "size",
    "order",
    "min_doc_count",
    "missing",
    "shard_size",
    "calendar_interval",
    "fixed_interval",
    "interval",
    "format",
    "time_zone",
    "ranges",
    "filters",
    "keyed",
    "precision_threshold",
}


def _scan_keys(node: Any, depth: int = 0) -> None:
    if depth > 40:
        raise DslRejected("body is nested too deeply")
    if isinstance(node, dict):
        for k, v in node.items():
            if not isinstance(k, str):
                raise DslRejected("non-string key")
            if k in FORBIDDEN_KEYS:
                raise DslRejected(f"{k!r} is not allowed")
            _scan_keys(v, depth + 1)
    elif isinstance(node, list):
        for v in node:
            _scan_keys(v, depth + 1)


def _scalar(v: Any) -> bool:
    return isinstance(v, str | int | float | bool) or v is None


def _query(node: Any, lim: DslLimits, depth: int = 0) -> None:
    if depth > lim.max_query_depth:
        raise DslRejected("query is nested too deeply")
    if not isinstance(node, dict) or len(node) != 1:
        raise DslRejected("a query clause must be an object with one key")
    ((kind, spec),) = node.items()
    if not isinstance(spec, dict):
        raise DslRejected(f"{kind} clause must be an object")
    if kind in {"match_all", "match_none"}:
        if set(spec) - {"boost"}:
            raise DslRejected(f"{kind} takes no options")
    elif kind == "bool":
        if set(spec) - {"must", "filter", "should", "must_not", "minimum_should_match", "boost"}:
            raise DslRejected("unknown key in bool")
        for key in ("must", "filter", "should", "must_not"):
            clauses = spec.get(key, [])
            for c in clauses if isinstance(clauses, list) else [clauses]:
                _query(c, lim, depth + 1)
    elif kind == "constant_score":
        if set(spec) - {"filter", "boost"} or "filter" not in spec:
            raise DslRejected("unknown key in constant_score")
        _query(spec["filter"], lim, depth + 1)
    elif kind == "nested":
        if set(spec) - {"path", "query", "score_mode", "ignore_unmapped"}:
            raise DslRejected("unknown key in nested")
        _query(spec.get("query"), lim, depth + 1)
    elif kind == "exists":
        if set(spec) != {"field"} or not isinstance(spec["field"], str):
            raise DslRejected("exists needs only a field")
    elif kind == "ids":
        vals = spec.get("values")
        if set(spec) != {"values"} or not isinstance(vals, list) or len(vals) > lim.max_terms:
            raise DslRejected("ids needs a bounded list of values")
        if not all(isinstance(v, str) for v in vals):
            raise DslRejected("ids values must be strings")
    elif kind == "terms":
        fields = {k: v for k, v in spec.items() if k != "boost"}
        if len(fields) != 1:
            raise DslRejected("terms needs one field")
        ((_, vals),) = fields.items()
        if not isinstance(vals, list) or len(vals) > lim.max_terms:
            raise DslRejected("terms needs a bounded list (no term lookups)")
        if not all(_scalar(v) for v in vals):
            raise DslRejected("terms values must be scalars")
    elif kind == "multi_match":
        if set(spec) - {"query", "fields", "type", "operator", "boost"}:
            raise DslRejected("unknown key in multi_match")
    elif kind in _FIELD_QUERIES:
        fields = {k: v for k, v in spec.items() if k != "boost"}
        if len(fields) != 1:
            raise DslRejected(f"{kind} needs one field")
        ((_, val),) = fields.items()
        value = val.get("value", val.get("query")) if isinstance(val, dict) else val
        if isinstance(val, dict) and not set(val) <= {
            "value",
            "query",
            "boost",
            "case_insensitive",
            "operator",
            "gt",
            "gte",
            "lt",
            "lte",
            "format",
            "time_zone",
            "relation",
        }:
            raise DslRejected(f"unknown option in {kind}")
        if kind == "range":
            if not isinstance(val, dict):
                raise DslRejected("range needs bounds")
        elif not _scalar(value):
            raise DslRejected(f"{kind} value must be a scalar")
        if kind in {"wildcard", "prefix"} and str(value)[:1] in {"*", "?", ""}:
            raise DslRejected("leading wildcard is not allowed")
    else:
        raise DslRejected(f"query type {kind!r} is not allowed")


def _aggs(node: Any, lim: DslLimits, depth: int, counter: list[int]) -> None:
    if depth > lim.max_agg_depth:
        raise DslRejected("aggregations are nested too deeply")
    if not isinstance(node, dict):
        raise DslRejected("aggs must be an object")
    for name, agg in node.items():
        counter[0] += 1
        if counter[0] > lim.max_aggs:
            raise DslRejected("too many aggregations")
        if not isinstance(name, str) or not isinstance(agg, dict):
            raise DslRejected("bad aggregation")
        subs = {k: v for k, v in agg.items() if k in {"aggs", "aggregations"}}
        kinds = [k for k in agg if k not in subs]
        if len(kinds) != 1:
            raise DslRejected("an aggregation has exactly one type")
        kind, spec = kinds[0], agg[kinds[0]]
        if kind not in _METRIC_AGGS | _BUCKET_AGGS:
            raise DslRejected(f"aggregation type {kind!r} is not allowed")
        if not isinstance(spec, dict):
            raise DslRejected("aggregation body must be an object")
        if kind == "filter":
            _query(spec, lim, 0)
        else:
            if set(spec) - _AGG_OPTS:
                raise DslRejected(f"unknown option in {kind}")
            if kind == "filters":
                for q in (spec.get("filters") or {}).values():
                    _query(q, lim, 0)
            size = spec.get("size")
            if size is not None and (not isinstance(size, int) or size > lim.max_buckets):
                raise DslRejected("aggregation size is over the cap")
        for sub in subs.values():
            if kind in _METRIC_AGGS:
                raise DslRejected("metric aggregations take no sub-aggregations")
            _aggs(sub, lim, depth + 1, counter)


def validate_search_body(
    body: Any,
    *,
    limits: DslLimits = DslLimits(),
    pit_ids: Iterable[str] = (),
) -> dict[str, Any]:
    """Return a tightened copy of a search body, or raise DslRejected."""
    if not isinstance(body, dict):
        raise DslRejected("body must be an object")
    _scan_keys(body)
    extra = set(body) - _TOP
    if extra:
        raise DslRejected(f"top-level key {sorted(extra)[0]!r} is not allowed")
    out: dict[str, Any] = json.loads(
        json.dumps(body)
    )  # detaches the copy; also refuses non-JSON values
    if "query" in out:
        _query(out["query"], limits)
    aggs = out.get("aggs", out.get("aggregations"))
    if aggs is not None:
        _aggs(aggs, limits, 1, [0])
    size = out.get("size", limits.max_size)
    frm = out.get("from", 0)
    if not isinstance(size, int) or not isinstance(frm, int) or size < 0 or frm < 0:
        raise DslRejected("size and from must be non-negative integers")
    if frm + size > limits.max_window:
        raise DslRejected("from + size is over the result window")
    out["size"] = min(size, limits.max_size + 1)
    sort = out.get("sort")
    if sort is not None and not (
        isinstance(sort, list)
        and all(isinstance(s, str) or (isinstance(s, dict) and len(s) == 1) for s in sort)
    ):
        raise DslRejected("sort must be a list of fields")
    sa = out.get("search_after")
    if sa is not None and not (isinstance(sa, list) and all(_scalar(v) for v in sa)):
        raise DslRejected("search_after must be a list of scalars")
    tth = out.get("track_total_hits", False)
    if not isinstance(tth, bool) and not (isinstance(tth, int) and tth <= limits.max_window):
        raise DslRejected("track_total_hits is over the cap")
    ta = out.get("terminate_after")
    if ta is not None and (not isinstance(ta, int) or ta > 1_000_000):
        raise DslRejected("terminate_after is over the cap")
    src = out.get("_source")
    if src is not None and not isinstance(src, bool | list | dict):
        raise DslRejected("bad _source")
    out["timeout"] = limits.timeout
    pit = out.get("pit")
    if pit is not None:
        if not isinstance(pit, dict) or set(pit) - {"id", "keep_alive"}:
            raise DslRejected("bad pit")
        if pit.get("id") not in set(pit_ids):
            raise DslRejected("pit id was not issued to this connector instance")
        if pit.get("keep_alive", "1m") not in {"30s", "1m"}:
            raise DslRejected("pit keep_alive is over the cap")
    return out


def validate_msearch_body(
    text: Any, *, scope: Iterable[str], limits: DslLimits = DslLimits()
) -> list[tuple[str, dict[str, Any]]]:
    """Validate a newline-delimited multi-search body. Header lines may only name in-scope indices."""
    if not isinstance(text, str) or not text.endswith("\n"):
        raise DslRejected("msearch body must be newline-delimited text")
    lines = text.rstrip("\n").split("\n")
    if len(lines) % 2 or len(lines) > 40:
        raise DslRejected("msearch needs header and body line pairs, at most 20")
    out: list[tuple[str, dict[str, Any]]] = []
    for i in range(0, len(lines), 2):
        try:
            header, body = json.loads(lines[i]), json.loads(lines[i + 1])
        except ValueError as e:
            raise DslRejected("msearch line is not JSON") from e
        if not isinstance(header, dict) or set(header) - {"index"}:
            raise DslRejected("msearch header may only name an index")
        idx = header.get("index")
        if not isinstance(idx, str):
            raise DslRejected("msearch header needs an index")
        check_index_expression(idx, scope)
        out.append((idx, validate_search_body(body, limits=limits)))
    return out
