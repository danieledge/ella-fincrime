"""The tools the model calls, and the controls that sit behind each of them.

Every method here runs on the trusted side. The model supplies arguments and receives a
payload; it never holds a connection, a raw row or a credential. A refusal returns a code and a
message that names the rule, so the model can correct itself, and never echoes a value.

What the code does for each call, in order: charge the budget, check the entitlement and the
mode, run the tool, mask, record, and audit. The loop then passes the payload through the
boundary (label, scan) before it reaches the model.
"""

from __future__ import annotations

import functools
import hmac
import json
import secrets
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ella_concepts import ConceptDef
from ella_connector_sdk import ConnectorError, ReadOnlyViolation, SourceTimeout
from ella_domain import AuditSink, canonical_json, hash_json, make_evidence_id, sha256_hex
from ella_llm import ToolDef
from ella_orchestration.ask_checks import allowed_numbers, check_numbers
from ella_orchestration.viewspec import (
    complete,
    degrade_to_table,
    validate_view_spec,
)
from ella_tools.query import (
    HandleMeta,
    HandleStore,
    PersistentTokenVault,
    infer_schema,
    mask_rows,
    summarise,
)
from ella_vault import LeakBlocked

from .boundary import Boundary
from .config import (
    ALL_TOOLS,
    EXPLORATORY_LABEL,
    GOVERNED_TOOLS,
    BudgetLedger,
    Entitlements,
    ExploreConfig,
    Mode,
)
from .errors import BudgetExhausted, Refused
from .governed import GovernedBackend
from .masking import (
    ColumnClass,
    result_hash,
    schema_entry,
    stricter,
)
from .prompts import OUTBOUND_HINT
from .record import FindingRecord, NoteRecord, QueryRecord, RunRecord, StepRecord
from .sandbox import CodeRunner
from .schema import STRICT_DEFAULT, SchemaCache
from .sources import (
    ExploreSource,
    OutputCol,
    Prepared,
    RawResult,
    Scope,
    Weight,
    sql_error_class,
)
from .sqlrules import HIDDEN_PREFIX

Emit = Callable[[str, dict[str, Any]], None]
SubtaskRunner = Callable[["Toolbox", list[dict[str, Any]]], list[dict[str, Any]]]
NUMBER = ColumnClass("number", why="count or constant")
MAX_SHOW = 50
MAX_CODE_HANDLES = 5
MAX_CODE_ROWS = 20_000


@dataclass
class ToolOutput:
    payload: dict[str, Any]
    status: str = "ok"  # ok | refused | error
    code: str = ""
    handle: str = ""
    summary: str = ""


@dataclass
class Shared:
    """What a run and its subtasks share. Nothing here is visible to the model."""

    sources: dict[str, ExploreSource]
    vault: PersistentTokenVault
    handles: HandleStore
    audit: AuditSink
    schema: SchemaCache
    runner: CodeRunner | None = None
    governed: GovernedBackend | None = None


def _obj(props: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": props,
        "required": required,
        "additionalProperties": False,
    }


