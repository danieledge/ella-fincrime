"""An in-process stand-in for an Elasticsearch or OpenSearch cluster.

It is a transport for the SDK's HTTP client: no socket, no network. It understands the small
subset of the search API that this connector compiles to (bool filters, term, terms, range,
ids, sorting, search_after, nested terms aggregations with simple metrics) and records every
request it receives so tests can assert what reached the "wire".

Not a search engine. Analysis, scoring and relevance are not modelled.
"""

from __future__ import annotations

import json
import re
from typing import Any

from ella_connector_sdk import HttpRequest, HttpResponse


def _get(doc: dict[str, Any], field: str) -> Any:
    return doc.get(field)


class FakeCluster:
    def __init__(
        self,
        indices: dict[str, dict[str, Any]],
        *,
        product: str = "opensearch",
        privileges: dict[str, Any] | None = None,
        roles: list[str] | None = None,
        role_defs: dict[str, dict[str, Any]] | None = None,
        security: bool = True,
    ) -> None:
        """`indices[name]` = {"mappings": {...properties...}, "docs": [{"_id": ..., ...}]}."""
        self.indices = indices
        self.product = product
        self.privileges = privileges or {}  # for has_privileges: {"cluster": [...], "index": [...]}
        self.roles = roles if roles is not None else ["readall"]
        self.role_defs = role_defs or {}
        self.security = security
        self.sent: list[HttpRequest] = []
        self.pits: list[str] = []

    # transport interface
    def __call__(self, req: HttpRequest) -> HttpResponse:
        self.sent.append(req)
        path = req.url.split("://", 1)[1].split("/", 1)[1]
        path, _, query = ("/" + path).partition("?")
        try:
            return self._route(req.method, path, query, req.body)
        except KeyError:
            return HttpResponse(404, {"error": "index_not_found_exception"})

    def methods(self) -> set[str]:
        return {r.method for r in self.sent}

    def _names(self, expr: str) -> list[str]:
        out: list[str] = []
        for part in expr.split(","):
            rx = re.compile("^" + ".*".join(re.escape(p) for p in part.split("*")) + "$")
            out += [n for n in sorted(self.indices) if rx.match(n)]
        return sorted(set(out))

    def _route(self, method: str, path: str, query: str, body: Any) -> HttpResponse:
        if path == "/":
            version: dict[str, Any] = (
                {"distribution": "opensearch", "number": "2.19.0"}
                if self.product == "opensearch"
                else {"number": "8.15.0", "build_flavor": "default", "lucene_version": "9.11"}
            )
            return HttpResponse(200, {"cluster_name": "synthetic", "version": version})
        if path == "/_plugins/_security/api/account":
            if self.product != "opensearch" or not self.security:
                return HttpResponse(404, {"error": "no handler found"})
            return HttpResponse(
                200, {"user_name": "ella", "roles": self.roles, "backend_roles": []}
            )
        if path.startswith("/_plugins/_security/api/roles/"):
            name = path.rsplit("/", 1)[1]
            if name in self.role_defs:
                return HttpResponse(200, {name: self.role_defs[name]})
            return HttpResponse(403, {"error": "forbidden"})
        if path == "/_security/user/_has_privileges":
            if self.product != "elasticsearch" or not self.security:
                return HttpResponse(404, {"error": "no handler"})
            held = self.privileges
            wanted = body or {}
            return HttpResponse(
                200,
                {
                    "has_all_requested": False,
                    "cluster": {p: p in held.get("cluster", []) for p in wanted.get("cluster", [])},
                    "index": {
                        pat: {p: p in held.get("index", []) for p in spec["privileges"]}
                        for spec in wanted.get("index", [])
                        for pat in spec["names"]
                    },
                },
            )
        m = re.fullmatch(r"/_cat/indices(?:/(.+))?", path)
        if m:
            return HttpResponse(
                200,
                [
                    {
                        "index": n,
                        "docs.count": str(len(self.indices[n]["docs"])),
                        "store.size": "1kb",
                    }
                    for n in self._names(m.group(1) or "*")
                ],
            )
        if path.startswith("/_alias"):
            return HttpResponse(
                200, {n: {"aliases": {}} for n in self._names(path.rsplit("/", 1)[-1])}
            )
        if path.startswith("/_data_stream"):
            return HttpResponse(404, {})
        m = re.fullmatch(r"/([^/]+)/_mapping", path)
        if m:
            names = self._names(m.group(1))
            if not names:
                raise KeyError(m.group(1))
            return HttpResponse(
                200, {n: {"mappings": {"properties": self.indices[n]["mappings"]}} for n in names}
            )
        m = re.fullmatch(r"/([^/]+)/_field_caps", path)
        if m:
            fields: dict[str, Any] = {}
            for n in self._names(m.group(1)):
                for f, spec in self.indices[n]["mappings"].items():
                    t = spec.get("type", "object")
                    fields.setdefault(f, {})[t] = {
                        "type": t,
                        "searchable": True,
                        "aggregatable": t != "text",
                    }
            return HttpResponse(200, {"fields": fields})
        m = re.fullmatch(r"/([^/]+)/(?:_pit|_search/point_in_time)", path)
        if m and method == "POST":
            self.pits.append(f"pit-{len(self.pits) + 1}")
            key = "pit_id" if self.product == "opensearch" else "id"
            return HttpResponse(200, {key: self.pits[-1]})
        if path == "/_search" and method == "POST" and isinstance(body, dict) and body.get("pit"):
            if body["pit"]["id"] not in self.pits:
                return HttpResponse(404, {"error": "no such pit"})
            return self._search(sorted(self.indices), body)
        m = re.fullmatch(r"/([^/]+)/_search", path)
        if m and method == "POST":
            return self._search(self._names(m.group(1)), body)
        return HttpResponse(400, {"error": "unsupported by the fake"})

    # ---- search --------------------------------------------------------------------------

    def _match(self, doc: dict[str, Any], q: dict[str, Any]) -> bool:
        ((kind, spec),) = q.items()
        if kind == "match_all":
            return True
        if kind == "bool":
            for c in _as_list(spec.get("filter")) + _as_list(spec.get("must")):
                if not self._match(doc, c):
                    return False
            if any(self._match(doc, c) for c in _as_list(spec.get("must_not"))):
                return False
            should = _as_list(spec.get("should"))
            return not should or any(self._match(doc, c) for c in should)
        if kind == "term":
            ((f, v),) = spec.items()
            return bool(_get(doc, _base(f)) == (v["value"] if isinstance(v, dict) else v))
        if kind == "terms":
            ((f, vs),) = spec.items()
            return _get(doc, _base(f)) in vs
        if kind == "ids":
            return doc["_id"] in spec["values"]
        if kind == "range":
            ((f, bounds),) = spec.items()
            v = _get(doc, _base(f))
            if v is None:
                return False
            ok = True
            for op, b in bounds.items():
                ok &= {"gt": v > b, "gte": v >= b, "lt": v < b, "lte": v <= b}[op]
            return bool(ok)
        raise KeyError(kind)

    def _search(self, names: list[str], body: dict[str, Any]) -> HttpResponse:
        if not names:
            raise KeyError("index")
        docs = [
            (n, d)
            for n in names
            for d in self.indices[n]["docs"]
            if self._match(d, body.get("query", {"match_all": {}}))
        ]
        sort = body.get("sort") or [{"_id": "asc"}]

        def key_of(item: tuple[str, dict[str, Any]]) -> list[Any]:
            return [_val(item[1], next(iter(s))) for s in sort]

        # stable multi-key sort honouring asc/desc per key
        ordered = list(docs)
        for s in reversed(sort):
            f = next(iter(s))
            direction = s[f] if isinstance(s[f], str) else s[f].get("order", "asc")
            ordered.sort(key=lambda it, f=f: _val(it[1], f), reverse=direction == "desc")  # type: ignore[misc]
        after = body.get("search_after")
        if after is not None:
            ordered = [it for it in ordered if self._after(it, sort, after, key_of)]
        size = body.get("size", 10)
        hits = [
            {
                "_index": n,
                "_id": d["_id"],
                "_source": _project(
                    {k: v for k, v in d.items() if k != "_id"}, body.get("_source")
                ),
                "sort": key_of((n, d)),
            }
            for n, d in ordered[:size]
        ]
        out: dict[str, Any] = {
            "hits": {"total": {"value": len(docs), "relation": "eq"}, "hits": hits}
        }
        if "aggs" in body:
            out["aggregations"] = _aggs(body["aggs"], [d for _, d in docs])
        return HttpResponse(200, out)

    @staticmethod
    def _after(
        item: tuple[str, dict[str, Any]], sort: list[Any], after: list[Any], key_of: Any
    ) -> bool:
        k = key_of(item)
        for s, a, v in zip(sort, after, k, strict=True):
            f = next(iter(s))
            direction = s[f] if isinstance(s[f], str) else s[f].get("order", "asc")
            if v == a:
                continue
            return bool(v < a) if direction == "desc" else bool(v > a)
        return False


