"""Draft a connector config from an OpenAPI 3 document.

Only GET operations become endpoints. POST operations that look like searches are listed as
candidates for a person to review and are not enabled. Every other write operation is
recorded in `skipped_write_operations`, which is the list for the egress deny rules. GET
operations whose names suggest a side effect ("mark as viewed", lock, assign) are held back
in `suspect_get_operations`. Nothing in the output can be used without a person setting
`side_effect_reviewed`, adding credentials and checking the field map.

    python -m ella_connector_rest_json.openapi spec.json > draft.yaml
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

WRITE_METHODS = ("post", "put", "patch", "delete")
SEARCH_HINT = re.compile(r"search|query|find|filter|lookup|list", re.IGNORECASE)
SIDE_EFFECT_HINT = re.compile(
    r"mark|viewed|read[-_ ]?receipt|lock|assign|claim|acknowledge|ack\b|export|download|open[-_ ]?case|touch",
    re.IGNORECASE,
)
_TYPES = {"integer": "integer", "number": "number", "boolean": "boolean", "string": "string"}
_SIZE_PARAMS = ("limit", "page_size", "pagesize", "size", "per_page", "perpage")
_NAME = re.compile(r"[^A-Za-z0-9_]+")


def _resolve(spec: dict[str, Any], node: Any, depth: int = 0) -> Any:
    while isinstance(node, dict) and "$ref" in node and depth < 10:
        ref = str(node["$ref"])
        if not ref.startswith("#/"):
            return {}
        cur: Any = spec
        for part in ref[2:].split("/"):
            cur = (
                cur.get(part.replace("~1", "/").replace("~0", "~"))
                if isinstance(cur, dict)
                else None
            )
        node, depth = cur, depth + 1
    return node if isinstance(node, dict) else {}


def _response_schema(spec: dict[str, Any], op: dict[str, Any]) -> dict[str, Any]:
    for code in ("200", "201", "default"):
        resp = _resolve(spec, op.get("responses", {}).get(code, {}))
        content = resp.get("content", {})
        for ctype, body in content.items():
            if "json" in ctype:
                schema: dict[str, Any] = _resolve(spec, _resolve(spec, body).get("schema", {}))
                return schema
    return {}


def _rows_and_item(spec: dict[str, Any], schema: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    if schema.get("type") == "array":
        return "@", _resolve(spec, schema.get("items", {}))
    props = _resolve(spec, schema).get("properties", {})
    for name, p in props.items():
        p = _resolve(spec, p)
        if p.get("type") == "array":
            return name, _resolve(spec, p.get("items", {}))
    return "@", schema


def _fields(spec: dict[str, Any], item: dict[str, Any]) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    for name, p in _resolve(spec, item).get("properties", {}).items():
        p = _resolve(spec, p)
        out[_NAME.sub("_", name)] = {"path": name, "type": _TYPES.get(str(p.get("type")), "string")}
    return out


def _params(
    spec: dict[str, Any], path_item: dict[str, Any], op: dict[str, Any]
) -> list[dict[str, Any]]:
    return [
        _resolve(spec, p) for p in [*path_item.get("parameters", []), *op.get("parameters", [])]
    ]


def _dataset_name(path: str) -> str:
    segs = [s for s in path.split("/") if s and not s.startswith("{")]
    return _NAME.sub("_", segs[-1] if segs else "root").strip("_").lower() or "root"


def _pagination(params: list[dict[str, Any]]) -> dict[str, Any]:
    names = {str(p.get("name", "")): p for p in params if p.get("in") == "query"}
    size = next((n for n in names if n.lower() in _SIZE_PARAMS), None)
    if "cursor" in names or "next_token" in names or "page_token" in names:
        cur = next(n for n in ("cursor", "next_token", "page_token") if n in names)
        return {
            "style": "cursor",
            "cursor_param": cur,
            "next_cursor_path": "next_cursor",
            "limit_param": size,
        }
    if "offset" in names:
        return {"style": "offset", "limit_param": size or "limit"}
    if "page" in names:
        return {"style": "page", "limit_param": size or "page_size"}
    return {"style": "none"}


def generate_draft(spec: dict[str, Any]) -> dict[str, Any]:
    servers = spec.get("servers") or [{}]
    url = str(servers[0].get("url", "")) or "https://CHANGE-ME.invalid"
    host = urlsplit(url).hostname or "CHANGE-ME.invalid"
    datasets: dict[str, dict[str, Any]] = {}
    candidates: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    suspect: list[dict[str, str]] = []
    notes: list[str] = []

    for path, item in sorted((spec.get("paths") or {}).items()):
        item = _resolve(spec, item)
        for method in WRITE_METHODS:
            op = item.get(method)
            if not isinstance(op, dict):
                continue
            ident = str(op.get("operationId", ""))
            entry = {"method": method.upper(), "path": path, "operation_id": ident}
            text = f"{path} {ident} {op.get('summary', '')}"
            if method == "post" and SEARCH_HINT.search(text) and not SIDE_EFFECT_HINT.search(text):
                candidates.append(
                    {
                        **entry,
                        "needs_human_review": True,
                        "enabled": False,
                        "reason": "name suggests a search; confirm it changes nothing and write a reason",
                    }
                )
            else:
                skipped.append(entry)
        op = item.get("get")
        if not isinstance(op, dict):
            continue
        ident = str(op.get("operationId", ""))
        if SIDE_EFFECT_HINT.search(f"{path} {ident} {op.get('summary', '')}"):
            suspect.append({"method": "GET", "path": path, "operation_id": ident})
            continue
        params = _params(spec, item, op)
        schema = _response_schema(spec, op)
        name = _dataset_name(path)
        ds = datasets.setdefault(name, {"key": "", "fields": {}})
        path_params = [p for p in params if p.get("in") == "path"]
        if not path_params:
            rows_path, row_item = _rows_and_item(spec, schema)
            ds["list"] = {
                "path": path,
                "rows_path": rows_path,
                "query": {
                    _NAME.sub("_", str(p["name"])): str(p["name"])
                    for p in params
                    if p.get("in") == "query"
                    and str(p["name"]).lower() not in (*_SIZE_PARAMS, "offset", "page", "cursor")
                    and _resolve(spec, p.get("schema", {})).get("type") in _TYPES
                },
                "pagination": _pagination(params),
                "side_effect_reviewed": False,
            }
            ds["fields"].update(_fields(spec, row_item))
        elif len(path_params) == 1 and path.endswith("{" + str(path_params[0]["name"]) + "}"):
            key_name = str(path_params[0]["name"])
            ds["get"] = {
                "path": path.replace("{" + key_name + "}", "{key}"),
                "side_effect_reviewed": False,
            }
            ds["fields"].update(
                {k: v for k, v in _fields(spec, schema).items() if k not in ds["fields"]}
            )
            ds.setdefault("key_hint", _NAME.sub("_", key_name))
        else:
            notes.append(f"GET {path}: more than one path parameter, not imported")

    for name in list(datasets):
        ds = datasets[name]
        hint = ds.pop("key_hint", None)
        if not ds["fields"] or not ("list" in ds or "get" in ds):
            notes.append(f"dataset {name}: no usable response schema, dropped")
            del datasets[name]
            continue
        fields = ds["fields"]
        ds["key"] = (
            hint
            if hint in fields
            else next(
                (
                    f
                    for f in fields
                    if f.lower() in {"id", f"{name}_id"} or f.lower().endswith("_id")
                ),
                next(iter(fields)),
            )
        )
        if "list" not in ds and "get" not in ds:
            del datasets[name]

    return {
        "draft_config": {
            "instance": "draft",
            "base_url": url,
            "allowed_hosts": [host],
            "auth": {"mode": "none"},
            "datasets": datasets,
        },
        "candidate_named_searches": candidates,
        "skipped_write_operations": skipped,
        "suspect_get_operations": suspect,
        "notes": [
            "side_effect_reviewed is false on every endpoint: a person must review each one",
            "auth is none: add a secret reference",
            *notes,
        ],
    }


def load_spec(path: str | Path) -> dict[str, Any]:
    text = Path(path).read_text(encoding="utf-8")
    data = json.loads(text) if str(path).endswith(".json") else yaml.safe_load(text)
    if not isinstance(data, dict) or not str(data.get("openapi", "")).startswith("3."):
        raise ValueError("not an OpenAPI 3 document")
    return data


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        sys.stderr.write("usage: python -m ella_connector_rest_json.openapi SPEC\n")
        return 2
    sys.stdout.write(yaml.safe_dump(generate_draft(load_spec(args[0])), sort_keys=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
