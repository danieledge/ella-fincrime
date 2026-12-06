"""View spec schemas, completion, validation and degradation."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from ella_orchestration import VIEW_KINDS, degrade_to_table, validate_view_spec
from ella_orchestration import viewspec as vs
from ella_tools.query import (
    HandleMeta,
    HandleStore,
    PersistentTokenVault,
    infer_schema,
    synthetic_model,
)

MODEL = synthetic_model()
TX = [
    {
        "account_id": "ACC-0001",
        "counterparty_country": "GB",
        "ts_month": "2026-05",
        "total": 10.5,
        "n": 3,
    },
    {
        "account_id": "ACC-0001",
        "counterparty_country": "XA",
        "ts_month": "2026-06",
        "total": 99.0,
        "n": 1,
    },
]


@pytest.fixture
def store(tmp_path: Path) -> HandleStore:
    v = PersistentTokenVault(tmp_path / "t.sqlite")
    v.register("ACCT", ["ACC-0001"])
    return HandleStore(tmp_path / "h.sqlite", v)


def mk(
    store: HandleStore, ordinal: int, rows: list[dict[str, Any]], owner: str = "ann"
) -> HandleMeta:
    schema = infer_schema(rows, MODEL, "transactions", {"ts_month": "ts"})
    return store.create(
        owner=owner, run_id="r1", evidence_id=f"EV-00000{ordinal}", ordinal=ordinal, rows=rows,
        schema=schema, provenance={}, assumption=False,
    )  # fmt: skip


def proposals(h: str, e: str, one: str) -> dict[str, dict[str, Any]]:
    return {
        "table": {
            "kind": "table",
            "title": "T",
            "data": {"handle": h},
            "body": {
                "columns": [{"field": "account_id"}, {"field": "total", "format": "currency"}],
                "sort": {"field": "total", "direction": "desc"},
            },
        },
        "timeseries": {
            "kind": "timeseries",
            "title": "T",
            "data": {"handle": h},
            "body": {"x": "ts_month", "series": [{"field": "total"}]},
        },
        "sankey": {
            "kind": "sankey",
            "title": "T",
            "data": {"handle": h},
            "body": {"source": "account_id", "target": "counterparty_country", "value": "total"},
        },
        "distribution": {
            "kind": "distribution",
            "title": "T",
            "data": {"handle": h},
            "body": {"field": "total", "chart": "histogram", "bins": 10},
        },
        "comparison": {
            "kind": "comparison",
            "title": "T",
            "data": {"left": h, "right": one},
            "body": {"attributes": [{"field": "total"}], "flagDifferences": True},
        },
        "stat-tiles": {
            "kind": "stat-tiles",
            "title": "T",
            "body": {
                "tiles": [{"label": "Total", "handle": one, "field": "total", "format": "currency"}]
            },
        },
        "graph": {
            "kind": "graph",
            "title": "T",
            "data": {"nodes": h, "edges": e},
            "body": {"layout": "force", "edgeWeight": "total"},
        },
    }


def finish(
    store: HandleStore, prop: dict[str, Any], evidence: set[str]
) -> tuple[dict[str, Any], list[str]]:
    def lookup(h: str) -> HandleMeta | None:
        return store.meta(h)

    spec = vs.complete(
        copy.deepcopy(prop), run_id="r1", node="choose_views", engine="sql-warehouse",
        lookup=lookup, evidence_of=lambda h: (m.evidence_id if (m := store.meta(h)) else None), ordinal=0,
    )  # fmt: skip
    return spec, validate_view_spec(spec, lookup, evidence)


def test_every_catalogue_kind_has_a_schema_and_validates(store: HandleStore) -> None:
    h, e, one = mk(store, 0, TX), mk(store, 1, TX), mk(store, 2, [{"total": 5.0}])
    ev = {h.evidence_id, e.evidence_id, one.evidence_id}
    props = proposals(h.handle_id, e.handle_id, one.handle_id)
    assert set(props) == set(VIEW_KINDS)
    for kind, prop in props.items():
        spec, errs = finish(store, prop, ev)
        assert errs == [], (kind, errs)
        assert spec["specVersion"] == "1.0" and spec["id"].startswith("vs_")
        assert spec["a11y"]["summary"] and spec["provenance"]["runId"] == "r1"
        assert all(x.startswith("EV-") for x in spec["evidence"])
    files = {p.name for p in vs.schema_dir().glob("*.schema.json")}
    assert files >= {f"{k}.schema.json" for k in VIEW_KINDS} | {
        "envelope.schema.json",
        "common.schema.json",
    }


def test_completion_computes_server_fields_and_ignores_the_models(store: HandleStore) -> None:
    h = mk(store, 0, TX)
    prop = proposals(h.handle_id, "", "")["table"] | {
        "id": "vs_evil", "evidence": ["EV-fake"], "a11y": {"summary": "free text"},
        "provenance": {"runId": "someone-else"}, "specVersion": "9",
    }  # fmt: skip
    spec, errs = finish(store, prop, {h.evidence_id})
    assert errs == [] and spec["id"] != "vs_evil" and spec["specVersion"] == "1.0"
    assert spec["evidence"] == [h.evidence_id] and spec["provenance"]["runId"] == "r1"
    assert spec["data"]["rowCount"] == 2 and "free text" not in spec["a11y"]["summary"]


@pytest.mark.parametrize(
    "mutate,fragment",
    [
        (lambda s: s.update(kind="carousel"), "not in the catalogue"),
        (lambda s: s["body"].update(columns=[]), "columns"),
        (lambda s: s["body"].update(html="<b>x</b>"), "html"),
        (lambda s: s.update(title="<script>alert(1)</script>"), "title"),
        (lambda s: s.update(caption="see <a href=x>this</a>"), "caption"),
        (lambda s: s.update(extra="x"), "extra"),
        (lambda s: s["data"].update(handle="not-a-handle"), "handle"),
        (lambda s: s["data"].update(handle="h_zzzz9999"), "does not exist"),
        (lambda s: s["body"]["columns"].append({"field": "no_such_column"}), "not a column"),
        (lambda s: s["body"]["columns"].append({"field": "Robert'); DROP"}), "field"),
        (lambda s: s["body"].update(pageSize=100000), "pageSize"),
        (lambda s: s.update(evidence=["EV-notinrun1"]), "not part of this run"),
    ],
)
def test_invalid_specs_are_caught(store: HandleStore, mutate: Any, fragment: str) -> None:
    h = mk(store, 0, TX)
    spec, errs = finish(store, proposals(h.handle_id, "", "")["table"], {h.evidence_id})
    assert errs == []
    mutate(spec)
    errs = validate_view_spec(spec, store.meta, {h.evidence_id})
    assert errs and any(fragment in e for e in errs), errs


def test_a_spec_cannot_carry_data_or_reference_someone_elses_handle(store: HandleStore) -> None:
    h = mk(store, 0, TX)
    spec, _ = finish(store, proposals(h.handle_id, "", "")["table"], {h.evidence_id})
    spec["data"]["rows"] = [{"a": 1}]
    assert any("rows" in e for e in vs.schema_errors(spec))
    # lookups are the caller's job: a handle the caller may not see looks missing
    assert validate_view_spec(
        spec | {"data": {"handle": h.handle_id}}, lambda _h: None, {h.evidence_id}
    )


def test_degrade_to_table_is_itself_valid(store: HandleStore) -> None:
    h = mk(store, 0, TX)
    t = degrade_to_table(h, run_id="r1", notice="The chart was not valid.", ordinal=0)
    assert t["kind"] == "table" and t["notice"] and t["evidence"] == [h.evidence_id]
    assert validate_view_spec(t, store.meta, {h.evidence_id}) == []


def test_schemas_are_closed_json_documents() -> None:
    for f in vs.schema_dir().glob("*.schema.json"):
        doc = json.loads(f.read_text())
        assert doc["$schema"].endswith("2020-12/schema") and doc["$id"].endswith(f.name)
        if f.name not in ("envelope.schema.json", "common.schema.json"):
            assert doc["unevaluatedProperties"] is False
    assert (vs.schema_dir() / "README.md").read_text().count("run_started")