def _as_list(v: Any) -> list[Any]:
    return [] if v is None else (v if isinstance(v, list) else [v])


def _base(field: str) -> str:
    return field[: -len(".keyword")] if field.endswith(".keyword") else field


def _val(doc: dict[str, Any], f: str) -> Any:
    return doc["_id"] if f == "_id" else doc.get(_base(f))


def _project(src: dict[str, Any], spec: Any) -> dict[str, Any]:
    return {k: v for k, v in src.items() if k in spec} if isinstance(spec, list) else src


def _aggs(aggs: dict[str, Any], docs: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, agg in aggs.items():
        sub = agg.get("aggs", {})
        if "terms" in agg:
            f = _base(agg["terms"]["field"])
            groups: dict[Any, list[dict[str, Any]]] = {}
            for d in docs:
                groups.setdefault(d.get(f), []).append(d)
            buckets = [
                {"key": k, "doc_count": len(v), **(_aggs(sub, v) if sub else {})}
                for k, v in sorted(groups.items(), key=lambda kv: str(kv[0]))
            ]
            size = agg["terms"].get("size", 10)
            out[name] = {
                "sum_other_doc_count": max(0, len(buckets) - size),
                "buckets": buckets[:size],
            }
        else:
            ((fn, spec),) = agg.items()
            vals = [
                d[_base(spec["field"])] for d in docs if d.get(_base(spec["field"])) is not None
            ]
            out[name] = {"value": _metric(fn, vals)}
    return out


def _metric(fn: str, vals: list[Any]) -> Any:
    if fn == "value_count":
        return len(vals)
    if not vals:
        return None
    if fn == "sum":
        return sum(vals)
    if fn == "avg":
        return sum(vals) / len(vals)
    return min(vals) if fn == "min" else max(vals)


def dump(body: Any) -> str:
    return json.dumps(body, sort_keys=True)
