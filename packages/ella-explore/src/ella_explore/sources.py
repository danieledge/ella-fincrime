"""Read-only sources for exploration: SQL (SQLite here, other dialects behind the same port) and
a search index.

Nothing the model writes reaches a source as it was written. SQL is parsed, token literals are
resolved to values on the trusted side, a small hidden count is added to grouped queries, and
the result goes through the SDK's `validate_select` with a wider function allow-list. What is
sent is the text that validator regenerates. The column lineage used for masking is computed on
that same regenerated text.

Search bodies go through the search connector's DSL validator in `SearchIndexClient.search`,
which refuses scripts, runtime mappings, templates, term lookups and everything it does not
recognise.

Read-only at the source (a read-only account, a file opened `mode=ro`, a query-only
connection with an authoriser) is the control that matters most. These adapters are the layer
in front of it, not a replacement.
"""

from __future__ import annotations

import functools
import json
import re
import sqlite3
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

import sqlglot
from ella_connector_sdk import (
    ConnectorError,
    PrivilegeGate,
    ReadOnlySqlSession,
    SourceTimeout,
    SqlRejected,
    connect_with_monitor,
    validate_select,
)
from ella_domain import AuditSink, sha256_hex
from sqlglot import exp
from sqlglot.errors import SqlglotError

from .errors import Refused

TOKEN_LITERAL = re.compile(r"^[A-Z]{2,12}_\d+$")
HIDDEN_COUNT = "__ella_n"

# The SDK's list plus what ordinary analysis needs. Still an allow-list: a function that is not
# here is refused, and nothing that reads files, loads extensions or has side effects is.
EXPLORE_FUNCTIONS: frozenset[str] = frozenset(
    {
        "COUNT", "SUM", "AVG", "MIN", "MAX", "ABS", "ROUND", "LOWER", "UPPER", "LENGTH",
        "COALESCE", "IFNULL", "NULLIF", "SUBSTRING", "SUBSTR", "TRIM", "LTRIM", "RTRIM", "CAST",
        "CASE", "IF", "DATE", "STRFTIME", "DATETIME", "JULIANDAY", "TIME", "TIME_TO_STR",
        "TS_OR_DS_TO_DATE", "TS_OR_DS_TO_TIMESTAMP", "REPLACE", "STR_POSITION", "INSTR",
        "GROUP_CONCAT", "TOTAL", "CEIL", "FLOOR", "SIGN", "SQRT", "POWER", "LEAST", "GREATEST",
        "TYPEOF", "ROW_NUMBER", "RANK", "DENSE_RANK", "NTILE", "LAG", "LEAD", "FIRST_VALUE",
        "LAST_VALUE", "CUME_DIST", "PERCENT_RANK",
    }
)  # fmt: skip

_RESTRICTED_CMP = (exp.GT, exp.GTE, exp.LT, exp.LTE, exp.Between, exp.Like, exp.ILike, exp.Glob)
_PLAIN_PARENTS = (exp.EQ, exp.NEQ, exp.In, exp.Is)


# ---- shared result types -----------------------------------------------------------------
@dataclass(frozen=True)
class OutputCol:
    """Where one output column of a statement comes from."""

    name: str
    kind: Literal["column", "count", "aggregate", "expr", "literal"]
    sources: tuple[tuple[str, str], ...] = ()  # (object, column); ("?", "?") when unresolved
    agg: str = ""  # SUM, AVG, MIN, MAX for kind aggregate
    group_key: bool = False


@dataclass(frozen=True)
class CostEstimate:
    rows_examined: int | None
    note: str = ""


@dataclass
class Prepared:
    original: str
    text: str  # what will be sent
    outputs: list[OutputCol]
    objects: set[str]
    estimate: CostEstimate
    restricted: list[tuple[str, str]] = field(
        default_factory=list
    )  # (object, column) in range/pattern use
    count_col: str | None = None
    grouped: bool = False
    hidden_count: bool = False
    tokens_resolved: int = 0
    limit: int = 0


@dataclass
class RawResult:
    columns: list[str]
    rows: list[tuple[Any, ...]]
    truncated: bool
    fingerprint: str
    elapsed_s: float


