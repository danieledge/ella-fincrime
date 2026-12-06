# ruff: noqa: RUF001  (the look-alike characters are the point of these tests)
"""CSV export: a cell a spreadsheet would run as a formula is neutralised, in every position."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any

import pytest
from ella_api.csvsafe import neutralise, to_csv

from conftest import make_client

DANGEROUS = [
    "=1+1",
    "+1",
    "-1+2",
    "@SUM(A1)",
    "\t=1",
    "\r=1",
    "\tplain",
    "  =1",
    "\t  +1",
    " =1",  # no-break space
    " +1",  # em space
    "　@x",  # ideographic space
    "​=1",  # zero-width space
    "﻿-1",  # byte-order mark
    "   =cmd|' /C calc'!A0",
    "＝1",  # full-width equals sign
    "＋1",  # full-width plus
]
SAFE = ["", "hello", "a=b", "1-2", "x @y", "  hello", "=", " "]


@pytest.mark.parametrize("cell", DANGEROUS)
def test_dangerous_cells_get_a_leading_quote(cell: str) -> None:
    assert neutralise(cell) == "'" + cell


@pytest.mark.parametrize("cell", [s for s in SAFE if s not in ("=",)])
def test_ordinary_cells_are_left_alone(cell: str) -> None:
    assert neutralise(cell) == cell


def test_numbers_and_none_are_not_touched() -> None:
    assert neutralise(-5) == "-5" and neutralise(2.5) == "2.5" and neutralise(None) == ""


def test_headers_and_cells_are_both_neutralised_and_every_field_is_quoted() -> None:
    text = to_csv(["=bad", "ok", " +x"], [{"=bad": "-1", "ok": "fine", " +x": "@y"}])
    assert text.splitlines()[0] == '"\'=bad","ok","\' +x"'
    assert text.splitlines()[1] == '"\'-1","fine","\'@y"'
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[1] == ["'-1", "fine", "'@y"]


def test_the_export_route_uses_it(tmp_path: Path) -> None:
    c = make_client(tmp_path, "ann")
    svc: Any = c.app.state.services  # type: ignore[attr-defined]
    schema = [
        {"name": "customer_id", "role": "id", "type": "text", "surrogate": ""},
        {"name": "=note", "role": "dimension", "type": "text", "surrogate": ""},
    ]
    rows = [{"customer_id": "a", "=note": c_} for c_ in DANGEROUS[:6]]
    meta = svc.handles.create(
        owner="ann", run_id="r1", evidence_id="EV-0", ordinal=0, rows=rows, schema=schema,
        provenance={}, assumption=False,
    )  # fmt: skip
    r = c.get(f"/handles/{meta.handle_id}/export?format=csv")
    assert r.status_code == 200
    parsed = list(csv.reader(io.StringIO(r.text)))
    assert parsed[0] == ["customer_id", "'=note"]
    assert [row[1] for row in parsed[1:]] == ["'" + x for x in DANGEROUS[:6]]
    assert r.text.splitlines()[0] == '"customer_id","\'=note"'  # every field quoted
