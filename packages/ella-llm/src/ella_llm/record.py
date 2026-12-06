"""The run record for runs on a real model, and replay from it.

A real model is not deterministic, so re-running the graph cannot reproduce a stored answer
(docs/adr/0004). The record therefore keeps what is needed to show the run again without
calling the model:

  per model call   the exact messages as sent (already tokenised), tools and schema, the
                   parameters, the deployment and route decision with its reason, the
                   model alias and the model the provider says it ran, finish reason,
                   usage and cost, the raw output, and a hash of the request
  per run          the tool results the run used (tokenised summaries and evidence ids with
                   the digests of their snapshots), the policy version, the total cost

Versions: a record is immutable. `rerun` calls the live model again and stores the result as
version n+1 with `parent_version` set; version n stays and stays replayable.

Replay (`ReplayChatModel`) is a `ChatModelPort` that serves the stored outputs in order. The
graph's deterministic nodes run again over the stored evidence, and each model request they
build is hashed and compared with the stored one. A difference means the code or the evidence
changed since the run, and replay stops with `ReplayMismatch` instead of returning an answer
that did not come from that request.

The record holds tokenised text only. The prompt scanner has already passed what is stored
here, and the store has no key, header or credential field.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ella_domain import canonical_json, sha256_hex

from .errors import ReplayMismatch
from .port import ChatMessage, ChatModelPort, ChatRequest, ChatResponse, ToolCall, ToolDef
from .routing import RouteDecision

RECORD_VERSION = "runrecord/v1"


def request_view(req: ChatRequest) -> dict[str, Any]:
    """What was sent, as plain data. Routing context (run id, label, cancel token) is excluded."""
    return {
        "messages": [
            {
                "role": m.role,
                "content": m.content,
                "tool_calls": [{"id": c.id, "name": c.name, "arguments": c.arguments} for c in m.tool_calls],
                "tool_call_id": m.tool_call_id,
            }
            for m in req.messages
        ],
        "tools": [{"name": t.name, "description": t.description, "parameters": t.parameters} for t in req.tools],
        "tool_choice": req.tool_choice,
        "json_schema": req.json_schema,
        "params": {
            "temperature": req.temperature, "seed": req.seed, "max_tokens": req.max_tokens,
            "response_format": req.response_format, "prompt_version": req.prompt_version,
        },
    }  # fmt: skip


def request_hash(req: ChatRequest) -> str:
    return sha256_hex(canonical_json(request_view(req)))


def request_from_view(view: dict[str, Any]) -> ChatRequest:
    p = view["params"]
    return ChatRequest(
        messages=tuple(
            ChatMessage(
                m["role"], m["content"],
                tuple(ToolCall(c["id"], c["name"], c["arguments"]) for c in m.get("tool_calls", [])),
                m.get("tool_call_id", ""),
            )
            for m in view["messages"]
        ),
        tools=tuple(ToolDef(t["name"], t["description"], t["parameters"]) for t in view["tools"]),
        tool_choice=view["tool_choice"], json_schema=view["json_schema"],
        temperature=p["temperature"], seed=p["seed"], max_tokens=p["max_tokens"],
        response_format=p["response_format"], prompt_version=p["prompt_version"],
    )  # fmt: skip


@dataclass
class RecordedCall:
    seq: int
    task: str
    request: dict[str, Any]
    request_sha256: str
    response: dict[str, Any]
    deployment_id: str
    model_alias: str
    provider_model: str
    route: dict[str, Any]
    usage: dict[str, int]
    cost_usd: float | None
    latency_ms: int
    flags: list[str] = field(default_factory=list)


@dataclass
class RunRecord:
    run_id: str
    version: int
    kind: str  # triage | ask
    parent_version: int | None = None
    calls: list[RecordedCall] = field(default_factory=list)
    tool_results: list[dict[str, Any]] = field(default_factory=list)
    policy_version: str = ""
    record_version: str = RECORD_VERSION
    note: str = ""
    # The free-text policy in force for the run: gate status (policy, pipeline, measured recall)
    # and the notices the run produced. See ella_vault.freetext. Empty on records made before it.
    free_text: dict[str, Any] = field(default_factory=dict)

    @property
    def total_cost_usd(self) -> float:
        return round(sum(c.cost_usd or 0.0 for c in self.calls), 8)

    def to_dict(self) -> dict[str, Any]:
        from dataclasses import asdict

        d = asdict(self)
        d["total_cost_usd"] = self.total_cost_usd
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> RunRecord:
        d = dict(d)
        d.pop("total_cost_usd", None)
        d["calls"] = [RecordedCall(**c) for c in d["calls"]]
        return cls(**d)


class RunRecorder:
    """Collects the calls of one run. Thread-safe; the graphs call it from one thread."""

    def __init__(
        self, run_id: str, kind: str, *, version: int = 1, parent_version: int | None = None
    ) -> None:
        self._lock = threading.Lock()
        self.record = RunRecord(run_id, version, kind, parent_version)

    def add_call(
        self,
        req: ChatRequest,
        resp: ChatResponse,
        *,
        deployment_id: str = "",
        route: RouteDecision | None = None,
        flags: list[str] | None = None,
    ) -> None:
        with self._lock:
            self.record.calls.append(
                RecordedCall(
                    seq=len(self.record.calls) + 1,
                    task=req.task,
                    request=request_view(req),
                    request_sha256=request_hash(req),
                    response={
                        "content": resp.content,
                        "tool_calls": [
                            {"id": c.id, "name": c.name, "arguments": c.arguments, "valid": c.valid}
                            for c in resp.tool_calls
                        ],
                        "finish_reason": resp.finish_reason,
                        "provider_request_id": resp.provider_request_id,
                    },
                    deployment_id=deployment_id,
                    model_alias=resp.model_id,
                    provider_model=resp.provider_model,
                    route=_route(route),
                    usage=dict(resp.usage),
                    cost_usd=resp.cost_usd,
                    latency_ms=resp.latency_ms,
                    flags=flags or [],
                )
            )
            if route:
                self.record.policy_version = route.policy_version

    def set_free_text(self, report: dict[str, Any]) -> None:
        """Store the run's `free_text` report (`status` and `notices`)."""
        with self._lock:
            self.record.free_text = dict(report)

    def add_tool_result(self, tool: str, args: dict[str, Any], result: dict[str, Any], evidence_id: str = "",
                        snapshot_sha256: str = "") -> None:  # fmt: skip
        with self._lock:
            self.record.tool_results.append(
                {"tool": tool, "args": args, "result": result, "evidence_id": evidence_id,
                 "snapshot_sha256": snapshot_sha256}
            )  # fmt: skip


