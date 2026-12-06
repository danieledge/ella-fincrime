"""dbt artefacts, read as data. Nothing is compiled or run.

Two inputs are understood: `manifest.json` (models, their SQL, descriptions, column
descriptions, tests) and `schema.yml` style files (models and columns with descriptions and
`accepted_values` tests). Only the fields used here are read, by name, with type checks; the
manifest layout changes between dbt versions and an unexpected shape loses that entry, not the
run. SQL comes from `compiled_code` when the manifest has it, otherwise from `raw_code` with the
Jinja reader in sqlfacts.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import yaml


@dataclass
class DbtModel:
    name: str
    path: str  # file the model came from, as dbt records it
    sql: str
    compiled: bool
    pointer: str  # where it sits in the artefact
    description: str = ""
    columns: dict[str, str] = field(default_factory=dict)  # column -> description
    depends_on: list[str] = field(default_factory=list)


@dataclass
class AcceptedValues:
    model: str
    column: str
    values: list[str]
    pointer: str


@dataclass
class DbtFacts:
    models: list[DbtModel] = field(default_factory=list)
    accepted: list[AcceptedValues] = field(default_factory=list)
    schema_version: str = ""


def _s(v: Any) -> str:
    return v if isinstance(v, str) else ""


def read_manifest(text: str) -> DbtFacts:
    try:
        doc = json.loads(text)
    except ValueError:
        return DbtFacts()
    out = DbtFacts(schema_version=_s((doc.get("metadata") or {}).get("dbt_schema_version")))
    nodes = doc.get("nodes")
    if not isinstance(nodes, dict):
        return out
    for key, n in nodes.items():
        if not isinstance(n, dict):
            continue
        rt = n.get("resource_type")
        if rt == "model":
            sql = _s(n.get("compiled_code")) or _s(n.get("raw_code"))
            cols = {
                str(c): _s((meta or {}).get("description"))
                for c, meta in (n.get("columns") or {}).items()
                if isinstance(meta, dict)
            }
            out.models.append(
                DbtModel(
                    _s(n.get("name")),
                    _s(n.get("original_file_path") or n.get("path")),
                    sql,
                    bool(n.get("compiled_code")),
                    f"/nodes/{key}",
                    _s(n.get("description")),
                    cols,
                    [str(d) for d in (n.get("depends_on") or {}).get("nodes", [])],
                )
            )
        elif rt == "test":
            meta = n.get("test_metadata") or {}
            if meta.get("name") == "accepted_values":
                kw = meta.get("kwargs") or {}
                vals = kw.get("values")
                model = _s(kw.get("model")) or ""
                attached = _s(n.get("attached_node"))
                name = attached.rsplit(".", 1)[-1] if attached else model
                if isinstance(vals, list) and _s(n.get("column_name")):
                    out.accepted.append(
                        AcceptedValues(
                            name, _s(n.get("column_name")), [str(v) for v in vals], f"/nodes/{key}"
                        )
                    )
    return out


def read_schema_yaml(text: str) -> DbtFacts | None:
    """A dbt `schema.yml` (models with columns). None when the file is some other YAML."""
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError:
        return None
    if not isinstance(doc, dict) or not isinstance(doc.get("models"), list):
        return None
    out = DbtFacts()
    for i, m in enumerate(doc["models"]):
        if not isinstance(m, dict) or not isinstance(m.get("name"), str):
            continue
        cols: dict[str, str] = {}
        for j, c in enumerate(m.get("columns") or []):
            if not isinstance(c, dict) or not isinstance(c.get("name"), str):
                continue
            cols[c["name"]] = _s(c.get("description"))
            for t in c.get("tests") or c.get("data_tests") or []:
                if isinstance(t, dict) and isinstance(t.get("accepted_values"), dict):
                    vals = t["accepted_values"].get("values")
                    if isinstance(vals, list):
                        out.accepted.append(
                            AcceptedValues(
                                m["name"],
                                c["name"],
                                [str(v) for v in vals],
                                f"/models/{i}/columns/{j}",
                            )
                        )
        out.models.append(
            DbtModel(m["name"], "", "", False, f"/models/{i}", _s(m.get("description")), cols)
        )
    return out
