"""The tool wrapper.

Every model-reachable data call goes through `ToolRuntime.call`. It enforces the allow-list,
validates arguments, applies the result-size budget, stores the snapshot as an evidence
item and hands back a handle plus a compact summary. The model never gets raw rows.

A tool is a read verb bound to one dataset and a typed argument model. The caller cannot
choose the dataset, a field name or a query string.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from ella_connector_sdk import (
    AggregateRequest,
    ConnectorError,
    ConnectorResult,
    GetRequest,
    ReadOnlyConnector,
    ReadOnlyViolation,
    SearchRequest,
)
from ella_domain import (
    AuditSink,
    EvidenceItem,
    EvidenceStore,
    canonical_json,
    hash_json,
    make_evidence_id,
)
from pydantic import BaseModel, ValidationError

Request = SearchRequest | GetRequest | AggregateRequest

# The call budget belongs to one invocation of a triage or a replay, not to a run id and not
# to the process. Each invocation opens its own counter and drops it on exit, so a replay or
# a retry of the same run id starts at zero.
_invocation: ContextVar[dict[str, int] | None] = ContextVar("ella_tool_invocation", default=None)


@dataclass(frozen=True)
class ToolSpec:
    name: str
    verb: str  # search | get | aggregate
    connector: ReadOnlyConnector
    args_model: type[BaseModel]
    build: Callable[[Any], Request]
    description: str = ""


@dataclass(frozen=True)
class Budget:
    max_result_bytes: int = 64_000
    max_calls: int = 40
    sample_rows: int = 5


@dataclass
class ToolResult:
    status: str  # ok | partial | empty | denied | error
    evidence_id: str | None = None
    handle: str | None = None
    summary: dict[str, Any] = field(default_factory=dict)
    truncated: bool = False
    error_code: str | None = None

    @property
    def has_evidence(self) -> bool:
        return self.evidence_id is not None


def profile(rows: list[dict[str, Any]], sample_rows: int) -> dict[str, Any]:
    """Deterministic profile computed by code: row count, columns, numeric ranges, a small sample."""
    cols = list(rows[0].keys()) if rows else []
    stats: dict[str, Any] = {}
    for c in cols:
        vals = [
            r[c]
            for r in rows
            if isinstance(r.get(c), int | float) and not isinstance(r.get(c), bool)
        ]
        if vals and len(vals) == len(rows):
            stats[c] = {"min": min(vals), "max": max(vals), "sum": round(sum(vals), 2)}
    return {"row_count": len(rows), "columns": cols, "stats": stats, "sample": rows[:sample_rows]}


class ToolRuntime:
    def __init__(
        self,
        tools: list[ToolSpec],
        *,
        allow: set[str],
        ledger: EvidenceStore,
        audit: AuditSink,
        budget: Budget = Budget(),
        replay: bool = False,
    ) -> None:
        self._tools = {t.name: t for t in tools}
        self._allow = set(allow)
        self.ledger = ledger
        self._audit = audit
        self._budget = budget
        self._replay = replay
        self._unscoped: dict[str, int] = {}  # direct calls made outside any invocation

    @contextmanager
    def invocation(self, run_id: str) -> Iterator[None]:
        """Open a fresh call budget for one triage or replay. Closed, and discarded, on exit."""
        token = _invocation.set({run_id: 0})
        try:
            yield
        finally:
            _invocation.reset(token)

    def _count(self, run_id: str) -> int:
        counts = _invocation.get()
        if counts is None:
            counts = self._unscoped
        counts[run_id] = counts.get(run_id, 0) + 1
        return counts[run_id]

    def call(self, run_id: str, tool: str, args: dict[str, Any], purpose: str = "") -> ToolResult:
        spec = self._tools.get(tool)
        if spec is None or tool not in self._allow:
            self._audit.record(
                "tool.denied", {"run_id": run_id, "tool": tool, "reason": "not on allow-list"}
            )
            return ToolResult("denied", error_code="DENIED_POLICY")
        if self._count(run_id) > self._budget.max_calls:
            self._audit.record(
                "tool.denied", {"run_id": run_id, "tool": tool, "reason": "call budget"}
            )
            return ToolResult("denied", error_code="BUDGET_EXCEEDED")
        try:
            parsed = spec.args_model.model_validate(args)
        except ValidationError:
            self._audit.record(
                "tool.denied", {"run_id": run_id, "tool": tool, "reason": "invalid args"}
            )
            return ToolResult("error", error_code="INVALID_ARGS")
        clean_args = parsed.model_dump(mode="json")
        args_hash = hash_json(clean_args)

        if self._replay:
            stored = self.ledger.find(run_id, tool, args_hash)
            if stored is None:
                return ToolResult("error", error_code="NO_SNAPSHOT")
            rows = self.ledger.snapshot(stored.evidence_id)
            return self._result(stored, rows)

        try:
            res = _run(spec, spec.build(parsed))
        except ReadOnlyViolation as e:
            self._audit.record(
                "tool.denied", {"run_id": run_id, "tool": tool, "reason": f"read-only: {e}"}
            )
            return ToolResult("denied", error_code="DENIED_READONLY")
        except ConnectorError as e:
            self._audit.record(
                "tool.error", {"run_id": run_id, "tool": tool, "error": type(e).__name__}
            )
            return ToolResult("error", error_code="CONNECTOR_ERROR")

        rows, truncated = self._fit(res.rows, res.truncated)
        content_hash = hash_json(rows)
        item = EvidenceItem(
            evidence_id=make_evidence_id(run_id, tool, args_hash, content_hash),
            run_id=run_id,
            tool=tool,
            verb=spec.verb,
            connector_id=spec.connector.manifest.id,
            args=clean_args,
            args_hash=args_hash,
            content_hash=content_hash,
            row_count=len(rows),
            truncated=truncated,
            classification=spec.connector.manifest.classification,
        )
        self.ledger.put(item, rows)
        self._audit.record(
            "tool.call",
            {
                "run_id": run_id,
                "tool": tool,
                "verb": spec.verb,
                "evidence_id": item.evidence_id,
                "content_hash": content_hash,
                "rows": len(rows),
                "truncated": truncated,
                "purpose": purpose,
                "query": res.fingerprint,
            },
        )
        return self._result(item, rows)

    def summary_for(self, evidence_id: str) -> dict[str, Any]:
        """Compact profile of a stored snapshot, computed by code. Raw values: tokenise before use."""
        item = self.ledger.get(evidence_id)
        if item is None:
            raise KeyError(evidence_id)
        out = profile(self.ledger.snapshot(evidence_id), self._budget.sample_rows)
        out["truncated"] = item.truncated
        return out

    def _fit(
        self, rows: list[dict[str, Any]], truncated: bool
    ) -> tuple[list[dict[str, Any]], bool]:
        """Keep leading rows while the canonical JSON stays inside the byte budget."""
        used = 2
        kept: list[dict[str, Any]] = []
        for r in rows:
            used += len(canonical_json(r)) + 1
            if used > self._budget.max_result_bytes:
                return kept, True
            kept.append(r)
        return kept, truncated

    def _result(self, item: EvidenceItem, rows: list[dict[str, Any]]) -> ToolResult:
        status = "empty" if not rows else ("partial" if item.truncated else "ok")
        summary = profile(rows, self._budget.sample_rows)
        summary["truncated"] = item.truncated
        return ToolResult(
            status, item.evidence_id, "H-" + item.evidence_id[3:], summary, item.truncated
        )


def _run(spec: ToolSpec, req: Request) -> ConnectorResult:
    if spec.verb == "search" and isinstance(req, SearchRequest):
        return spec.connector.search(req)
    if spec.verb == "get" and isinstance(req, GetRequest):
        return spec.connector.get(req)
    if spec.verb == "aggregate" and isinstance(req, AggregateRequest):
        return spec.connector.aggregate(req)
    raise ReadOnlyViolation(f"tool verb {spec.verb!r} does not match its request type")