def _route(r: RouteDecision | None) -> dict[str, Any]:
    if r is None:
        return {}
    return {"allowed": r.allowed, "reason": r.reason, "policy_version": r.policy_version,
            "tier": r.tier, "label": r.label}  # fmt: skip


class RecordingChatModel:
    """Wraps any model and records every call. Use `GuardedChatModel` when routing and scanning
    are wanted too; this is for the fake model and for tests."""

    def __init__(self, inner: ChatModelPort, recorder: RunRecorder) -> None:
        self._inner, self._rec = inner, recorder

    @property
    def model_id(self) -> str:
        return self._inner.model_id

    def complete(self, request: ChatRequest) -> ChatResponse:
        resp = self._inner.complete(request)
        self._rec.add_call(request, resp)
        return resp


class ReplayChatModel:
    """Serves a stored record's outputs in order. Never calls a model."""

    def __init__(self, record: RunRecord, free_text_status: dict[str, Any] | None = None) -> None:
        self._rec = record
        self._ft_now = free_text_status
        self._i = 0
        self.model_id = record.calls[0].model_alias if record.calls else "replay"

    def complete(self, request: ChatRequest) -> ChatResponse:
        if self._i >= len(self._rec.calls):
            raise ReplayMismatch("the run made more model calls than were recorded")
        call = self._rec.calls[self._i]
        if request_hash(request) != call.request_sha256:
            if self._free_text_changed():
                raise ReplayMismatch(
                    f"model request {self._i + 1} differs from the recorded one: the free-text "
                    "pipeline or its qualification is not the one the run used"
                )
            raise ReplayMismatch(
                f"model request {self._i + 1} differs from the recorded one: the code, the prompt "
                "version or the stored evidence changed since this run"
            )
        self._i += 1
        r = call.response
        return ChatResponse(
            content=r["content"], model_id=call.model_alias, usage=dict(call.usage),
            tool_calls=tuple(ToolCall(c["id"], c["name"], c["arguments"], c.get("valid", True)) for c in r["tool_calls"]),
            finish_reason=r["finish_reason"], provider_model=call.provider_model,
            provider_request_id=r["provider_request_id"], latency_ms=0, cost_usd=0.0,
        )  # fmt: skip

    def _free_text_changed(self) -> bool:
        then = (self._rec.free_text or {}).get("status") or {}
        now = self._ft_now
        if not then or now is None:
            return False
        return (then.get("pipeline"), then.get("qualified")) != (
            now.get("pipeline"),
            now.get("qualified"),
        )

    def finished(self) -> bool:
        """True when every recorded call was served. A shorter replay is also a mismatch."""
        return self._i == len(self._rec.calls)