@dataclass(frozen=True)
class ObjectInfo:
    name: str
    kind: str  # table, view, index
    rows: int | None


@dataclass(frozen=True)
class Scope:
    """What this call may see: set per user by the caller, enforced here."""

    objects: frozenset[str]
    denied: frozenset[tuple[str, str]] = frozenset()  # (object, column)


class ExploreSource(Protocol):
    name: str
    kind: str
    dialect: str

    def objects(self) -> list[ObjectInfo]: ...
    def columns(self, obj: str) -> list[tuple[str, str]]: ...
    def sample(
        self, obj: str, cols: Sequence[str], n: int, scope: Scope
    ) -> list[dict[str, Any]]: ...
    def prepare(
        self, text: str, scope: Scope, *, limit: int, resolve: Callable[[str], str | None]
    ) -> Prepared: ...
    def execute(self, prepared: Prepared, *, timeout_s: float) -> RawResult: ...
    def close(self) -> None: ...


def sql_error_class(e: BaseException, known_columns: set[str]) -> str:
    """A message for the model that cannot carry a value. Database text can echo data, so only
    the error class and, for a missing name, the name the model itself wrote are returned."""
    msg = str(e)
    m = re.search(r"no such column: ([A-Za-z0-9_.\"]{1,64})", msg)
    if m:
        return f"unknown column {m.group(1)}"
    m = re.search(r"no such table: ([A-Za-z0-9_.\"]{1,64})", msg)
    if m:
        return f"unknown table {m.group(1)}"
    if "syntax error" in msg.lower():
        return "syntax error in the statement"
    if "ambiguous column" in msg.lower():
        return "ambiguous column name; qualify it with a table alias"
    if "datatype mismatch" in msg.lower() or "mismatch" in msg.lower():
        return "type mismatch"
    return "the source could not run the statement"


