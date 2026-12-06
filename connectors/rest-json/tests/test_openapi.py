from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from ella_connector_rest_json import ConfigRefused, RestJsonConfig, generate_draft
from ella_connector_rest_json.openapi import load_spec, main

SPEC: dict[str, Any] = {
    "openapi": "3.0.3",
    "info": {"title": "Alert feed", "version": "1"},
    "servers": [{"url": "https://tm.example.test/api/v2"}],
    "paths": {
        "/alerts": {
            "get": {
                "operationId": "listAlerts",
                "parameters": [
                    {"name": "customer", "in": "query", "schema": {"type": "string"}},
                    {"name": "limit", "in": "query", "schema": {"type": "integer"}},
                    {"name": "offset", "in": "query", "schema": {"type": "integer"}},
                ],
                "responses": {
                    "200": {
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "items": {
                                            "type": "array",
                                            "items": {"$ref": "#/components/schemas/Alert"},
                                        }
                                    },
                                }
                            }
                        }
                    }
                },
            },
            "post": {"operationId": "createAlert", "summary": "Create an alert"},
        },
        "/alerts/{id}": {
            "get": {
                "operationId": "getAlert",
                "parameters": [{"name": "id", "in": "path", "required": True}],
                "responses": {
                    "200": {
                        "content": {
                            "application/json": {"schema": {"$ref": "#/components/schemas/Alert"}}
                        }
                    }
                },
            },
            "put": {"operationId": "replaceAlert"},
            "patch": {"operationId": "patchAlert"},
            "delete": {"operationId": "deleteAlert"},
        },
        "/alerts/search": {"post": {"operationId": "searchAlerts", "summary": "Search alerts"}},
        "/alerts/{id}/viewed": {
            "get": {"operationId": "markViewed", "parameters": [{"name": "id", "in": "path"}]}
        },
        "/alerts/{id}/close": {"post": {"operationId": "closeAlert"}},
    },
    "components": {
        "schemas": {
            "Alert": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "customer": {"type": "string"},
                    "amount": {"type": "number"},
                },
            }
        }
    },
}


def test_only_get_operations_become_endpoints() -> None:
    out = generate_draft(SPEC)
    cfg = out["draft_config"]
    assert cfg["base_url"] == "https://tm.example.test/api/v2"
    assert cfg["allowed_hosts"] == ["tm.example.test"]
    ds = cfg["datasets"]["alerts"]
    assert ds["list"]["path"] == "/alerts" and ds["list"]["rows_path"] == "items"
    assert ds["list"]["query"] == {"customer": "customer"}
    assert ds["list"]["pagination"]["style"] == "offset"
    assert ds["get"]["path"] == "/alerts/{key}"
    assert ds["key"] == "id" and ds["fields"]["amount"]["type"] == "number"
    assert not ds["list"]["side_effect_reviewed"] and not ds["get"]["side_effect_reviewed"]
    text = json.dumps(cfg)
    for banned in ("close", "/viewed", "POST", "PUT", "DELETE", "PATCH", "search"):
        assert banned not in text


def test_writes_are_skipped_searches_are_candidates_and_side_effect_gets_are_held() -> None:
    out = generate_draft(SPEC)
    skipped = {(s["method"], s["path"]) for s in out["skipped_write_operations"]}
    assert skipped == {
        ("POST", "/alerts"),
        ("PUT", "/alerts/{id}"),
        ("PATCH", "/alerts/{id}"),
        ("DELETE", "/alerts/{id}"),
        ("POST", "/alerts/{id}/close"),
    }
    (cand,) = out["candidate_named_searches"]
    assert cand["path"] == "/alerts/search" and cand["needs_human_review"] and not cand["enabled"]
    assert [s["path"] for s in out["suspect_get_operations"]] == ["/alerts/{id}/viewed"]


def test_draft_becomes_a_valid_config_once_a_person_reviews_it() -> None:
    cfg = generate_draft(SPEC)["draft_config"]
    with pytest.raises(ConfigRefused):
        from ella_connector_rest_json import create_connector
        from ella_domain import MemoryAudit

        create_connector(cfg, audit=MemoryAudit())  # unreviewed: refused
    for ep in ("list", "get"):
        cfg["datasets"]["alerts"][ep]["side_effect_reviewed"] = True
    assert RestJsonConfig.model_validate(cfg).datasets["alerts"].key == "id"


def test_a_write_heavy_spec_yields_no_endpoints() -> None:
    spec = {
        "openapi": "3.1.0",
        "paths": {
            "/cases": {"post": {"operationId": "createCase"}, "put": {}},
            "/cases/{id}": {"patch": {}, "delete": {}},
            "/cases/{id}/assign": {"post": {"operationId": "assign"}},
            "/cases/{id}/escalate": {"post": {"operationId": "escalate"}},
            "/cases/find": {"post": {"operationId": "findCases"}},
        },
    }
    out = generate_draft(spec)
    assert out["draft_config"]["datasets"] == {}
    methods = sorted(s["method"] for s in out["skipped_write_operations"])
    assert methods == ["DELETE", "PATCH", "POST", "POST", "POST", "PUT"]
    assert [c["path"] for c in out["candidate_named_searches"]] == ["/cases/find"]


def test_cli_reads_json_and_yaml(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    j, y = tmp_path / "s.json", tmp_path / "s.yaml"
    j.write_text(json.dumps(SPEC), encoding="utf-8")
    y.write_text(yaml.safe_dump(SPEC), encoding="utf-8")
    for p in (j, y):
        assert main([str(p)]) == 0
        out = yaml.safe_load(capsys.readouterr().out)
        assert "alerts" in out["draft_config"]["datasets"]
    assert main([]) == 2
    bad = tmp_path / "x.json"
    bad.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="OpenAPI 3"):
        load_spec(bad)
