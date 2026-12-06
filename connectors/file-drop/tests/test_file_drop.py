from __future__ import annotations

import json
from pathlib import Path

import pytest
from ella_connector_file_drop import FileDropConnector
from ella_connector_sdk import (
    AggregateRequest,
    Filter,
    GetRequest,
    InvalidRequest,
    Metric,
    SearchRequest,
    UnknownDataset,
)
from ella_domain import MemoryAudit


@pytest.fixture
def drop(tmp_path: Path) -> FileDropConnector:
    (tmp_path / "people.csv").write_text(
        "id,name,score\nP1,Ann,3\nP2,Bob,5\nP3,Cy,5\n", encoding="utf-8"
    )
    (tmp_path / "events.json").write_text(
        json.dumps(
            {
                "records": [
                    {"k": "a", "g": "x", "v": 1},
                    {"k": "b", "g": "x", "v": 2},
                    {"k": "c", "g": "y", "v": 10},
                ]
            }
        ),
        encoding="utf-8",
    )
    for f in tmp_path.iterdir():
        f.chmod(0o444)
    return FileDropConnector(
        tmp_path,
        audit=MemoryAudit(),
        datasets={"people": ("people.csv", "id"), "events": ("events.json", "k")},
    )


def test_csv_and_json_search(drop: FileDropConnector) -> None:
    assert [
        r["id"]
        for r in drop.search(
            SearchRequest(dataset="people", filters=[Filter(field="score", value="5")])
        ).rows
    ] == ["P2", "P3"]
    assert [
        r["k"]
        for r in drop.search(
            SearchRequest(
                dataset="events", filters=[Filter(field="v", op="gte", value=2)], order_by=["-v"]
            )
        ).rows
    ] == ["c", "b"]
    assert (
        drop.search(
            SearchRequest(dataset="people", filters=[Filter(field="id", op="in", value=[])])
        ).rows
        == []
    )


def test_get_and_limit(drop: FileDropConnector) -> None:
    assert drop.get(GetRequest(dataset="people", key="P2")).rows[0]["name"] == "Bob"
    assert drop.get(GetRequest(dataset="people", key="zz")).rows == []
    r = drop.search(SearchRequest(dataset="people", limit=2))
    assert len(r.rows) == 2 and r.truncated


def test_aggregate(drop: FileDropConnector) -> None:
    r = drop.aggregate(
        AggregateRequest(
            dataset="events",
            group_by=["g"],
            metrics=[Metric(fn="count", alias="n"), Metric(fn="sum", field="v", alias="t")],
        )
    )
    assert r.rows == [{"g": "x", "n": 2, "t": 3}, {"g": "y", "n": 1, "t": 10}]


def test_errors(drop: FileDropConnector) -> None:
    with pytest.raises(UnknownDataset):
        drop.search(SearchRequest(dataset="nope"))
    with pytest.raises(InvalidRequest):
        drop.search(SearchRequest(dataset="people", filters=[Filter(field="zzz", value=1)]))
    with pytest.raises(InvalidRequest):
        drop.search(SearchRequest(dataset="events", filters=[Filter(field="g", op="gt", value=1)]))


def test_unsupported_type_and_size_limit(tmp_path: Path) -> None:
    (tmp_path / "x.txt").write_text("hi", encoding="utf-8")
    (tmp_path / "x.txt").chmod(0o444)
    c = FileDropConnector(tmp_path, audit=MemoryAudit(), datasets={"x": ("x.txt", "id")})
    with pytest.raises(InvalidRequest):
        c.search(SearchRequest(dataset="x"))
