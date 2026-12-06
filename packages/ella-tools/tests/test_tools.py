from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest
from ella_connector_sdk import (
    AggregateRequest,
    ConnectorResult,
    DatasetDescription,
    GetRequest,
    Manifest,
    ReadOnlyViolation,
    SearchRequest,
)
from ella_domain import MemoryAudit
from ella_tools import Budget, SqliteEvidenceLedger, ToolRuntime, ToolSpec
from pydantic import BaseModel

MANIFEST = Manifest.model_validate(
    {
        "id": "fake",
        "version": "1",
        "connector_class": "sql",
        "protocol": "sqlite",
        "capabilities": {"verbs": ["search"]},
        "limits": {"max_rows": 1000, "timeout_s": 1, "max_bytes": 5000},
        "classification": "synthetic",
    }
)


class FakeConnector:
    manifest = MANIFEST

    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows
        self.fail: Exception | None = None
        self.calls = 0

    def describe(self, dataset: str) -> DatasetDescription:
        raise NotImplementedError

    def search(self, request: SearchRequest) -> ConnectorResult:
        self.calls += 1
        if self.fail:
            raise self.fail
        return ConnectorResult(rows=list(self.rows), fingerprint="fp")

    def get(self, request: GetRequest) -> ConnectorResult:
        raise NotImplementedError

    def aggregate(self, request: AggregateRequest) -> ConnectorResult:
        raise NotImplementedError

    def dispose(self) -> None: ...


class Args(BaseModel):
    q: str


def make(
    rows: list[dict[str, Any]],
    tmp_path: Path,
    budget: Budget | None = None,
    allow: set[str] | None = None,
):  # type: ignore[no-untyped-def]
    conn = FakeConnector(rows)
    spec = ToolSpec("find", "search", conn, Args, lambda a: SearchRequest(dataset="d"))
    other = ToolSpec("other", "search", conn, Args, lambda a: SearchRequest(dataset="d"))
    ledger = SqliteEvidenceLedger(tmp_path / "ev.sqlite")
    audit = MemoryAudit()
    rt = ToolRuntime(
        [spec, other],
        allow=allow if allow is not None else {"find"},
        ledger=ledger,
        audit=audit,
        budget=budget or Budget(),
    )
    return rt, conn, ledger, audit


def test_ok_result_has_handle_summary_and_evidence(tmp_path: Path) -> None:
    rows = [{"a": i, "name": f"n{i}"} for i in range(20)]
    rt, _, ledger, audit = make(rows, tmp_path)
    r = rt.call("run1", "find", {"q": "x"}, purpose="because")
    assert r.status == "ok" and r.evidence_id and r.handle and r.handle.startswith("H-")
    assert r.summary["row_count"] == 20 and len(r.summary["sample"]) == 5  # compact, not the rows
    assert r.summary["stats"]["a"] == {"min": 0, "max": 19, "sum": 190}
    item = ledger.get(r.evidence_id)
    assert item and item.run_id == "run1" and item.row_count == 20
    assert ledger.snapshot(r.evidence_id) == rows
    assert audit.kinds() == ["tool.call"]


def test_empty_result_is_still_evidence(tmp_path: Path) -> None:
    rt, _, ledger, _ = make([], tmp_path)
    r = rt.call("run1", "find", {"q": "x"})
    assert r.status == "empty" and r.evidence_id and ledger.get(r.evidence_id)


def test_allow_list_blocks_unlisted_and_unknown_tools_and_logs(tmp_path: Path) -> None:
    rt, conn, _, audit = make([{"a": 1}], tmp_path)
    assert rt.call("r", "other", {"q": "x"}).status == "denied"
    assert rt.call("r", "drop_everything", {}).error_code == "DENIED_POLICY"
    assert conn.calls == 0 and audit.kinds() == ["tool.denied", "tool.denied"]


def test_invalid_args_are_refused_before_the_connector(tmp_path: Path) -> None:
    rt, conn, _, _ = make([{"a": 1}], tmp_path)
    assert rt.call("r", "find", {"q": 1, "extra": True}).error_code == "INVALID_ARGS"
    assert conn.calls == 0


def test_result_size_budget_truncates_and_says_so(tmp_path: Path) -> None:
    rows = [{"a": i, "pad": "x" * 100} for i in range(100)]
    rt, _, ledger, _ = make(rows, tmp_path, Budget(max_result_bytes=2000))
    r = rt.call("r", "find", {"q": "x"})
    assert r.status == "partial" and r.truncated
    assert 0 < r.summary["row_count"] < 100
    assert ledger.snapshot(r.evidence_id) == rows[: r.summary["row_count"]]  # type: ignore[arg-type]


