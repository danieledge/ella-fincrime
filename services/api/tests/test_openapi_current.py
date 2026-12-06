"""The committed OpenAPI document, which the web client's types are generated from, is current."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SPEC = ROOT / "web" / "packages" / "api-client" / "openapi.json"


def _exporter():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(
        "export_openapi", ROOT / "scripts" / "export_openapi.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["export_openapi"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_committed_openapi_matches_the_app() -> None:
    if not SPEC.exists():
        pytest.skip("web client not present")
    assert SPEC.read_text(encoding="utf-8") == _exporter().build(), (
        "web/packages/api-client/openapi.json is stale: run scripts/gen_api_client.sh"
    )


def test_document_names_every_stream_event_and_the_new_routes() -> None:
    import json

    doc = json.loads(_exporter().build())
    schemas = doc["components"]["schemas"]
    for name in (
        "EvRunStarted",
        "EvAmbiguity",
        "EvInterrupt",
        "EvRunFinished",
        "EvError",
        "StreamEvent",
    ):
        assert name in schemas
    for path in ("/status", "/mapping", "/evidence/{evidence_id}", "/triage/{alert_id}/workspace",
                 "/handles/{handle_id}/neighbours"):  # fmt: skip
        assert path in doc["paths"]