_S = {"type": "string"}
TOOL_DEFS: dict[str, ToolDef] = {
    "list_sources": ToolDef(
        "list_sources",
        "List the data sources you can read and the tables or indices in each, with row counts.",
        _obj({}, []),
    ),
    "describe": ToolDef(
        "describe",
        "Describe one table or index: columns, types, what kind of value each holds (number, "
        "date, category, token, text), value shapes, ranges, category values, masked sample rows "
        "and likely joins to other objects you have described. Describe an object before you "
        "query it.",
        _obj({"source": _S, "object": _S}, ["source", "object"]),
    ),
    "run_query": ToolDef(
        "run_query",
        "Run one read-only statement. For a SQL source give SQL (a single SELECT). For a search "
        'source give a JSON object {"index": ..., "body": {...}} with a search body. The '
        "result is stored as a handle and you get a masked summary. Identifying values appear as "
        "tokens like NAME_12; you may use a token as a literal in a later query and it will match "
        "the value it stands for. Groups with very few rows are suppressed in what you see.",
        _obj(
            {
                "source": _S,
                "statement": _S,
                "purpose": _S,
                "limit": {"type": "integer", "minimum": 1, "maximum": 5000},
            },
            ["source", "statement"],
        ),
    ),
    "show_rows": ToolDef(
        "show_rows",
        "Show masked rows from a handle you created, a page at a time.",
        _obj(
            {
                "handle": _S,
                "offset": {"type": "integer", "minimum": 0},
                "limit": {"type": "integer", "minimum": 1, "maximum": MAX_SHOW},
            },
            ["handle"],
        ),
    ),
    "run_code": ToolDef(
        "run_code",
        "Run Python over handles you created. Each handle's masked rows are in the dict `handles` "
        "(handle id to list of row dicts). No network, no files, no other imports than math, "
        "statistics, json, re, datetime, collections, itertools and, if present, numpy, pandas "
        "and networkx. Set `result` to a JSON value to return it. Set `result_rows` to a list of "
        "dicts to store a new handle you can chart. Output is limited and masked.",
        _obj(
            {"code": _S, "handles": {"type": "array", "items": _S, "maxItems": MAX_CODE_HANDLES}},
            ["code", "handles"],
        ),
    ),
    "scratchpad": ToolDef(
        "scratchpad",
        "Keep notes for this investigation: what a table means, units, hypotheses, dead ends. "
        "action is add, update or list. The user can read these notes. Do not put values in them.",
        _obj(
            {
                "action": {"type": "string", "enum": ["add", "update", "list"]},
                "kind": {
                    "type": "string",
                    "enum": ["note", "hypothesis", "dead_end", "assumption"],
                },
                "text": _S,
                "id": _S,
                "status": {"type": "string", "enum": ["open", "confirmed", "rejected"]},
            },
            ["action"],
        ),
    ),
    "plan": ToolDef(
        "plan",
        "Write down the steps you intend to take. Stored in the scratchpad.",
        _obj({"steps": {"type": "array", "items": _S, "maxItems": 12}}, ["steps"]),
    ),
    "spawn_subtasks": ToolDef(
        "spawn_subtasks",
        "Start up to three separate lines of inquiry that run at the same time, each with its own "
        "slice of the budget and the same tools except this one. Each returns its findings.",
        _obj(
            {
                "subtasks": {
                    "type": "array",
                    "maxItems": 3,
                    "items": _obj(
                        {"goal": _S, "share": {"type": "number", "minimum": 0.05, "maximum": 0.5}},
                        ["goal"],
                    ),
                }
            },
            ["subtasks"],
        ),
    ),
    "emit_view": ToolDef(
        "emit_view",
        "Show a chart or table on the user's screen, drawn from a result you already have. Use it "
        "whenever a shape matters (activity over time, a spread of amounts, flows). A spec has "
        "kind, title, data {handle} and body with column names of that handle. Examples: "
        '{"kind":"timeseries","title":"t","data":{"handle":"h_.."},"body":{"x":"month","series":'
        '[{"field":"n","mark":"bar"}]}}; {"kind":"distribution","title":"t","data":{"handle":'
        '"h_.."},"body":{"field":"amount"}}; {"kind":"table","title":"t","data":{"handle":"h_.."},'
        '"body":{"columns":[{"field":"a"}]}}; {"kind":"sankey","title":"t","data":{"handle":"h_.."},'
        '"body":{"source":"a","target":"b","value":"total"}}. Other kinds: stat-tiles, graph, '
        "comparison. The server fills the rest. If it is invalid you get the errors once.",
        _obj({"spec": {"type": "object"}}, ["spec"]),
    ),
    "record_finding": ToolDef(
        "record_finding",
        "Record one thing worth a person's attention. This is how your work reaches the user: "
        "the findings list, review and promotion are built from these calls, and text in your "
        "final answer is none of those. Call it once per finding, as soon as a result supports "
        "it. It must cite the handles and query ids that support it. Numbers in the statement "
        "must appear in the cited results. Findings are labelled exploratory. When the finding "
        "rests on a filter over one table, add concept_draft so a person can promote it: "
        '{"id":"lower_snake_name","entity":"<table>","label":"short name","description":"...",'
        '"expr":{"all":[{"eq":{"field":"<column>","value":"<code>"}},{"between":{"field":'
        '"<column>","low":10,"high":20}}]}}. expr nodes: all, any, not, eq, ne, gt, gte, lt, '
        "lte {field,value}, in {field,values}, between {field,low,high}. It describes single "
        "rows, not counts per account.",
        _obj(
            {
                "title": _S,
                "statement": _S,
                "handles": {"type": "array", "items": _S, "minItems": 1, "maxItems": 10},
                "queries": {"type": "array", "items": _S, "maxItems": 20},
                "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
                "caveats": {"type": "array", "items": _S, "maxItems": 8},
                "concept_draft": {"type": "object"},
            },
            ["title", "statement", "handles"],
        ),
    ),
    "run_governed_query": ToolDef(
        "run_governed_query",
        "Run a typed query spec (entity, filters, group_by, aggregates, limit) over approved "
        "concepts only. Use concept filters by concept id for defined terms.",
        _obj({"label": _S, "spec": {"type": "object"}}, ["spec"]),
    ),
}


def _first_str(a: dict[str, Any], key: str) -> str:
    v = a.get(key)
    if not isinstance(v, str) or not v.strip():
        raise Refused("bad_arguments", f"{key} is required and must be text")
    return v