_SCHEMA = """
CREATE TABLE IF NOT EXISTS run_records (
    run_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    parent_version INTEGER,
    kind TEXT NOT NULL,
    created_at TEXT NOT NULL,
    body TEXT NOT NULL,
    body_sha256 TEXT NOT NULL,
    PRIMARY KEY (run_id, version)
);
CREATE TRIGGER IF NOT EXISTS run_records_no_update BEFORE UPDATE ON run_records
BEGIN SELECT RAISE(ABORT, 'run records are immutable'); END;
CREATE TRIGGER IF NOT EXISTS run_records_no_delete BEFORE DELETE ON run_records
BEGIN SELECT RAISE(ABORT, 'run records are immutable'); END;
"""


class RunRecordStore:
    def __init__(self, path: str | Path) -> None:
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.executescript(_SCHEMA)

    def put(self, rec: RunRecord) -> str:
        body = canonical_json(rec.to_dict())
        digest = sha256_hex(body)
        with self._lock:
            self._db.execute(
                "INSERT INTO run_records VALUES (?,?,?,?,?,?,?)",
                (rec.run_id, rec.version, rec.parent_version, rec.kind,
                 datetime.now(UTC).isoformat(timespec="seconds"), body, digest),
            )  # fmt: skip
        return digest

    def get(self, run_id: str, version: int | None = None) -> RunRecord | None:
        if version is None:
            row = self._db.execute(
                "SELECT body, body_sha256 FROM run_records WHERE run_id=? ORDER BY version DESC LIMIT 1",
                (run_id,),
            ).fetchone()
        else:
            row = self._db.execute(
                "SELECT body, body_sha256 FROM run_records WHERE run_id=? AND version=?",
                (run_id, version),
            ).fetchone()
        if row is None:
            return None
        if sha256_hex(row[0]) != row[1]:
            raise ReplayMismatch("the stored run record fails its hash check")
        return RunRecord.from_dict(json.loads(row[0]))

    def versions(self, run_id: str) -> list[int]:
        return [r[0] for r in self._db.execute(
            "SELECT version FROM run_records WHERE run_id=? ORDER BY version", (run_id,))]  # fmt: skip

    def replay(
        self, run_id: str, runner: Callable[[ChatModelPort], Any], version: int | None = None
    ) -> Any:
        """Run `runner(model)` with a model that serves the stored outputs. No provider call."""
        rec = self.get(run_id, version)
        if rec is None:
            raise ReplayMismatch("no stored run record for this run")
        model = ReplayChatModel(rec)
        out = runner(model)
        if not model.finished():
            raise ReplayMismatch("the replay made fewer model calls than the recording")
        return out

    def rerun(
        self,
        run_id: str,
        runner: Callable[[ChatModelPort], Any],
        live: Callable[[RunRecorder], ChatModelPort],
        *,
        note: str = "",
    ) -> tuple[Any, RunRecord]:
        """Call the live model again and store the result as the next version. The earlier
        versions are untouched. `live(recorder)` builds the model that records into the new
        version, for example a `GuardedChatModel` or a `RecordingChatModel`."""
        prev = self.get(run_id)
        if prev is None:
            raise ReplayMismatch("no stored run record to re-run")
        rec = RunRecorder(run_id, prev.kind, version=prev.version + 1, parent_version=prev.version)
        rec.record.note = note
        out = runner(live(rec))
        self.put(rec.record)
        return out, rec.record