def test_call_budget(tmp_path: Path) -> None:
    rt, _, _, _ = make([{"a": 1}], tmp_path, Budget(max_calls=2))
    assert rt.call("r", "find", {"q": "1"}).status == "ok"
    assert rt.call("r", "find", {"q": "2"}).status == "ok"
    assert rt.call("r", "find", {"q": "3"}).error_code == "BUDGET_EXCEEDED"


def test_read_only_violation_from_connector_is_denied_not_retried(tmp_path: Path) -> None:
    rt, conn, _, audit = make([{"a": 1}], tmp_path)
    conn.fail = ReadOnlyViolation("nope")
    r = rt.call("r", "find", {"q": "x"})
    assert r.status == "denied" and r.error_code == "DENIED_READONLY" and r.evidence_id is None
    assert conn.calls == 1 and audit.kinds() == ["tool.denied"]


def test_same_call_same_evidence_id_and_repeat_is_idempotent(tmp_path: Path) -> None:
    rt, _, ledger, _ = make([{"a": 1}], tmp_path)
    a = rt.call("r", "find", {"q": "x"})
    b = rt.call("r", "find", {"q": "x"})
    assert a.evidence_id == b.evidence_id
    assert rt.call("other-run", "find", {"q": "x"}).evidence_id != a.evidence_id
    assert ledger.verify(a.evidence_id)  # type: ignore[arg-type]


def test_ledger_rows_are_immutable_and_tampering_is_detected(tmp_path: Path) -> None:
    rt, _, ledger, _ = make([{"a": 1}], tmp_path)
    eid = rt.call("r", "find", {"q": "x"}).evidence_id
    assert eid
    db = sqlite3.connect(tmp_path / "ev.sqlite", isolation_level=None)
    with pytest.raises(sqlite3.DatabaseError, match="immutable"):
        db.execute("UPDATE evidence SET snapshot='[]'")
    with pytest.raises(sqlite3.DatabaseError, match="immutable"):
        db.execute("DELETE FROM evidence")
    db.execute("DROP TRIGGER evidence_no_update")
    db.execute("UPDATE evidence SET snapshot='[{\"a\":2}]'")
    assert not ledger.verify(eid)


def test_replay_mode_serves_the_stored_snapshot_without_the_connector(tmp_path: Path) -> None:
    rt, conn, ledger, _ = make([{"a": 1}], tmp_path)
    first = rt.call("r", "find", {"q": "x"})
    spec = ToolSpec("find", "search", conn, Args, lambda a: SearchRequest(dataset="d"))
    replay = ToolRuntime([spec], allow={"find"}, ledger=ledger, audit=MemoryAudit(), replay=True)
    conn.fail = RuntimeError("source must not be touched")
    again = replay.call("r", "find", {"q": "x"})
    assert again.evidence_id == first.evidence_id and again.summary == first.summary
    assert replay.call("r", "find", {"q": "never-called"}).error_code == "NO_SNAPSHOT"


def test_budget_is_per_invocation_not_per_run_id(tmp_path: Path) -> None:
    rt, _, _, _ = make([{"a": 1}], tmp_path, Budget(max_calls=2))
    for _ in range(3):  # a replay or a retry of the same run id is not starved
        with rt.invocation("r"):
            assert rt.call("r", "find", {"q": "1"}).status == "ok"
            assert rt.call("r", "find", {"q": "2"}).status == "ok"
            assert rt.call("r", "find", {"q": "3"}).error_code == "BUDGET_EXCEEDED"


def test_budget_is_dropped_when_the_invocation_fails(tmp_path: Path) -> None:
    rt, _, _, _ = make([{"a": 1}], tmp_path, Budget(max_calls=1))
    with pytest.raises(RuntimeError), rt.invocation("r"):
        assert rt.call("r", "find", {"q": "1"}).status == "ok"
        raise RuntimeError("run failed")
    with rt.invocation("r"):
        assert rt.call("r", "find", {"q": "2"}).status == "ok"


def test_invocations_do_not_share_a_counter(tmp_path: Path) -> None:
    rt, _, _, _ = make([{"a": 1}], tmp_path, Budget(max_calls=1))
    with rt.invocation("r"):
        assert rt.call("r", "find", {"q": "1"}).status == "ok"
        with rt.invocation("r"):  # a nested or concurrent invocation has its own budget
            assert rt.call("r", "find", {"q": "2"}).status == "ok"
        assert rt.call("r", "find", {"q": "3"}).error_code == "BUDGET_EXCEEDED"