# ---- SQLite -----------------------------------------------------------------------------
class SqliteExploreSource:
    kind = "sql"
    dialect = "sqlite"

    def __init__(
        self,
        name: str,
        path: str | Path,
        *,
        audit: AuditSink,
        max_rows: int = 5000,
        timeout_s: float = 10.0,
        gate: PrivilegeGate | None = None,
    ) -> None:
        self.name = name
        self._audit = audit
        self._max_rows = max_rows
        self._conn, self._monitor = connect_with_monitor(
            path, audit=audit, connector_id=f"explore-sql:{name}", gate=gate
        )
        tables = [
            r[0]
            for r in self._conn.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table','view') "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        self._tables = frozenset(tables)
        self._validator = functools.partial(validate_select, allowed_functions=EXPLORE_FUNCTIONS)
        self._session = ReadOnlySqlSession(
            self._conn,
            connector_id=f"explore-sql:{name}",
            allowed_tables=self._tables,
            max_rows=max_rows,
            timeout_s=timeout_s,
            audit=audit,
            validator=self._validator,
        )
        self._cols = {t: self._session.table_columns(t) for t in tables}
        self._counts: dict[str, int] = {}

    # catalogue
    def objects(self) -> list[ObjectInfo]:
        out = []
        for t in sorted(self._tables):
            if t not in self._counts:
                try:
                    _, rows, _ = self._session.query(f'SELECT COUNT(*) FROM "{t}"')  # noqa: S608
                    self._counts[t] = int(rows[0][0])
                except (ConnectorError, sqlite3.DatabaseError):
                    continue
            out.append(ObjectInfo(t, "table", self._counts[t]))
        return out

    def columns(self, obj: str) -> list[tuple[str, str]]:
        return list(self._cols.get(obj, []))

    def sample(self, obj: str, cols: Sequence[str], n: int, scope: Scope) -> list[dict[str, Any]]:
        if obj not in scope.objects or obj not in self._cols:
            return []
        known = {c for c, _ in self._cols[obj]}
        use = [c for c in cols if c in known and '"' not in c and (obj, c) not in scope.denied]
        if not use:
            return []
        total = self._counts.get(obj) or 0
        step = max(1, total // max(1, n))
        sel = ", ".join(f'"{c}"' for c in use)
        base = f'SELECT {sel} FROM "{obj}"'  # noqa: S608
        for sql in (
            f"{base} WHERE rowid % {step} = 0 LIMIT {n}" if step > 1 else f"{base} LIMIT {n}",
            f"{base} LIMIT {n}",
        ):
            try:
                names, rows, _ = self._session.query(sql)
                return [dict(zip(names, r, strict=True)) for r in rows]
            except (ConnectorError, sqlite3.DatabaseError):
                continue
        return []

    # preparing a statement
    def prepare(
        self, text: str, scope: Scope, *, limit: int, resolve: Callable[[str], str | None]
    ) -> Prepared:
        try:
            trees = [t for t in sqlglot.parse(text, dialect="sqlite") if t is not None]
        except SqlglotError as e:
            raise SqlRejected(f"does not parse: {type(e).__name__}") from e
        if len(trees) != 1:
            raise SqlRejected(f"expected one statement, found {len(trees)}")
        root = trees[0]
        resolved = 0
        for lit in root.find_all(exp.Literal):
            if lit.is_string and TOKEN_LITERAL.match(lit.this):
                raw = resolve(lit.this)
                if raw is not None:
                    lit.set("this", raw)
                    resolved += 1
        if isinstance(root, exp.Select):
            self._cap_limit(root, limit)
        pre = root.sql(dialect="sqlite", comments=False)
        allowed = scope.objects & self._tables
        safe = self._validator(pre, allowed_tables=frozenset(allowed), max_rows=limit + 1)
        tree = sqlglot.parse_one(safe, dialect="sqlite")
        self._check_denied(tree, scope)
        hidden = False
        if isinstance(tree, exp.Select) and tree.args.get("group"):
            outs = self._outputs(tree, scope)
            if not any(o.kind == "count" for o in outs):
                tree.select(
                    exp.alias_(exp.Count(this=exp.Star()), HIDDEN_COUNT), append=True, copy=False
                )
                hidden = True
                safe = self._validator(
                    tree.sql(dialect="sqlite", comments=False),
                    allowed_tables=frozenset(allowed),
                    max_rows=limit + 1,
                )
                tree = sqlglot.parse_one(safe, dialect="sqlite")
        outputs = self._outputs(tree, scope)
        count_col = next((o.name for o in outputs if o.kind == "count"), None)
        if hidden:
            count_col = HIDDEN_COUNT
        objs = {t.name for t in tree.find_all(exp.Table) if t.name in self._tables}
        return Prepared(
            original=text,
            text=safe,
            outputs=outputs,
            objects=objs,
            estimate=self._estimate(safe),
            restricted=self._restricted(tree, scope),
            count_col=count_col,
            grouped=bool(isinstance(tree, exp.Select) and tree.args.get("group")),
            hidden_count=hidden,
            tokens_resolved=resolved,
            limit=limit,
        )

    @staticmethod
    def _cap_limit(root: exp.Select, limit: int) -> None:
        """No limit, or one above the cap, becomes cap + 1, so a longer result is seen as cut.
        A smaller limit the model chose is left alone."""
        cur = root.args.get("limit")
        lit = cur.expression if cur is not None else None
        if not (isinstance(lit, exp.Literal) and lit.is_int) or int(lit.this) > limit:
            root.limit(limit + 1, copy=False)

    def _check_denied(self, tree: exp.Expr, scope: Scope) -> None:
        if not scope.denied:
            return
        denied_cols = {c for _, c in scope.denied}
        if any(isinstance(s, exp.Star) for s in tree.find_all(exp.Star)):
            raise Refused(
                "denied_column",
                "SELECT * is not available because some columns are restricted; name the columns",
            )
        for col in tree.find_all(exp.Column):
            if col.name in denied_cols:
                raise Refused("denied_column", f"column {col.name!r} is not available to you")

    # lineage ---------------------------------------------------------------------------
    def _outputs(self, node: exp.Expr, scope: Scope) -> list[OutputCol]:
        if isinstance(node, exp.SetOperation):
            left = self._outputs(node.this, scope)
            right = self._outputs(node.expression, scope)
            out = []
            for i, a in enumerate(left):
                srcs = a.sources + (right[i].sources if i < len(right) else (("?", "?"),))
                out.append(OutputCol(a.name, "expr", srcs))
            return out
        assert isinstance(node, exp.Select)  # noqa: S101
        ctes: dict[str, dict[str, OutputCol]] = {}
        with_ = node.args.get("with_") or node.args.get("with")
        if with_ is not None:
            for cte in with_.expressions:
                ctes[cte.alias.lower()] = {
                    o.name.lower(): o for o in self._outputs(cte.this, scope)
                }
        env: dict[str, dict[str, OutputCol]] = {}
        sources = []
        frm = node.args.get("from_") or node.args.get("from")
        if frm is not None:
            sources.append(frm.this)
        for j in node.args.get("joins") or []:
            sources.append(j.this)
        for s in sources:
            if isinstance(s, exp.Table):
                alias = (s.alias or s.name).lower()
                if s.name.lower() in ctes:
                    env[alias] = ctes[s.name.lower()]
                else:
                    tn = next((t for t in self._tables if t.lower() == s.name.lower()), s.name)
                    env[alias] = {
                        c.lower(): OutputCol(c, "column", ((tn, c),))
                        for c, _ in self._cols.get(tn, [])
                    }
            elif isinstance(s, exp.Subquery):
                alias = (s.alias or "_sub").lower()
                env[alias] = {o.name.lower(): o for o in self._outputs(s.this, scope)}
            else:
                env["?"] = {}
        group_sql = {
            g.sql(dialect="sqlite").lower()
            for g in (node.args["group"].expressions if node.args.get("group") else [])
        }
        outs: list[OutputCol] = []
        for proj in node.expressions:
            name = proj.alias_or_name or proj.sql(dialect="sqlite")[:40]
            inner = proj.this if isinstance(proj, exp.Alias) else proj
            if isinstance(inner, exp.Star) or (
                isinstance(inner, exp.Column) and isinstance(inner.this, exp.Star)
            ):
                aliases = (
                    [inner.table.lower()]
                    if isinstance(inner, exp.Column) and inner.table
                    else list(env)
                )
                for alias in aliases:
                    for oc in env.get(alias, {}).values():
                        if not any((oc.sources and s in scope.denied) for s in oc.sources):
                            outs.append(oc)
                continue
            is_key = inner.sql(dialect="sqlite").lower() in group_sql or name.lower() in group_sql
            outs.append(self._one(name, inner, env, is_key))
        return outs

    def _resolve_col(
        self, col: exp.Column, env: dict[str, dict[str, OutputCol]]
    ) -> OutputCol | None:
        cname = col.name.lower()
        if col.table:
            return env.get(col.table.lower(), {}).get(cname)
        hits = [m[cname] for m in env.values() if cname in m]
        return hits[0] if len(hits) == 1 else (hits[0] if hits else None)

    def _one(
        self, name: str, inner: exp.Expr, env: dict[str, dict[str, OutputCol]], is_key: bool
    ) -> OutputCol:
        if isinstance(inner, exp.Column):
            o = self._resolve_col(inner, env)
            if o is None:
                return OutputCol(name, "expr", (("?", "?"),), group_key=is_key)
            return OutputCol(name, o.kind, o.sources, o.agg, is_key)
        srcs: list[tuple[str, str]] = []
        for c in inner.find_all(exp.Column):
            o = self._resolve_col(c, env)
            if o is None:
                srcs.append(("?", "?"))
            elif o.kind == "count":
                continue
            else:
                srcs.extend(o.sources)
        if isinstance(inner, exp.Count):
            return OutputCol(name, "count", (), group_key=is_key)
        if _picks_literals(inner):
            # a flag or band: the output is one of the constants written in the statement, so it
            # holds nothing from the column it tests. Predicates on identifying columns are
            # already limited to equality and IN.
            return OutputCol(name, "literal", (), group_key=is_key)
        if isinstance(inner, exp.Sum | exp.Avg | exp.Min | exp.Max):
            return OutputCol(name, "aggregate", tuple(srcs), type(inner).__name__.upper(), is_key)
        return OutputCol(name, "expr", tuple(srcs), group_key=is_key)

    def _restricted(self, tree: exp.Expr, scope: Scope) -> list[tuple[str, str]]:
        """Columns used in a range, pattern or function predicate, or ordered by an expression.
        Equality, IN and IS NULL on a column are plain and allowed even for identifying columns."""
        out: list[tuple[str, str]] = []
        names = {(t.alias or t.name).lower(): t.name for t in tree.find_all(exp.Table)}

        def resolve(c: exp.Column) -> tuple[str, str]:
            tbl = names.get(c.table.lower(), c.table) if c.table else None
            if tbl is None:
                cands = [t for t in self._tables if c.name in {x for x, _ in self._cols[t]}]
                tbl = cands[0] if len(cands) == 1 else "?"
            return (tbl if tbl in self._tables else "?", c.name)

        def walk(n: exp.Expr, ok_parents: tuple[type, ...]) -> None:
            for c in n.find_all(exp.Column):
                p = c.parent
                while isinstance(p, exp.Paren):
                    p = p.parent
                bad_ancestor = any(isinstance(a, _RESTRICTED_CMP) for a in _ancestors(c, n))
                if isinstance(p, ok_parents) and not bad_ancestor:
                    continue
                out.append(resolve(c))

        for cond in [*tree.find_all(exp.Where), *tree.find_all(exp.Having)]:
            walk(cond.this, _PLAIN_PARENTS)
        for j in tree.find_all(exp.Join):
            on = j.args.get("on")
            if on is not None:
                walk(on, _PLAIN_PARENTS)
        for order in tree.find_all(exp.Order):
            for o in order.expressions:
                inner = o.this if isinstance(o, exp.Ordered) else o
                if not isinstance(inner, exp.Column):
                    walk(inner, ())
        return out

    # estimate ---------------------------------------------------------------------------
    def _estimate(self, safe: str) -> CostEstimate:
        """A rough count of rows the statement examines, from SQLite's own plan. Siblings under
        one plan node are joined loops, so their factors multiply; a SEARCH on an index is
        counted as 20 rows per probe."""
        try:
            plan = self._conn.execute("EXPLAIN QUERY PLAN " + safe).fetchall()
        except sqlite3.DatabaseError:
            return CostEstimate(None, "plan not available")
        by_parent: dict[int, list[int]] = {}
        for _id, parent, _, detail in plan:
            m = re.match(r"(SCAN|SEARCH)\s+(?:TABLE\s+)?([^\s(]+)", detail)
            if not m:
                continue
            n = self._counts.get(m.group(2))
            if n is None:
                try:
                    n = int(
                        self._conn.execute(f'SELECT COUNT(*) FROM "{m.group(2)}"').fetchone()[0]  # noqa: S608
                    )
                except sqlite3.DatabaseError:
                    n = 1000
                self._counts[m.group(2)] = n
            by_parent.setdefault(parent, []).append(max(1, n) if m.group(1) == "SCAN" else 20)
        total = 0
        for factors in by_parent.values():
            prod = 1
            for f in factors:
                prod *= f
            total += prod
        return CostEstimate(total, "from the query plan")

    # run --------------------------------------------------------------------------------
    def execute(self, prepared: Prepared, *, timeout_s: float) -> RawResult:
        t0 = time.monotonic()
        self._monitor.require_usable()
        self._session._timeout = timeout_s  # per-call limit; the session reads it each query
        cols, rows, fp = self._session.query(prepared.text)
        limit = prepared.limit
        return RawResult(list(cols), rows[:limit], len(rows) > limit, fp, time.monotonic() - t0)

    def close(self) -> None:
        self._session.close()


def _picks_literals(node: exp.Expr) -> bool:
    """CASE or IF whose every result is a literal, or a bare comparison (a 0 or 1 flag)."""
    if isinstance(node, exp.Case):
        results = [i.args.get("true") for i in node.args.get("ifs", [])]
        default = node.args.get("default")
        if default is not None:
            results.append(default)
        return bool(results) and all(isinstance(r, exp.Literal | exp.Null) for r in results)
    return isinstance(node, exp.Predicate | exp.Boolean) and not isinstance(node, exp.Column)


def _ancestors(node: exp.Expr, stop: exp.Expr) -> list[exp.Expr]:
    out = []
    p = node.parent
    while p is not None and p is not stop:
        out.append(p)
        p = p.parent
    return out


# ---- search index ------------------------------------------------------------------------
class SearchExploreSource:
    """Free-form search DSL against an index scope, through the connector's own client.

    The statement is a JSON object `{"index": "...", "body": {...}}`. The index must be inside
    the configured scope and the body passes the DSL validator in `SearchIndexClient.search`.
    """

    kind = "search"
    dialect = "opensearch-dsl"

    def __init__(self, name: str, connector: Any, *, max_rows: int = 1000) -> None:
        self.name = name
        self._conn = connector
        self._ops = connector._ops
        self._scope: tuple[str, ...] = tuple(connector._cfg.indices)
        self._max_rows = max_rows
        self._fields: dict[str, list[tuple[str, str]]] = {}
        self._counts: dict[str, int] = {}

    def objects(self) -> list[ObjectInfo]:
        out = []
        for entry in self._scope:
            for row in self._ops.cat_indices(entry):
                n = row.get("docs.count")
                out.append(
                    ObjectInfo(str(row["index"]), "index", int(n) if n is not None else None)
                )
        return sorted({o.name: o for o in out}.values(), key=lambda o: o.name)

    def columns(self, obj: str) -> list[tuple[str, str]]:
        if obj not in self._fields:
            self._fields[obj] = [
                (f.path, f.type) for f in self._conn._dataset_fields(obj) if f.type != "object"
            ]
        return list(self._fields[obj])

    def sample(self, obj: str, cols: Sequence[str], n: int, scope: Scope) -> list[dict[str, Any]]:
        if obj not in scope.objects:
            return []
        resp = self._ops.search(obj, {"size": n, "query": {"match_all": {}}})
        rows = []
        for h in (resp.get("hits") or {}).get("hits", []):
            if self._conn._hit_ok(str(h.get("_index", obj))):
                rows.append(_flatten(h.get("_source") or {}))
        return rows

    def prepare(
        self, text: str, scope: Scope, *, limit: int, resolve: Callable[[str], str | None]
    ) -> Prepared:
        try:
            req = json.loads(text)
        except ValueError as e:
            raise Refused(
                "bad_request", "a search statement is a JSON object with index and body"
            ) from e
        if not isinstance(req, dict) or set(req) - {"index", "body"} or "index" not in req:
            raise Refused("bad_request", "a search statement is a JSON object with index and body")
        index = req["index"]
        if not isinstance(index, str) or index not in scope.objects:
            raise Refused("out_of_scope", "that index is not available to you")
        resolved = [0]

        def sub(n: Any) -> Any:
            if isinstance(n, str):
                if TOKEN_LITERAL.match(n):
                    raw = resolve(n)
                    if raw is not None:
                        resolved[0] += 1
                        return raw
                return n
            if isinstance(n, list):
                return [sub(x) for x in n]
            if isinstance(n, dict):
                return {k: sub(v) for k, v in n.items()}
            return n

        body = sub(req["body"]) if isinstance(req["body"], dict) else req["body"]
        if isinstance(body, dict):
            size = body.get("size", limit)
            body["size"] = min(size, limit + 1) if isinstance(size, int) else limit + 1
        restricted = _restricted_fields(body, index)
        for _, f in [(index, f) for f in _fields_in(body)]:
            if (index, f) in scope.denied:
                raise Refused("denied_column", f"field {f!r} is not available to you")
        aggs = body.get("aggs", body.get("aggregations")) if isinstance(body, dict) else None
        outputs = _agg_outputs(aggs, index) if aggs else []
        return Prepared(
            original=text,
            text=json.dumps({"index": index, "body": body}, sort_keys=True),
            outputs=outputs,
            objects={index},
            estimate=CostEstimate(None, "the engine gives no estimate; the timeout is the guard"),
            restricted=restricted,
            count_col="doc_count" if outputs else None,
            grouped=bool(outputs),
            tokens_resolved=resolved[0],
            limit=limit,
        )

    def execute(self, prepared: Prepared, *, timeout_s: float) -> RawResult:
        t0 = time.monotonic()
        req = json.loads(prepared.text)
        resp = self._ops.search(req["index"], req["body"])
        hits = [
            h
            for h in (resp.get("hits") or {}).get("hits", [])
            if self._conn._hit_ok(str(h.get("_index", "")))
        ]
        if prepared.grouped:
            rows_d = _bucket_rows(resp.get("aggregations") or {})
        else:
            rows_d = [{"_id": h.get("_id"), **_flatten(h.get("_source") or {})} for h in hits]
        cols: list[str] = []
        for r in rows_d:
            for k in r:
                if k not in cols:
                    cols.append(k)
        limit = prepared.limit
        rows = [tuple(r.get(c) for c in cols) for r in rows_d]
        fp = sha256_hex(prepared.text)[:16]
        if resp.get("timed_out"):
            raise SourceTimeout("query exceeded the time limit")
        return RawResult(cols, rows[:limit], len(rows) > limit, fp, time.monotonic() - t0)

    def close(self) -> None:
        self._conn.dispose()


def _flatten(doc: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in doc.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(_flatten(v, key + "."))
        elif isinstance(v, list):
            out[key] = (
                json.dumps(v, default=str)
                if any(isinstance(x, dict | list) for x in v)
                else ", ".join(str(x) for x in v)
            )
        else:
            out[key] = v
    return out


def _fields_in(body: Any) -> list[str]:
    found: list[str] = []

    def walk(n: Any) -> None:
        if isinstance(n, dict):
            for k, v in n.items():
                if k in {
                    "term",
                    "terms",
                    "match",
                    "match_phrase",
                    "prefix",
                    "wildcard",
                    "range",
                } and isinstance(v, dict):
                    found.extend(f for f in v if f != "boost")
                elif k in {"field", "path"} and isinstance(v, str):
                    found.append(v)
                walk(v)
        elif isinstance(n, list):
            for x in n:
                walk(x)

    walk(body)
    return found


def _restricted_fields(body: Any, index: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []

    def walk(n: Any) -> None:
        if isinstance(n, dict):
            for k, v in n.items():
                if k in {"match", "match_phrase", "prefix", "wildcard", "range"} and isinstance(
                    v, dict
                ):
                    out.extend((index, f) for f in v if f != "boost")
                elif k == "multi_match" and isinstance(v, dict):
                    out.extend((index, str(f).split("^")[0]) for f in v.get("fields", []))
                walk(v)
        elif isinstance(n, list):
            for x in n:
                walk(x)

    walk(body)
    return out


def _agg_outputs(aggs: dict[str, Any], index: str) -> list[OutputCol]:
    outs = [OutputCol("doc_count", "count")]
    for name, spec in aggs.items():
        kinds = {k: v for k, v in spec.items() if k not in {"aggs", "aggregations"}}
        (kind, body), *_ = kinds.items()
        field_ = (body or {}).get("field", "")
        if kind in {"terms", "date_histogram", "histogram"}:
            outs.insert(0, OutputCol("key", "column", ((index, field_),), group_key=True))
            for sub_name, sub in (spec.get("aggs") or spec.get("aggregations") or {}).items():
                (sk, sb), *_ = {
                    k: v for k, v in sub.items() if k not in {"aggs", "aggregations"}
                }.items()
                outs.append(
                    OutputCol(
                        sub_name, "aggregate", ((index, (sb or {}).get("field", "")),), sk.upper()
                    )
                )
        else:
            outs.append(OutputCol(name, "aggregate", ((index, field_),), kind.upper()))
    return outs


def _bucket_rows(aggs: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for name, a in aggs.items():
        if "buckets" in a:
            for b in a["buckets"] if isinstance(a["buckets"], list) else a["buckets"].values():
                row: dict[str, Any] = {
                    "key": b.get("key_as_string", b.get("key")),
                    "doc_count": b.get("doc_count"),
                }
                for sub, sv in b.items():
                    if isinstance(sv, dict) and "value" in sv:
                        row[sub] = sv["value"]
                rows.append(row)
        elif "value" in a:
            rows.append({name: a["value"], "doc_count": None})
    return rows