class Toolbox:
    def __init__(
        self,
        *,
        run_id: str,
        shared: Shared,
        ent: Entitlements,
        cfg: ExploreConfig,
        ledger: BudgetLedger,
        record: RunRecord,
        boundary: Boundary,
        emit: Emit,
        spawn: SubtaskRunner | None = None,
        task_text: str = "",
    ) -> None:
        if cfg.tier != "T1" and cfg.tier != "T0":
            raise NotImplementedError(
                "tier T2 needs banding and date shifting, which are not built"
            )
        self.run_id, self.sh, self.ent, self.cfg = run_id, shared, ent, cfg
        self.ledger, self.record, self.boundary, self.emit = ledger, record, boundary, emit
        self._spawn = spawn
        self._task_text = task_text
        self.run_handles: dict[str, dict[str, Any]] = {}  # handle -> model-facing summary
        self.child_handles: set[str] = set()
        self._ordinal = 0
        self._order_key = secrets.token_bytes(16)  # keys the row order of unordered results
        self._view_fail: dict[str, int] = {}
        self._objects_cache: dict[str, dict[str, Any]] = {}
        self.governed = cfg.mode is Mode.GOVERNED
        base = GOVERNED_TOOLS if self.governed else ALL_TOOLS
        if self.governed and shared.governed is None:
            raise ValueError("governed mode needs a governed backend")
        self.tool_names = frozenset(t for t in base if ent.allows_tool(t))
        if self._spawn is None or cfg.budgets.max_subtasks <= 0:
            self.tool_names -= {"spawn_subtasks"}
        if shared.runner is None:
            self.tool_names -= {"run_code"}

    # ---- what the model is offered -------------------------------------------------------
    def tool_defs(self) -> tuple[ToolDef, ...]:
        return tuple(TOOL_DEFS[n] for n in TOOL_DEFS if n in self.tool_names)

    # ---- dispatch ------------------------------------------------------------------------
    def call(self, name: str, args: dict[str, Any]) -> ToolOutput:
        step = len(self.record.steps) + 1
        t0 = time.monotonic()
        out: ToolOutput
        try:
            self.ledger.charge("tool_calls")
            self.ledger.check_clock()
            if name not in TOOL_DEFS:
                raise Refused("unknown_tool", f"there is no tool called {name!r}")
            if name not in self.tool_names:
                why = "entitlement" if not self.ent.allows_tool(name) else "mode"
                self.sh.audit.record(
                    "explore.denied",
                    {
                        "run_id": self.run_id,
                        "tool": name,
                        "subject": self.ent.subject,
                        "why": why,
                        "mode": self.cfg.mode.value,
                    },
                )
                raise Refused(
                    "not_available",
                    f"the tool {name!r} is not available to you in {self.cfg.mode.value} mode",
                )
            if not isinstance(args, dict):
                raise Refused("bad_arguments", "arguments must be a JSON object")
            out = getattr(self, f"_t_{name}")(args)
        except Refused as e:
            out = ToolOutput({"error": e.code, "message": e.message}, "refused", e.code)
        except BudgetExhausted:
            raise
        except SourceTimeout:
            out = ToolOutput(
                {
                    "error": "timeout",
                    "message": "the source did not answer in time; narrow the query",
                },
                "error",
                "timeout",
            )
        except ReadOnlyViolation as e:
            self.sh.audit.record(
                "explore.readonly_blocked",
                {
                    "run_id": self.run_id,
                    "tool": name,
                    "reason": type(e).__name__,
                    "statement_hash": sha256_hex(json.dumps(args, default=str, sort_keys=True))[
                        :16
                    ],
                },
            )
            out = ToolOutput(
                {
                    "error": "read_only",
                    "message": f"refused by the read-only validator: {_safe_reason(e)}",
                },
                "refused",
                "read_only",
            )
        except LeakBlocked:
            out = ToolOutput(
                {"error": "outbound_check", "message": OUTBOUND_HINT}, "refused", "outbound_check"
            )
        except (ConnectorError, sqlite3.DatabaseError) as e:
            msg = sql_error_class(e, set())
            out = ToolOutput({"error": "source_error", "message": msg}, "error", "source_error")
        except Exception as e:
            self.sh.audit.record(
                "explore.internal_error",
                {"run_id": self.run_id, "tool": name, "type": type(e).__name__},
            )
            out = ToolOutput(
                {"error": "internal_error", "message": "the tool failed; try a simpler request"},
                "error",
                "internal_error",
            )
        if out.status != "ok":
            self.emit(
                "refusal",
                {
                    "tool": name,
                    "status": out.status,
                    "code": out.code,
                    "reason": self._safe_text(str(out.payload.get("message", ""))),
                },
            )
        if out.status == "ok" and name in {
            "run_query",
            "run_governed_query",
            "run_code",
            "show_rows",
        }:
            out.payload.setdefault("basis", "governed" if self.governed else "exploratory")
        self._audit_call(step, name, args, out, time.monotonic() - t0)
        return out

    def _audit_call(
        self, step: int, name: str, args: dict[str, Any], out: ToolOutput, dt: float
    ) -> None:
        safe_args = self._safe_json(args)
        self.sh.audit.record(
            "explore.tool_call",
            {"run_id": self.run_id, "seq": step, "tool": name, "args_hash": hash_json(safe_args),
             "status": out.status, "code": out.code, "handle": out.handle,
             "subject": self.ent.subject, "mode": self.cfg.mode.value, "duration_ms": int(dt * 1000)},
        )  # fmt: skip
        self.record.steps.append(
            StepRecord(step, name, safe_args, out.status, out.code, out.summary, handle=out.handle)
        )

    def _safe_json(self, args: dict[str, Any]) -> dict[str, Any]:
        """Model-written arguments as stored: unchanged if both the vault and the scanner find
        nothing, otherwise scrubbed, and replaced outright if a pattern hit remains."""
        if self.boundary.is_clean(json.dumps(args, default=str, sort_keys=True)):
            return args
        scrubbed = self.sh.vault.scrub(args)
        if isinstance(scrubbed, dict) and self.boundary.is_clean(
            json.dumps(scrubbed, default=str, sort_keys=True)
        ):
            return scrubbed
        return {"redacted": "arguments held a value that must not be stored"}

    def _safe_text(self, text: str) -> str:
        if self.boundary.is_clean(text):
            return text
        clean = str(self.sh.vault.scrub(text))
        return (
            clean
            if self.boundary.is_clean(clean)
            else "[redacted: held a value that must not be stored]"
        )

    # ---- scope -----------------------------------------------------------------------------
    def _source(self, name: str) -> ExploreSource:
        src = self.sh.sources.get(name)
        if src is None or not self.ent.allows_source(name):
            raise Refused("unknown_source", f"there is no source called {name!r} that you can read")
        return src

    def _visible_objects(self, src: ExploreSource) -> list[Any]:
        if src.name not in self._objects_cache:
            self._objects_cache[src.name] = {o.name: o for o in src.objects()}
        return [
            o
            for o in self._objects_cache[src.name].values()
            if self.ent.allows_object(src.name, o.name)
        ]

    def _column_allowed(self, source: str, obj: str, col: str) -> bool:
        """A nested field is denied when it, or any object it sits under, is denied."""
        parts = col.split(".")
        return all(
            self.ent.allows_column(source, obj, ".".join(parts[: i + 1])) for i in range(len(parts))
        )

    def _scope(self, src: ExploreSource) -> Scope:
        objs = frozenset(o.name for o in self._visible_objects(src))
        denied = frozenset(
            (o, c)
            for o in objs
            for c, _ in src.columns(o)
            if not self._column_allowed(src.name, o, c)
        )
        return Scope(objs, denied)

    # ---- list_sources, describe --------------------------------------------------------------
    def _t_list_sources(self, a: dict[str, Any]) -> ToolOutput:
        if self.governed:
            assert self.sh.governed is not None  # noqa: S101
            return ToolOutput({"governed": self.sh.governed.schema()}, summary="governed schema")
        out = []
        for name, src in sorted(self.sh.sources.items()):
            if not self.ent.allows_source(name):
                continue
            out.append(
                {"source": name, "kind": src.kind, "dialect": src.dialect,
                 "objects": [{"name": o.name, "rows": o.rows} for o in self._visible_objects(src)]}
            )  # fmt: skip
        self.emit("schema", {"sources": out})
        return ToolOutput({"sources": out}, summary=f"{len(out)} sources")

    def _t_describe(self, a: dict[str, Any]) -> ToolOutput:
        if self.governed:
            assert self.sh.governed is not None  # noqa: S101
            return ToolOutput({"governed": self.sh.governed.schema()}, summary="governed schema")
        src = self._source(_first_str(a, "source"))
        obj = _first_str(a, "object")
        scope = self._scope(src)
        if obj not in scope.objects:
            raise Refused(
                "unknown_object", f"there is no object {obj!r} in {src.name} that you can read"
            )
        info = self._objects_cache[src.name][obj]
        fresh = not self.sh.schema.known(src.name, obj, scope)
        prof = self.sh.schema.profile(src, obj, scope, row_count=info.rows)
        if fresh:
            self.ledger.charge_up_to("rows", len(prof.sample))
        cols = []
        for c, p in prof.profiles.items():
            cols.append(
                {
                    "name": c,
                    **{k: v for k, v in p.items() if k not in ("why", "sampled")},
                    "reason": p.get("why", ""),
                }
            )
        schema = [schema_entry(c, prof.classes[c], prof.types[c]) for c in prof.classes]
        sample = mask_rows(
            self._prep_rows(prof.sample[:3], {c: prof.classes[c] for c in prof.classes}),
            schema,
            self.sh.vault,
        )
        sample = [{k: v for k, v in r.items() if k in prof.classes} for r in sample]
        joins = [
            j
            for j in self.sh.schema.likely_joins(src.name, scope)
            if obj in (j["left"].split(".")[0], j["right"].split(".")[0])
        ]
        # names and classes only: what the schema map on screen is drawn from
        self.emit(
            "schema_object",
            {
                "source": src.name,
                "object": obj,
                "rows": info.rows,
                "columns": [{"name": c, "class": k.kind} for c, k in prof.classes.items()],
                "likely_joins": joins,
            },
        )
        return ToolOutput(
            {
                "source": src.name,
                "object": obj,
                "rows": info.rows,
                "columns": cols,
                "masked_sample": sample,
                "likely_joins": joins,
                "restricted_columns": sum(1 for o, _c in scope.denied if o == obj),
                "note": "Column classes come from a sample. A token column keeps joins and counts but no content.",
            },
            summary=f"described {obj}",
        )

    @staticmethod
    def _prep_rows(
        rows: list[dict[str, Any]], classes: dict[str, ColumnClass]
    ) -> list[dict[str, Any]]:
        """Stringify values of token-class columns so the vault's row masking tokenises them."""
        out = []
        for r in rows:
            n = {}
            for k, v in r.items():
                cls = classes.get(k)
                if cls and cls.kind == "drop":
                    continue
                n[k] = str(v) if (cls and cls.kind == "token" and v is not None) else v
            out.append(n)
        return out

    # ---- run_query -----------------------------------------------------------------------------
    def _class_of(self, out: OutputCol, source: str, scope: Scope) -> ColumnClass:
        if out.kind == "count":
            return NUMBER
        if out.kind == "literal":
            return ColumnClass("category", why="one of the constants in the statement")
        if not out.sources:
            return NUMBER
        if any(s == ("?", "?") for s in out.sources):
            return STRICT_DEFAULT
        classes = [self.sh.schema.cls(source, o, c, scope) for o, c in out.sources]
        worst = functools.reduce(stricter, classes)
        if out.kind == "aggregate" and out.agg in ("SUM", "AVG"):
            return STRICT_DEFAULT if worst.tainted else NUMBER
        if out.kind == "column" or (out.kind == "aggregate" and out.agg in ("MIN", "MAX")):
            return worst
        if worst.tainted:
            return ColumnClass("token", "VAL", "derived from an identifying column")
        return worst

    def _tainted_ref(
        self, src: ExploreSource, prep: Prepared, scope: Scope, o: str, c: str
    ) -> bool:
        if o == "?":
            # a column of a derived table or CTE that could not be followed: assume it carries an
            # identifying column if the statement names one anywhere
            low = prep.text.lower()
            return any(
                self.sh.schema.cls(src.name, obj, col, scope).tainted and col.lower() in low
                for obj in prep.objects
                for col, _t in src.columns(obj)
            )
        return self.sh.schema.cls(src.name, o, c, scope).tainted

    def _t_run_query(self, a: dict[str, Any]) -> ToolOutput:
        src = self._source(_first_str(a, "source"))
        stmt = _first_str(a, "statement")
        b = self.cfg.budgets
        limit = min(int(a.get("limit") or b.per_query_rows), b.per_query_rows)
        scope = self._scope(src)
        self.ledger.charge("queries")
        resolve = self.sh.vault.lookup
        prep = src.prepare(stmt, scope, limit=limit, resolve=resolve)
        if self.ledger.note_shape(prep.shape) > b.max_near_duplicates:
            raise Refused(
                "near_duplicate",
                f"this run has already sent {b.max_near_duplicates} queries that differ from this one "
                "only in the constants they test. Change the question, not the constants.",
            )
        for obj in sorted(prep.objects):
            self.sh.schema.profile(
                src, obj, scope, row_count=_rows_of(self._objects_cache[src.name].get(obj))
            )
        if (
            prep.estimate.rows_examined is not None
            and prep.estimate.rows_examined > b.max_scan_rows
        ):
            raise Refused(
                "too_expensive",
                f"estimated {prep.estimate.rows_examined:,} rows examined; the limit is {b.max_scan_rows:,}. "
                "Add filters on indexed columns or aggregate in steps.",
            )
        for o, c in prep.restricted:
            if self._tainted_ref(src, prep, scope, o, c):
                raise Refused(
                    "pattern_on_identifier",
                    "an identifying or free-text column can only be selected, grouped by, counted, or "
                    "compared with = or IN; ranges, patterns, functions, ordering and aggregates over "
                    "it are not allowed, because their results depend on the text itself",
                )
        for what, o, c in prep.reads:
            if self._categorical(src, scope, o, c):
                raise Refused(
                    "reads_a_record",
                    f"{what} that carries a category value picks it out of single records, where no "
                    "count says how many people hold it. Select the column itself (rows with rare "
                    "values are held back), group by it and count, or filter in WHERE",
                )
        tainted = any(self._tainted_ref(src, prep, scope, o, c) for o, c in set(prep.refs))
        hash_order = tainted and prep.may_sort and not prep.ordered
        if hash_order and prep.unordered_limit:
            raise Refused(
                "pattern_on_identifier",
                "a LIMIT on groups of an identifying column needs an ORDER BY on a measure "
                "(for example ORDER BY the count DESC); otherwise the groups kept depend on the text",
            )
        if len(prep.outputs) and src.kind == "sql":  # aggregated selects ignore the quasi list
            classes = [self._class_of(o, src.name, scope) for o in prep.outputs]
            quasi = [
                o.name
                for o, c in zip(prep.outputs, classes, strict=True)
                if c.kind == "category" and o.kind in ("column", "expr")
            ]
            carried = [
                o.name
                for o in prep.outputs
                if not o.name.startswith(HIDDEN_PREFIX)
                and any(self._categorical(src, scope, obj, col) for obj, col in o.values)
            ]
            if quasi or carried:
                categories = frozenset(
                    (obj, col)
                    for obj in prep.objects
                    for col, _type in src.columns(obj)
                    if self._categorical(src, scope, obj, col)
                )
                prep = src.prepare(
                    stmt, scope, limit=limit, resolve=resolve, quasi=quasi, carried=carried,
                    categories=categories,
                )  # fmt: skip
        raw = src.execute(prep, timeout_s=b.query_timeout_s)
        if hash_order and raw.truncated and src.kind == "sql":
            raise Refused(
                "too_many_groups",
                "more groups than one result can hold, and without an ORDER BY on a measure the ones "
                "kept would depend on the text of an identifying column; filter or order by a measure",
            )
        if hash_order:
            raw = RawResult(
                raw.columns,
                sorted(raw.rows, key=self._row_rank),
                raw.truncated,
                raw.fingerprint,
                raw.elapsed_s,
            )
        return self._materialise(src, stmt, prep, raw, scope)

    def _categorical(self, src: ExploreSource, scope: Scope, obj: str, col: str) -> bool:
        """A column whose values the model reads as they are, and so is held to the rule for rare
        ones. A column that could not be followed is taken to be one."""
        return obj == "?" or self.sh.schema.cls(src.name, obj, col, scope).kind == "category"

    def _row_rank(self, row: tuple[Any, ...]) -> str:
        """A position for a row in a result nobody ordered. The engine's own order can follow the
        text of an identifying column (GROUP BY and DISTINCT often sort), so rows are put in an
        order keyed by a secret that stays on this side: the same rows come out in the same order
        within a run, and the order says nothing about how the values sort."""
        data = json.dumps(list(row), default=str).encode()
        return hmac.new(self._order_key, data, "sha256").hexdigest()

    def _weight_exempt(self, src: ExploreSource, w: Weight, scope: Scope) -> bool:
        """Counts per identifying key (transactions per customer) are ordinary analysis: the key
        holds no content and every group is one person's. A count with no key, or any key that is
        not identifying, is a population and falls under the small-count rule. So does a listing
        weight: the row carries a record's own values (ADR 0185).

        The exemption fails closed. A key counts as identifying only if every column in it was
        resolved to a base column, was profiled for this caller, and is classed as identifying.
        An unresolved key (an alias or ordinal that could not be followed, a derived column) or
        an unprofiled column keeps the weight on."""
        if w.listing or not w.keys:
            return False
        for key in w.keys:
            if not key:
                return False
            for obj, col in key:
                if (
                    obj == "?"
                    or col in ("", "?")
                    or not self.sh.schema.profiled(src.name, obj, col, scope)
                    or not self.sh.schema.cls(src.name, obj, col, scope).tainted
                ):
                    return False
        return True

    def _materialise(
        self, src: ExploreSource, stmt: str, prep: Prepared, raw: RawResult, scope: Scope
    ) -> ToolOutput:
        b = self.cfg.budgets
        cols = list(raw.columns)
        if len(prep.outputs) == len(cols):
            classes = [self._class_of(o, src.name, scope) for o in prep.outputs]
        else:
            classes = [STRICT_DEFAULT] * len(cols)
        names = _dedupe(cols)
        rows = [dict(zip(names, r, strict=True)) for r in raw.rows]
        truncated = raw.truncated
        # row and byte budgets: cut the result to fit, and say so
        keep = int(self.ledger.charge_up_to("rows", len(rows)))
        if keep < len(rows):
            rows, truncated = rows[:keep], True
        size = 0
        for i, r in enumerate(rows):
            size += len(json.dumps(r, default=str))
            if size > b.per_query_bytes:
                rows, truncated = rows[:i], True
                break
        got = int(
            self.ledger.charge_up_to("bytes", sum(len(json.dumps(r, default=str)) for r in rows))
        )
        if got < sum(len(json.dumps(r, default=str)) for r in rows):
            truncated = True
        cls_by_name = dict(zip(names, classes, strict=True))
        # a row stands for as many records as its weights say; fewer than k of them and it is held back
        active = [
            n
            for w in prep.weights
            if not self._weight_exempt(src, w, scope)
            for n in [_name_for(w.name, cols, names)]
            if n
        ]
        suppressed_idx = [
            i for i, r in enumerate(rows) if any(_small(r.get(n), b.small_count_k) for n in active)
        ]
        dropped_groups = len(suppressed_idx)
        listed = {_name_for(w.name, cols, names) for w in prep.weights if w.listing}
        counted = [n for n in active if n not in listed]
        # held only because of what the row carries, not because its own count is small
        held_as_listing = any(
            not any(_small(rows[i].get(n), b.small_count_k) for n in counted)
            for i in suppressed_idx
        )
        drop = {n for n, c in cls_by_name.items() if c.kind == "drop"}
        hidden = {n for n in names if n.startswith(HIDDEN_PREFIX)}
        store_rows = []
        for r in rows:
            s: dict[str, Any] = {}
            for n, v in r.items():
                if n in drop or n in hidden:
                    continue
                c = cls_by_name[n]
                s[n] = str(v) if (c.kind == "token" and v is not None) else v
            store_rows.append(s)
        schema = [
            schema_entry(n, cls_by_name[n]) for n in names if n not in drop and n not in hidden
        ]
        content_hash = result_hash([[r[n] for n in names] for r in rows])
        self._ordinal += 1
        qid = f"q{len(self.record.queries) + 1}"
        evidence = make_evidence_id(self.run_id, "run_query", hash_json(prep.text), content_hash)
        prov = {
            "run_id": self.run_id, "query_id": qid, "tool": "run_query", "source": src.name,
            "kind": src.kind, "statement": self._safe_text(stmt), "executed": prep.text,
            "definition_basis": "exploratory", "assumption": True, "mode": self.cfg.mode.value,
            "content_hash": content_hash, "suppressed_idx": suppressed_idx,
            "estimate": prep.estimate.rows_examined, "truncated": truncated,
            "classes": {n: c.kind for n, c in cls_by_name.items() if n not in drop and n not in hidden},
        }  # fmt: skip
        meta = self.sh.handles.create(
            owner=self.ent.subject, run_id=self.run_id, evidence_id=evidence, ordinal=self._ordinal,
            rows=store_rows, schema=schema, provenance=prov, assumption=True,
        )  # fmt: skip
        gone = set(suppressed_idx)
        visible = [r for i, r in enumerate(store_rows) if i not in gone]
        summary = summarise(visible, schema, self.sh.vault)
        summary["row_count"] = len(visible)
        if dropped_groups:
            summary["suppressed"] = {
                "groups": dropped_groups,
                "rule": f"rows that stand for fewer than {b.small_count_k} records are not shown to you",
            }
            if held_as_listing:
                summary["suppressed"]["hint"] = (
                    "some rows carry a category that comes from too few records, such as one "
                    "customer's occupation or rating beside that customer's totals. Ask for the "
                    "totals without those columns, and for the categories in a separate query."
                )
        self.run_handles[meta.handle_id] = summary
        self.record.handles.append(meta.handle_id)
        self.record.queries.append(
            QueryRecord(
                qid, len(self.record.steps) + 1, src.name, src.kind, self._safe_text(stmt),
                prep.text, raw.fingerprint, len(store_rows), truncated, meta.handle_id,
                content_hash, prep.estimate.rows_examined, dropped_groups, prep.tokens_resolved,
                round(raw.elapsed_s, 4),
            )
        )  # fmt: skip
        self.emit(
            "query",
            {
                "query_id": qid,
                "handle": meta.handle_id,
                "source": src.name,
                "language": src.kind,
                "text": self._safe_text(stmt),
                "row_count": len(store_rows),
                "basis": "exploratory",
            },
        )
        payload: dict[str, Any] = {
            "handle": meta.handle_id, "query_id": qid, "row_count": len(visible),
            "truncated": truncated, "columns": [
                {"name": s["name"], "class": cls_by_name[s["name"]].kind,
                 **({"token_type": s["surrogate"]} if s["surrogate"] else {})} for s in schema
            ],
            "summary": summary,
        }  # fmt: skip
        if drop:
            payload["dropped_columns"] = sorted(drop)
        if prep.tokens_resolved:
            payload["tokens_resolved_in_statement"] = prep.tokens_resolved
        return ToolOutput(payload, handle=meta.handle_id, summary=f"{len(visible)} rows")

    # ---- handles ----------------------------------------------------------------------------------
    def _meta(self, handle: str) -> HandleMeta:
        m = self.sh.handles.meta(handle)
        mine = handle in self.run_handles or handle in self.child_handles
        if m is None or not (m.owner == self.ent.subject or "admin" in self.ent.roles) or not mine:
            raise Refused(
                "unknown_handle",
                f"handle {handle!r} does not exist, has expired, or is not yours in this run",
            )
        return m

    def model_rows(self, meta: HandleMeta) -> list[dict[str, Any]]:
        """Rows as the model may see them: small groups removed, then masked."""
        raw = self.sh.handles.raw_rows(meta.handle_id)
        skip = set(meta.provenance.get("suppressed_idx") or [])
        rows = [r for i, r in enumerate(raw) if i not in skip]
        return mask_rows(rows, meta.schema, self.sh.vault)

    def _t_show_rows(self, a: dict[str, Any]) -> ToolOutput:
        m = self._meta(_first_str(a, "handle"))
        off = max(0, int(a.get("offset") or 0))
        lim = max(1, min(int(a.get("limit") or 20), MAX_SHOW))
        rows = self.model_rows(m)
        return ToolOutput(
            {
                "handle": m.handle_id,
                "offset": off,
                "rows": rows[off : off + lim],
                "row_count": len(rows),
            },
            handle=m.handle_id,
            summary=f"{len(rows[off : off + lim])} rows shown",
        )

    # ---- run_code -----------------------------------------------------------------------------------
    def _t_run_code(self, a: dict[str, Any]) -> ToolOutput:
        assert self.sh.runner is not None  # noqa: S101
        code = _first_str(a, "code")
        hs = a.get("handles") or []
        if (
            not isinstance(hs, list)
            or len(hs) > MAX_CODE_HANDLES
            or not all(isinstance(h, str) for h in hs)
        ):
            raise Refused(
                "bad_arguments", f"handles is a list of at most {MAX_CODE_HANDLES} handle ids"
            )
        self.ledger.charge("code_runs")
        inputs: dict[str, list[dict[str, Any]]] = {}
        for h in hs:
            m = self._meta(h)
            rows = self.model_rows(m)
            if len(rows) > MAX_CODE_ROWS:
                raise Refused(
                    "too_large",
                    f"{h} has {len(rows):,} rows; the code sandbox takes at most {MAX_CODE_ROWS:,}",
                )
            inputs[h] = rows
        res = self.sh.runner.run(code, inputs)
        self.record.code_runs.append(
            {"step": len(self.record.steps) + 1, "code": self._safe_text(code), "handles": hs,
             "status": res.status, "backend": res.backend, "wall_s": round(res.wall_s, 3)}
        )  # fmt: skip
        payload: dict[str, Any] = {
            "status": res.status,
            "error": self._safe_text(res.error),
            "stdout": res.stdout,
            "result": res.result,
            "backend": res.backend,
        }
        handle = ""
        if res.result_rows:
            handle = self._derived_handle(res.result_rows, hs, code)
            if handle:
                payload["handle"] = handle
                payload["row_count"] = len(res.result_rows)
        return ToolOutput(payload, handle=handle, summary=f"code {res.status}")

    def _derived_handle(self, rows: list[dict[str, Any]], parents: list[str], code: str) -> str:
        clean = [r for r in rows if isinstance(r, dict)][:2000]
        if not clean:
            return ""
        try:
            self.boundary.check_text("derived.rows", json.dumps(clean, default=str))
        except Exception:
            return ""
        schema = infer_schema(clean, None, "", {})
        self._ordinal += 1
        ev = make_evidence_id(self.run_id, "run_code", sha256_hex(code), hash_json(clean))
        prov = {
            "run_id": self.run_id, "tool": "run_code", "derived_from": parents,
            "code_sha256": sha256_hex(code), "definition_basis": "exploratory", "assumption": True,
            "mode": self.cfg.mode.value, "suppressed_idx": [],
            "note": "built in the sandbox from masked rows, so identifying columns hold tokens",
        }  # fmt: skip
        meta = self.sh.handles.create(
            owner=self.ent.subject, run_id=self.run_id, evidence_id=ev, ordinal=self._ordinal,
            rows=clean, schema=schema, provenance=prov, assumption=True,
        )  # fmt: skip
        self.run_handles[meta.handle_id] = meta.summary
        self.record.handles.append(meta.handle_id)
        return meta.handle_id

    # ---- scratchpad and plan ---------------------------------------------------------------------------
    def _t_scratchpad(self, a: dict[str, Any]) -> ToolOutput:
        action = a.get("action")
        notes = self.record.notes
        if action == "list":
            return ToolOutput({"notes": [n.__dict__ for n in notes]}, summary=f"{len(notes)} notes")
        if action == "add":
            text = self._note_text(_first_str(a, "text"))
            n = NoteRecord(
                f"n{len(notes) + 1}",
                str(a.get("kind") or "note"),
                text,
                "open",
                len(self.record.steps) + 1,
            )
            notes.append(n)
            self.emit(
                "scratchpad", {"id": n.id, "kind": n.kind, "text": n.text, "author": "assistant"}
            )
            return ToolOutput({"id": n.id}, summary="note added")
        if action == "update":
            old = next((x for x in notes if x.id == a.get("id")), None)
            if old is None:
                raise Refused("unknown_note", "no note with that id")
            if a.get("status") in ("open", "confirmed", "rejected"):
                old.status = str(a["status"])
            if isinstance(a.get("text"), str) and a["text"].strip():
                old.text = self._note_text(a["text"])
            return ToolOutput({"id": old.id, "status": old.status}, summary="note updated")
        raise Refused("bad_arguments", "action is add, update or list")

    def _note_text(self, text: str) -> str:
        """Notes are stored scrubbed and checked: a note cannot carry a raw value out."""
        clean = str(self.sh.vault.scrub(text[:2000]))
        self.boundary.check_text("scratchpad", clean)
        return clean

    def _t_plan(self, a: dict[str, Any]) -> ToolOutput:
        steps = a.get("steps")
        if not isinstance(steps, list) or not steps or not all(isinstance(s, str) for s in steps):
            raise Refused("bad_arguments", "steps is a non-empty list of text")
        text = self._note_text("\n".join(f"{i + 1}. {s}" for i, s in enumerate(steps[:12])))
        n = NoteRecord(
            f"n{len(self.record.notes) + 1}", "plan", text, "open", len(self.record.steps) + 1
        )
        self.record.notes.append(n)
        self.emit("plan", {"steps": text})
        return ToolOutput({"id": n.id}, summary="plan stored")

    # ---- subtasks ---------------------------------------------------------------------------------------------
    def _t_spawn_subtasks(self, a: dict[str, Any]) -> ToolOutput:
        assert self._spawn is not None  # noqa: S101
        subs = a.get("subtasks")
        if not isinstance(subs, list) or not subs or len(subs) > self.cfg.budgets.max_parallel:
            raise Refused("bad_arguments", f"give one to {self.cfg.budgets.max_parallel} subtasks")
        specs = []
        for s in subs:
            if not isinstance(s, dict):
                raise Refused("bad_arguments", "each subtask is an object with a goal")
            specs.append(
                {
                    "goal": self._note_text(_first_str(s, "goal")),
                    "share": float(s.get("share") or 0.25),
                }
            )
        self.ledger.charge("subtasks", len(specs))
        results = self._spawn(self, specs)
        return ToolOutput({"subtasks": results}, summary=f"{len(results)} subtasks")

    # ---- views --------------------------------------------------------------------------------------------------
    def _lookup(self, handle: str) -> HandleMeta | None:
        try:
            return self._meta(handle)
        except Refused:
            return None

    def _evidence_of(self, handle: str) -> str | None:
        meta = self._lookup(handle)
        return None if meta is None else meta.evidence_id

    def _t_emit_view(self, a: dict[str, Any]) -> ToolOutput:
        raw = a.get("spec")
        if not isinstance(raw, dict):
            raise Refused("bad_arguments", "spec is a view spec object")
        self._ordinal += 1
        evidence = {
            m.evidence_id
            for h in {*self.run_handles, *self.child_handles}
            if (m := self._lookup(h))
        }
        spec = complete(
            raw, run_id=self.run_id, node="explore", engine="explore", lookup=self._lookup,
            evidence_of=self._evidence_of, ordinal=self._ordinal,
        )  # fmt: skip
        if not self.governed:
            spec["notice"] = EXPLORATORY_LABEL
        errs = validate_view_spec(spec, self._lookup, evidence)
        if errs:
            key = canonical_json(raw.get("data", {}))
            self._view_fail[key] = self._view_fail.get(key, 0) + 1
            main = (spec.get("data") or {}).get("handle") or (spec.get("data") or {}).get("edges")
            if self._view_fail[key] >= 2 and isinstance(main, str) and (m := self._lookup(main)):
                spec = degrade_to_table(
                    m,
                    run_id=self.run_id,
                    notice=EXPLORATORY_LABEL if not self.governed else "Shown as a table.",
                    ordinal=self._ordinal,
                )
                errs = []
            else:
                raise Refused(
                    "invalid_view", "the view spec was not accepted: " + "; ".join(errs[:6])
                )
        self.record.views.append(spec)
        self.emit("view", {"spec": spec})
        return ToolOutput(
            {"view_id": spec["id"], "shown": True}, summary=f"view {spec.get('kind')}"
        )

    # ---- findings -----------------------------------------------------------------------------------------------
    def _t_record_finding(self, a: dict[str, Any]) -> ToolOutput:
        title = _first_str(a, "title")[:200]
        statement = _first_str(a, "statement")[:3000]
        hs = a.get("handles")
        if not isinstance(hs, list) or not hs or not all(isinstance(h, str) for h in hs):
            raise Refused("uncited_finding", "a finding must cite at least one handle")
        qs = [q for q in (a.get("queries") or []) if isinstance(q, str)]
        known_q = {q.id for q in self.record.queries}
        bad_q = [q for q in qs if q not in known_q]
        if bad_q:
            raise Refused("uncited_finding", f"unknown query id {bad_q[0]!r}")
        for h in hs:
            self._meta(h)
        sm = [
            {"handle": h, "summary": self.run_handles.get(h) or {}}
            for h in hs
            if h in self.run_handles
        ]
        allowed = allowed_numbers(sm, self._task_text)
        problems, figures = check_numbers(statement + " " + title, allowed)
        flags: list[str] = []
        if problems:
            if self.governed:
                raise Refused("unsupported_figures", "; ".join(problems[:4]))
            flags.append("unverified_figures")
        clean_statement = str(self.sh.vault.scrub(statement))
        clean_title = str(self.sh.vault.scrub(title))
        self.boundary.check_text("finding", clean_statement + " " + clean_title)
        draft = None
        if isinstance(a.get("concept_draft"), dict):
            try:
                draft = ConceptDef.model_validate(a["concept_draft"]).model_dump(mode="json")
            except Exception as e:
                raise Refused(
                    "bad_concept_draft",
                    f"concept_draft is not a valid concept definition: {type(e).__name__}",
                ) from e
        f = FindingRecord(
            f"f{len(self.record.findings) + 1}", clean_title, clean_statement,
            str(a.get("confidence") or "low"), list(hs), qs,
            [str(self.sh.vault.scrub(str(c)))[:300] for c in (a.get("caveats") or [])][:8],
            "governed" if self.governed else "exploratory", flags, len(self.record.steps) + 1,
            draft, figures,
        )  # fmt: skip
        self.record.findings.append(f)
        self.emit(
            "finding",
            {"finding": f.__dict__, "label": None if self.governed else EXPLORATORY_LABEL},
        )
        return ToolOutput(
            {"finding_id": f.id, "flags": flags, "basis": f.basis}, summary=f"finding {f.id}"
        )

    # ---- governed ------------------------------------------------------------------------------------------------
    def _t_run_governed_query(self, a: dict[str, Any]) -> ToolOutput:
        assert self.sh.governed is not None  # noqa: S101
        spec = a.get("spec")
        if not isinstance(spec, dict):
            raise Refused("bad_arguments", "spec is a query spec object")
        self.ledger.charge("queries")
        self._ordinal += 1
        res = self.sh.governed.run(
            {"label": a.get("label", ""), "spec": spec}, self.run_id, self._ordinal
        )
        keep = int(self.ledger.charge_up_to("rows", len(res.rows)))
        rows = res.rows[:keep]
        prov = {**res.provenance, "run_id": self.run_id, "mode": "governed", "suppressed_idx": [],
                "definition_basis": res.provenance.get("definition_basis", "approved")}  # fmt: skip
        meta = self.sh.handles.create(
            owner=self.ent.subject, run_id=self.run_id, evidence_id=res.evidence_id,
            ordinal=self._ordinal, rows=rows, schema=res.schema, provenance=prov,
            assumption=res.assumption,
        )  # fmt: skip
        self.run_handles[meta.handle_id] = meta.summary
        self.record.handles.append(meta.handle_id)
        qid = f"q{len(self.record.queries) + 1}"
        self.record.queries.append(
            QueryRecord(qid, len(self.record.steps) + 1, "governed", "ir", json.dumps(spec, sort_keys=True), res.sql, "", len(rows), keep < len(res.rows), meta.handle_id, hash_json(rows), None, basis="approved")
        )  # fmt: skip
        self.emit(
            "query",
            {
                "query_id": qid,
                "handle": meta.handle_id,
                "source": "governed",
                "language": "ir",
                "text": json.dumps(spec, sort_keys=True),
                "row_count": len(rows),
                "basis": "approved",
            },
        )
        return ToolOutput(
            {"handle": meta.handle_id, "query_id": qid, "row_count": len(rows), "summary": meta.summary,
             "concepts": res.concepts, "basis": "governed" if not res.assumption else "exploratory"},
            handle=meta.handle_id, summary=f"{len(rows)} rows",
        )  # fmt: skip


def _rows_of(info: Any) -> int | None:
    return None if info is None else int(info.rows)


def _safe_reason(e: Exception) -> str:
    """The validator's reason, which names a rule or a function, never a data value."""
    return str(e)[:160]


def _dedupe(cols: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for c in cols:
        n = seen.get(c, 0)
        seen[c] = n + 1
        out.append(c if n == 0 else f"{c}_{n + 1}")
    return out


def _small(v: Any, k: int) -> bool:
    """A weight under k. A missing weight cannot be judged and counts as small."""
    if v is None:
        return True
    return isinstance(v, int | float) and not isinstance(v, bool) and v < k


def _name_for(col: str | None, raw: list[str], names: list[str]) -> str | None:
    if col is None:
        return None
    for r, n in zip(raw, names, strict=True):
        if r == col:
            return n
    return None
