"""Read-only sources for exploration: SQL (SQLite here, other dialects behind the same port) and
a search index.

Nothing the model writes reaches a source as it was written. SQL is parsed, token literals are
resolved to values on the trusted side where they are compared for equality, hidden population
columns are added where a result row stands for a group of records, and the result goes through
the SDK's `validate_select` with a wider function allow-list. What is sent is the text that
validator regenerates. The column lineage used for masking is computed on that same regenerated
text.

Search bodies go through the search connector's DSL validator in `SearchIndexClient.search`,
which refuses scripts, runtime mappings, templates, term lookups and everything it does not
recognise. This module adds what that validator cannot know: which fields the caller may not
read, which fields are identifying, and which request keys are really ordering or range tests.

Read-only at the source (a read-only account, a file opened `mode=ro`, a query-only
connection with an authoriser) is the control that matters most. These adapters are the layer
in front of it, not a replacement.
"""

from __future__ import annotations

import fnmatch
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
from .sqlrules import (
    HIDDEN_PREFIX,
    aggregates,
    child_selects,
    conditions_in,
    literals_resolvable,
    orders_rows,
    own_nodes,
    plain_use,
    require_supported,
    require_visited,
    shape_of,
    skeleton,
    windows,
)

TOKEN_LITERAL = re.compile(r"^[A-Z]{2,12}_\d+$")
HIDDEN_COUNT = HIDDEN_PREFIX + "n"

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
class Weight:
    """A column of the result that says how many records a row stands for.

    `keys` has one entry per grouping, partition or distinct key, each the base columns that key
    is made of. A weight whose keys are all identifying columns is exempt from the small-count
    rule: counts per token (transactions per customer) are ordinary analysis and the token holds
    no content. A weight with no keys (a scalar aggregate, a window over everything) is not.
    """

    name: str
    keys: tuple[tuple[tuple[str, str], ...], ...] = ()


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
    )  # (object, column): identifying columns used in a form that could reveal content
    refs: list[tuple[str, str]] = field(
        default_factory=list
    )  # every base column the statement reads
    weights: list[Weight] = field(default_factory=list)
    hidden: set[str] = field(default_factory=set)  # output columns added by the server
    grouped: bool = False
    row_level: bool = True  # a row is one record, not a group
    ordered: bool = False  # the statement orders its result
    unordered_limit: bool = False  # LIMIT on a grouped or distinct result with no ORDER BY
    may_sort: bool = False  # the engine may return rows in the order of their content
    shape: str = ""  # the statement with its constants removed
    denied_fields: frozenset[str] = frozenset()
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

    def denied_for(self, obj: str) -> frozenset[str]:
        return frozenset(c for o, c in self.denied if o == obj)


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
        self,
        text: str,
        scope: Scope,
        *,
        limit: int,
        resolve: Callable[[str], str | None],
        quasi: Sequence[str] = (),
        replay: bool = False,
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
        self,
        text: str,
        scope: Scope,
        *,
        limit: int,
        resolve: Callable[[str], str | None],
        quasi: Sequence[str] = (),
        replay: bool = False,
    ) -> Prepared:
        try:
            trees = [t for t in sqlglot.parse(text, dialect="sqlite") if t is not None]
        except SqlglotError as e:
            raise SqlRejected(f"does not parse: {type(e).__name__}") from e
        if len(trees) != 1:
            raise SqlRejected(f"expected one statement, found {len(trees)}")
        root = trees[0]
        if not replay and HIDDEN_PREFIX in text.lower():
            raise Refused(
                "reserved_name",
                f"names starting with {HIDDEN_PREFIX!r} are reserved for the server",
            )
        resolved = 0
        for lit in root.find_all(exp.Literal):
            if lit.is_string and TOKEN_LITERAL.match(lit.this) and literals_resolvable(lit):
                raw = resolve(lit.this)
                if raw is not None:
                    lit.set("this", raw)
                    resolved += 1
        model_limit = False
        if isinstance(root, exp.Select):
            cur = root.args.get("limit")
            model_limit = cur is not None
            self._cap_limit(root, limit)
        pre = root.sql(dialect="sqlite", comments=False)
        allowed = frozenset(scope.objects & self._tables)
        safe = self._validator(pre, allowed_tables=allowed, max_rows=limit + 1)
        tree = sqlglot.parse_one(safe, dialect="sqlite")
        require_supported(tree)
        _name_derived(tree)
        shape_text = skeleton(tree)
        lin = _Lineage(self, scope)
        lin.outputs(tree, {}, {})
        restricted, refs = list(dict.fromkeys(lin.restricted)), list(dict.fromkeys(lin.refs))
        weights: list[Weight] = []
        walks = [lin.visited]
        if not replay:
            inst = _Instrument(lin, quasi)
            weights = inst.run(tree)
            walks.append(inst.visited)
        # every query-shaped node must have been seen by every walk, or the statement is not run
        require_visited(tree, *walks)
        if weights:
            safe = self._validator(
                tree.sql(dialect="sqlite", comments=False),
                allowed_tables=allowed,
                max_rows=limit + 1,
            )
            tree = sqlglot.parse_one(safe, dialect="sqlite")
        final = _Lineage(self, scope)
        outputs = final.outputs(tree, {}, {})
        require_supported(tree)
        require_visited(tree, final.visited)
        shape = shape_of(tree) if isinstance(tree, exp.Select) else None
        ordered = orders_rows(tree)
        may_sort = shape is None or shape.grouped or shape.distinct or shape.windowed
        if not may_sort and isinstance(tree, exp.Select):
            # a join may be run through an automatic index whose entries are sorted by the
            # columns it covers (names included), and a subquery or CTE is run by the engine in
            # whatever order suits it; neither says its order is the table's
            may_sort = len(_children(tree)) > 1 or len(list(tree.find_all(exp.Select))) > 1
        hidden = {o.name for o in outputs if o.name.startswith(HIDDEN_PREFIX)}
        objs = {t.name for t in tree.find_all(exp.Table) if t.name in self._tables}
        return Prepared(
            original=text,
            text=safe,
            outputs=outputs,
            objects=objs,
            estimate=self._estimate(safe),
            restricted=restricted,
            refs=refs,
            weights=weights,
            hidden=hidden,
            grouped=bool(shape and shape.grouped),
            row_level=not weights,
            ordered=ordered,
            unordered_limit=bool(model_limit and may_sort and not ordered),
            may_sort=may_sort,
            shape=shape_text,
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

    # estimate ---------------------------------------------------------------------------
    def _estimate(self, safe: str) -> CostEstimate:
        """A rough count of rows the statement examines, from SQLite's own plan. Siblings under
        one plan node are joined loops, so their factors multiply; a SEARCH on an index is
        counted as 20 rows per probe."""
        try:
            with self._session.lock:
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
                    with self._session.lock:
                        n = int(
                            self._conn.execute(
                                f'SELECT COUNT(*) FROM "{m.group(2)}"'  # noqa: S608
                            ).fetchone()[0]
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


def _name_derived(tree: exp.Expr) -> None:
    """Give every derived table in a FROM or JOIN an alias, so its columns can be named."""
    n = 0
    for sq in list(tree.find_all(exp.Subquery)):
        if isinstance(sq.parent, exp.From | exp.Join) and not sq.alias:
            n += 1
            sq.set("alias", exp.TableAlias(this=exp.to_identifier(f"_ella_s{n}")))


def _children(select: exp.Select) -> list[tuple[str, exp.Expr]]:
    """FROM and JOIN items of one select as (alias, node)."""
    out: list[tuple[str, exp.Expr]] = []
    frm = select.args.get("from_") or select.args.get("from")
    items = ([frm.this] if frm is not None else []) + [
        j.this for j in select.args.get("joins") or []
    ]
    for it in items:
        if isinstance(it, exp.Table):
            out.append(((it.alias or it.name).lower(), it))
        elif isinstance(it, exp.Subquery):
            out.append(((it.alias or "_sub").lower(), it))
        else:
            out.append(("?", it))
    return out


class _Lineage:
    """Walks a statement once, resolving every column reference to the base columns it comes from,
    and records which of them are used in a form that could reveal their content.

    `visited` holds the id of every Select, set operation, Subquery, CTE and Table the walk
    reached. The caller refuses the statement if the tree has one that is not in it."""

    def __init__(self, src: SqliteExploreSource, scope: Scope) -> None:
        self.src = src
        self.scope = scope
        self.refs: list[tuple[str, str]] = []
        self.restricted: list[tuple[str, str]] = []
        self.denied_lc = {(o.lower(), c.lower()) for o, c in scope.denied}
        self.denied_names = {c.lower() for _, c in scope.denied}
        self.envs: dict[int, dict[str, dict[str, OutputCol]]] = {}
        self.visited: set[int] = set()

    def _refuse(self, col: str) -> Refused:
        return Refused("denied_column", f"column {col!r} is not available to you")

    def _mark(self, node: exp.Expr) -> None:
        """Record a node and the parentheses (Subquery wrappers) around it."""
        self.visited.add(id(node))
        p = node.parent
        while isinstance(p, exp.Subquery):
            self.visited.add(id(p))
            p = p.parent

    def _bind(
        self,
        node: exp.Expr,
        ctes: dict[str, dict[str, OutputCol]],
        outer: dict[str, dict[str, OutputCol]],
    ) -> dict[str, dict[str, OutputCol]]:
        """The CTEs a node defines, walked in order and added to the scope. A WITH can hang on a
        Select or on a set operation, and either way its bodies are walked here."""
        ctes = dict(ctes)
        with_ = node.args.get("with_") or node.args.get("with")
        if with_ is None:
            return ctes
        recursive = bool(with_.args.get("recursive"))
        for cte in with_.expressions:
            self.visited.add(id(cte))
            name = cte.alias.lower()
            if recursive:
                ctes[name] = {}  # its own name inside its body: columns it cannot follow
            outs = self.outputs(cte.this, ctes, outer)
            cols = [
                str(getattr(c, "name", c)).lower()
                for c in cte.args["alias"].args.get("columns") or []
            ]
            ctes[name] = {
                (cols[i] if i < len(cols) else o.name.lower()): o for i, o in enumerate(outs)
            }
        return ctes

    def outputs(
        self,
        node: exp.Expr,
        ctes: dict[str, dict[str, OutputCol]],
        outer: dict[str, dict[str, OutputCol]],
    ) -> list[OutputCol]:
        if isinstance(node, exp.Subquery):
            self.visited.add(id(node))
            return self.outputs(node.this, ctes, outer)
        if isinstance(node, exp.SetOperation):
            return self._set_operation(node, ctes, outer)
        if not isinstance(node, exp.Select):
            return []
        sel = node
        self._mark(sel)
        ctes = self._bind(sel, ctes, outer)
        env: dict[str, dict[str, OutputCol]] = {}
        for alias, it in _children(sel):
            if isinstance(it, exp.Table):
                self.visited.add(id(it))
                if it.name.lower() in ctes:
                    env[alias] = ctes[it.name.lower()]
                else:
                    tn = next(
                        (t for t in self.src._tables if t.lower() == it.name.lower()), it.name
                    )
                    env[alias] = {
                        c.lower(): OutputCol(c, "column", ((tn, c),))
                        for c, _ in self.src._cols.get(tn, [])
                    }
            elif isinstance(it, exp.Subquery):
                self.visited.add(id(it))
                env[alias] = {o.name.lower(): o for o in self.outputs(it.this, ctes, outer)}
            else:
                env["?"] = {}
        self.envs[id(sel)] = env
        for j in sel.args.get("joins") or []:
            self._check_join(j, env)
        group_sql = {
            g.sql(dialect="sqlite").lower()
            for g in (sel.args["group"].expressions if sel.args.get("group") else [])
        }
        scope_env = {**outer, **env}
        outs: list[OutputCol] = []
        aliases: dict[str, OutputCol] = {}
        for proj in sel.expressions:
            name = proj.alias_or_name or proj.sql(dialect="sqlite")[:40]
            inner = proj.this if isinstance(proj, exp.Alias) else proj
            if isinstance(inner, exp.Star) or (
                isinstance(inner, exp.Column) and isinstance(inner.this, exp.Star)
            ):
                if self.scope.denied:
                    raise Refused(
                        "denied_column",
                        "SELECT * is not available because some columns are restricted; name the columns",
                    )
                keys = (
                    [inner.table.lower()]
                    if isinstance(inner, exp.Column) and inner.table
                    else list(env)
                )
                for alias in keys:
                    outs.extend(env.get(alias, {}).values())
                continue
            is_key = inner.sql(dialect="sqlite").lower() in group_sql or name.lower() in group_sql
            oc = self._one(name, inner, scope_env, aliases, is_key)
            outs.append(oc)
            if isinstance(proj, exp.Alias):
                aliases[name.lower()] = oc
        self._uses(sel, scope_env, aliases, outs, ctes, outer)
        return outs

    def _set_operation(
        self,
        node: exp.SetOperation,
        ctes: dict[str, dict[str, OutputCol]],
        outer: dict[str, dict[str, OutputCol]],
    ) -> list[OutputCol]:
        """UNION, INTERSECT, EXCEPT. The set operation can carry its own WITH, ORDER BY, LIMIT and
        OFFSET; the ORDER BY names the columns of the result, so it is read against them."""
        self._mark(node)
        ctes = self._bind(node, ctes, outer)
        left = self.outputs(node.this, ctes, outer)
        right = self.outputs(node.expression, ctes, outer)
        outs = []
        for i, a in enumerate(left):
            srcs = a.sources + (right[i].sources if i < len(right) else (("?", "?"),))
            outs.append(OutputCol(a.name, "expr", srcs))
        env = {"_result": {o.name.lower(): o for o in outs}}
        self._uses(node, {**outer, **env}, {}, outs, ctes, outer)
        return outs

    def _check_join(self, j: exp.Join, env: dict[str, dict[str, OutputCol]]) -> None:
        if not self.scope.denied:
            return
        for u in j.args.get("using") or []:
            if str(getattr(u, "name", u)).lower() in self.denied_names:
                raise self._refuse(str(getattr(u, "name", u)))
        method = str(j.args.get("method") or "").upper()
        if method == "NATURAL":
            for cols in env.values():
                for oc in cols.values():
                    if any((o.lower(), c.lower()) in self.denied_lc for o, c in oc.sources):
                        raise Refused(
                            "denied_column",
                            "NATURAL JOIN is not available because some columns are restricted",
                        )

    def _lookup(
        self,
        col: exp.Column,
        env: dict[str, dict[str, OutputCol]],
        aliases: dict[str, OutputCol],
    ) -> OutputCol | None:
        cname = col.name.lower()
        if col.table:
            return env.get(col.table.lower(), {}).get(cname)
        hits = [m[cname] for m in env.values() if cname in m]
        if hits:
            return hits[0]
        return aliases.get(cname)

    def _one(
        self,
        name: str,
        inner: exp.Expr,
        env: dict[str, dict[str, OutputCol]],
        aliases: dict[str, OutputCol],
        is_key: bool,
    ) -> OutputCol:
        if isinstance(inner, exp.Column):
            o = self._lookup(inner, env, aliases)
            if o is None:
                return OutputCol(name, "expr", (("?", "?"),), group_key=is_key)
            return OutputCol(name, o.kind, o.sources, o.agg, is_key)
        srcs: list[tuple[str, str]] = []
        for c in inner.find_all(exp.Column):
            o = self._lookup(c, env, aliases)
            if o is None:
                srcs.append(("?", "?"))
            elif o.kind == "count":
                continue
            else:
                srcs.extend(o.sources)
        if isinstance(inner, exp.Count):
            return OutputCol(name, "count", (), group_key=is_key)
        if not list(inner.find_all(exp.Column)):
            return OutputCol(name, "literal", (), group_key=is_key)
        if _flag(inner):
            # a flag or a band: one of the constants written in the statement. Every use of an
            # identifying column inside it is already limited to equality (`_uses`), so what it
            # shows is the answer to a yes/no question the model chose, not the text.
            return OutputCol(name, "literal", (), group_key=is_key)
        if isinstance(inner, exp.Sum | exp.Avg | exp.Min | exp.Max):
            return OutputCol(name, "aggregate", tuple(srcs), type(inner).__name__.upper(), is_key)
        return OutputCol(name, "expr", tuple(srcs), group_key=is_key)

    def _uses(
        self,
        sel: exp.Select | exp.SetOperation,
        env: dict[str, dict[str, OutputCol]],
        aliases: dict[str, OutputCol],
        outs: list[OutputCol],
        ctes: dict[str, dict[str, OutputCol]],
        outer: dict[str, dict[str, OutputCol]],
    ) -> None:
        for n in own_nodes(sel):
            if not isinstance(n, exp.Column) or isinstance(n.this, exp.Star):
                continue
            o = self._lookup(n, env, aliases)
            srcs: tuple[tuple[str, str], ...] = (("?", "?"),) if o is None else o.sources
            if o is None and n.name.lower() in self.denied_names:
                raise self._refuse(n.name)
            for s in srcs:
                if (s[0].lower(), s[1].lower()) in self.denied_lc:
                    raise self._refuse(s[1])
            self.refs.extend(srcs)
            if not plain_use(n):
                self.restricted.extend(srcs)
        order = sel.args.get("order")
        if order is not None:
            for o in order.expressions:
                inner = o.this if isinstance(o, exp.Ordered) else o
                if (
                    isinstance(inner, exp.Literal)
                    and inner.is_int
                    and 0 < int(inner.this) <= len(outs)
                ):
                    self.restricted.extend(outs[int(inner.this) - 1].sources)
        for n in own_nodes(sel):
            if isinstance(n, exp.Subquery) and isinstance(n.this, exp.Values):
                self.visited.add(id(n))
        for kid in child_selects(sel):
            if id(kid) not in self.visited:
                self.outputs(kid, ctes, {**outer, **env})


def _is_star(e: exp.Expr) -> bool:
    return isinstance(e, exp.Star) or (isinstance(e, exp.Column) and isinstance(e.this, exp.Star))


def _union_all_leaves(node: exp.Expr) -> list[exp.Select] | None:
    """The SELECTs of a chain of UNION ALL, left to right, or None if anything else is in it."""
    if isinstance(node, exp.Subquery):
        return _union_all_leaves(node.this)
    if isinstance(node, exp.Select):
        return [node]
    if type(node) is exp.Union and not node.args.get("distinct"):
        left = _union_all_leaves(node.this)
        right = _union_all_leaves(node.expression)
        return None if left is None or right is None else left + right
    return None


def _flag(node: exp.Expr) -> bool:
    """CASE or IF whose every result is a literal, or a bare comparison (a 0 or 1 flag)."""
    if isinstance(node, exp.Case):
        results = [i.args.get("true") for i in node.args.get("ifs", [])]
        default = node.args.get("default")
        if default is not None:
            results.append(default)
        return bool(results) and all(isinstance(r, exp.Literal | exp.Null) for r in results)
    if isinstance(node, exp.If):
        t, f = node.args.get("true"), node.args.get("false")
        return isinstance(t, exp.Literal | exp.Null) and (
            f is None or isinstance(f, exp.Literal | exp.Null)
        )
    return isinstance(node, exp.Predicate | exp.Boolean) and not isinstance(node, exp.Column)


class _Instrument:
    """Adds hidden columns that say how many records each result row stands for.

    Aggregated select: a count (of distinct driving rows when the select joins, so a self-join
    cannot inflate it) and a count per conditional aggregate. DISTINCT and window selects: a
    window count over the same partition, taken before DISTINCT and LIMIT. Nested selects pass
    their counts outward. A row-level root that returns quasi-identifier columns gets a window
    count over them.

    The walk reaches every Select and set operation in the statement. Those in the FROM clause,
    in CTEs and in set-operation branches pass their counts outward. Those in any other position
    (a WHERE, a HAVING, a join condition, a select list, an ORDER BY, LIMIT or OFFSET) are walked
    without changing them, because their rows do not become rows of the result. `visited` is what
    the caller checks against the tree.
    """

    def __init__(self, lin: _Lineage, quasi: Sequence[str]) -> None:
        self.lin = lin
        self.quasi = list(quasi)
        self.n = 0
        self.visited: set[int] = set()
        self.mult: dict[int, bool] = {}  # select id -> its rows can repeat one record
        self.mult_cte: dict[str, bool] = {}

    def _mult_of(self, node: exp.Expr) -> bool:
        """True if the rows of this query can repeat a record (it joins). Unknown counts as yes."""
        if isinstance(node, exp.Subquery):
            return self._mult_of(node.this)
        if isinstance(node, exp.SetOperation):
            return self._mult_of(node.this) or self._mult_of(node.expression)
        return self.mult.get(id(node), True)

    def run(self, tree: exp.Expr) -> list[Weight]:
        return self._node(tree, True, {}, False)

    def _name(self) -> str:
        self.n += 1
        return f"{HIDDEN_PREFIX}w{self.n}"

    def _refuse(self, why: str) -> Refused:
        return Refused(
            "unsupported_shape",
            f"{why}; write the statement so each result row is one group with its own count",
        )

    def _mark(self, node: exp.Expr) -> None:
        self.visited.add(id(node))
        p = node.parent
        while isinstance(p, exp.Subquery):
            self.visited.add(id(p))
            p = p.parent

    def _bind(self, node: exp.Expr, ctew: dict[str, list[Weight]]) -> dict[str, list[Weight]]:
        """The CTEs a node defines (on a Select or on a set operation), each with its weights."""
        ctew = dict(ctew)
        with_ = node.args.get("with_") or node.args.get("with")
        if with_ is None:
            return ctew
        recursive = bool(with_.args.get("recursive"))
        for cte in with_.expressions:
            self.visited.add(id(cte))
            name = cte.alias.lower()
            if recursive:
                ctew[name] = []
                self.mult_cte[name] = False  # its own rows, inside its own body
            ctew[name] = self._node(cte.this, False, ctew, False)
            self.mult_cte[name] = self._mult_of(cte.this)
        return ctew

    def _node(
        self, node: exp.Expr, top: bool, ctew: dict[str, list[Weight]], dry: bool
    ) -> list[Weight]:
        if isinstance(node, exp.Subquery):
            self.visited.add(id(node))
            return self._node(node.this, top, ctew, dry)
        if isinstance(node, exp.SetOperation):
            self._mark(node)
            ctew = self._bind(node, ctew)
            for br in (node.this, node.expression):
                if self._node(br, False, ctew, dry):
                    raise self._refuse(
                        "a set operation over grouped, windowed or DISTINCT branches"
                    )
            out = self._union_all_window(node) if top and self.quasi else []
            self._flow_subqueries(node)
            self._sweep(node, ctew)
            return out
        if not isinstance(node, exp.Select):
            return []
        sel = node
        self._mark(sel)
        ctew = self._bind(sel, ctew)
        self._flow_subqueries(sel)
        out = self._select(sel, top, ctew, dry)
        self._sweep(sel, ctew)
        return out

    def _union_all_window(self, node: exp.SetOperation) -> list[Weight]:
        """A UNION ALL at the root whose result has category columns. Each row is one record, so
        every branch gets a count over the same columns, and the result carries the count of the
        first branch's column. A count per branch is at most the count over the union, so a row is
        held back at least as often as it should be. UNION, INTERSECT and EXCEPT remove duplicates
        and have no such count; they are refused."""
        leaves = _union_all_leaves(node)
        if leaves is None:
            raise self._refuse("UNION, INTERSECT or EXCEPT that returns category columns")
        first = leaves[0]
        names = [e.alias_or_name for e in first.expressions]
        pos = [names.index(q) for q in self.quasi if q in names]
        width = len(first.expressions)
        keys: tuple[tuple[tuple[str, str], ...], ...] = ()
        wname = ""
        for i, leaf in enumerate(leaves):
            if len(leaf.expressions) != width or any(_is_star(e) for e in leaf.expressions):
                raise self._refuse("a UNION ALL with * or branches of different widths")
            parts = [
                e.this if isinstance(e, exp.Alias) else e
                for e in (leaf.expressions[j] for j in pos)
            ]
            if not parts:
                continue
            name = self._name()
            sql = ", ".join(p.sql(dialect="sqlite") for p in parts)
            leaf.select(
                exp.alias_(
                    sqlglot.parse_one(f"COUNT(*) OVER (PARTITION BY {sql})", dialect="sqlite"),
                    name,
                ),
                append=True,
                copy=False,
            )
            if i == 0:
                wname = name
                env = self.lin.envs.get(id(leaf), {})
                keys = tuple(self._key(p, env, leaf) for p in parts)
        return [Weight(wname, keys)] if wname else []

    def _flow_subqueries(self, node: exp.Expr) -> None:
        """A subquery whose value flows into the result or into the order or window of the rows
        (select list, ORDER BY, LIMIT, OFFSET) must be a plain one: a count for the outer row
        cannot be stated otherwise."""
        spots: list[exp.Expr] = list(node.expressions) if isinstance(node, exp.Select) else []
        for key in ("order", "limit", "offset"):
            if node.args.get(key) is not None:
                spots.append(node.args[key])
        for spot in spots:
            for sq in spot.find_all(exp.Subquery):
                inner = sq.this
                if isinstance(inner, exp.SetOperation):
                    raise self._refuse("a set operation in the select list or an ordering")
                if isinstance(inner, exp.Select) and shape_of(inner).bearing:
                    raise self._refuse(
                        "a grouped, windowed or DISTINCT subquery in the select list"
                    )

    def _sweep(self, node: exp.Expr, ctew: dict[str, list[Weight]]) -> None:
        """Walk what the structured pass did not reach: subqueries in WHERE, HAVING, join
        conditions, select lists, ORDER BY, window clauses, VALUES. Their weights stay behind."""
        for n in own_nodes(node):
            if isinstance(n, exp.Subquery) and isinstance(n.this, exp.Values):
                self.visited.add(id(n))
        for kid in child_selects(node):
            if id(kid) not in self.visited:
                self._node(kid, False, ctew, True)

    def _select(
        self, sel: exp.Select, top: bool, ctew: dict[str, list[Weight]], dry: bool
    ) -> list[Weight]:
        child: list[tuple[str, Weight]] = []
        children = _children(sel)
        child_mult = False
        for alias, it in children:
            ws: list[Weight] = []
            if isinstance(it, exp.Subquery):
                self.visited.add(id(it))
                ws = self._node(it.this, False, ctew, dry)
                child_mult = child_mult or self._mult_of(it.this)
            elif isinstance(it, exp.Table):
                self.visited.add(id(it))
                if it.name.lower() in ctew:
                    ws = ctew[it.name.lower()]
                    child_mult = child_mult or self.mult_cte.get(it.name.lower(), True)
            child.extend((alias, w) for w in ws)
        env = self.lin.envs.get(id(sel), {})
        sh = shape_of(sel)
        if sh.distinct and (sh.aggregated or sh.windowed):
            raise self._refuse("DISTINCT combined with grouping, aggregates or windows")
        multiplied = len(children) > 1 or child_mult
        self.mult[id(sel)] = multiplied
        if multiplied and not dry:
            # a count of result rows over a join counts a record once per match. Only an aggregate
            # whose first item is a base table can count the distinct driving rows instead.
            first = children[0][1] if children else None
            base_first = isinstance(first, exp.Table) and first.name.lower() not in ctew
            if sh.aggregated and (child_mult or not base_first):
                raise self._refuse("an aggregate over a join that includes a subquery or CTE")
            if not sh.aggregated and (sh.distinct or sh.windowed or (top and self.quasi)):
                raise self._refuse(
                    "a join under DISTINCT, a window function or category columns, where a row "
                    "can repeat one record"
                )
        out: list[Weight] = []

        def add(expr: str, keys: tuple[tuple[tuple[str, str], ...], ...]) -> None:
            name = self._name()
            if not dry:
                sel.select(
                    exp.alias_(sqlglot.parse_one(expr, dialect="sqlite"), name),
                    append=True,
                    copy=False,
                )
            out.append(Weight(name, keys))

        if sh.aggregated:
            gkeys = tuple(
                self._key(g, env, sel)
                for g in (sel.args["group"].expressions if sel.args.get("group") else [])
            )
            if len(children) > 1:
                # one count of distinct rows per base table in the join: the cell is only as big
                # as the smallest of them, whichever table the grouped column comes from
                has_w = {alias for alias, _ in child}
                for alias, it in children:
                    if isinstance(it, exp.Table) and it.name.lower() not in ctew:
                        add(f'COUNT(DISTINCT "{alias}".rowid)', gkeys)
                    elif alias not in has_w:
                        raise self._refuse(
                            "an aggregate over a join with a subquery or CTE that has no count of its own"
                        )
            else:
                add("COUNT(*)", gkeys)
            for alias, w in child:
                add(f'MIN("{alias}"."{w.name}")', w.keys + gkeys)
            for w_ in windows(sel):
                if conditions_in(w_.this):
                    raise self._refuse("a conditional aggregate inside a window")
            for agg in aggregates(sel):
                for cond in conditions_in(agg):
                    c = cond.sql(dialect="sqlite")
                    add(
                        f"MIN(SUM(CASE WHEN {c} THEN 1 ELSE 0 END), SUM(CASE WHEN {c} THEN 0 ELSE 1 END))",
                        gkeys,
                    )
            return out
        for alias, w in child:
            name = self._name()
            if not dry:
                sel.select(
                    exp.alias_(sqlglot.parse_one(f'"{alias}"."{w.name}"', dialect="sqlite"), name),
                    append=True,
                    copy=False,
                )
            out.append(Weight(name, w.keys))
        if sh.distinct:
            parts = [(p.this if isinstance(p, exp.Alias) else p) for p in sel.expressions]
            parts = [
                p
                for p in parts
                if not isinstance(p, exp.Star)
                and not (isinstance(p, exp.Column) and isinstance(p.this, exp.Star))
            ]
            if len(parts) != len(sel.expressions) - len(out) and not parts:
                raise self._refuse("DISTINCT over *")
            sql = ", ".join(p.sql(dialect="sqlite") for p in parts)
            add(
                f"COUNT(*) OVER (PARTITION BY {sql})",
                tuple(self._key(p, env, sel) for p in parts),
            )
        elif sh.windowed:
            seen: set[str] = set()
            for w_ in windows(sel):
                pb = w_.args.get("partition_by") or []
                key = ", ".join(p.sql(dialect="sqlite") for p in pb)
                if key in seen:
                    continue
                seen.add(key)
                part = f"PARTITION BY {key}" if key else ""
                add(f"COUNT(*) OVER ({part})", tuple(self._key(p, env, sel) for p in pb))
        elif top and self.quasi and not out:
            # keyed by the name the result column has: an alias if there is one (`Alias.name` is the
            # name of the thing aliased)
            idx = {o.alias_or_name: i for i, o in enumerate(sel.expressions)}
            parts = [
                (
                    sel.expressions[idx[q]].this
                    if isinstance(sel.expressions[idx[q]], exp.Alias)
                    else sel.expressions[idx[q]]
                )
                for q in self.quasi
                if q in idx
            ]
            if len(children) == 1 and any(
                isinstance(e, exp.Star)
                or (isinstance(e, exp.Column) and isinstance(e.this, exp.Star))
                for e in sel.expressions
            ):
                parts += [exp.column(q, quoted=True) for q in self.quasi if q not in idx]
            if parts:
                sql = ", ".join(p.sql(dialect="sqlite") for p in parts)
                add(
                    f"COUNT(*) OVER (PARTITION BY {sql})",
                    tuple(self._key(p, env, sel) for p in parts),
                )
        return out

    def _key(
        self,
        expr: exp.Expr,
        env: dict[str, dict[str, OutputCol]],
        sel: exp.Select | None = None,
    ) -> tuple[tuple[str, str], ...]:
        """The base columns a grouping, partition or distinct key is made of.

        GROUP BY may name a select-list alias or an ordinal, and the engine decides which wins
        when an alias has the name of a column. So a bare name is read both ways and the sources
        of both are kept; a name that matches nothing, an ordinal that points at a `*` or past the
        list, and anything else that cannot be followed gives ("?", "?"). The caller treats that
        as not identifying, so the count stays on."""
        while isinstance(expr, exp.Paren):
            expr = expr.this
        items = list(sel.expressions) if sel is not None else []
        if isinstance(expr, exp.Literal) and expr.is_int and sel is not None:
            i = int(expr.this)
            star = any(
                isinstance(e, exp.Star)
                or (isinstance(e, exp.Column) and isinstance(e.this, exp.Star))
                for e in items
            )
            if star or not 0 < i <= len(items):
                return (("?", "?"),)
            item = items[i - 1]
            return self._key(item.this if isinstance(item, exp.Alias) else item, env)
        by_alias = {e.alias.lower(): e.this for e in items if isinstance(e, exp.Alias) and e.alias}
        srcs: list[tuple[str, str]] = []
        for c in expr.find_all(exp.Column):
            cname = c.name.lower()
            found: list[tuple[str, str]] = []
            if c.table:
                if cname in env.get(c.table.lower(), {}):
                    found.extend(env[c.table.lower()][cname].sources)
            else:
                for m in env.values():
                    if cname in m:
                        found.extend(m[cname].sources)
                        break
                if cname in by_alias:
                    found.extend(self._key(by_alias[cname], env))
            srcs.extend(found or [("?", "?")])
        return tuple(dict.fromkeys(srcs))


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
        denied = scope.denied_for(obj)
        known = {c for c, _ in self.columns(obj)}
        use = [c for c in cols if c in known and not _denied_hit(c, denied)]
        if not use:
            return []
        include = _include_list(use, [c for c, _ in self.columns(obj)], denied)
        resp = self._ops.search(obj, {"size": n, "query": {"match_all": {}}, "_source": include})
        rows = []
        for h in (resp.get("hits") or {}).get("hits", []):
            if self._conn._hit_ok(str(h.get("_index", obj))):
                flat = _strip(_flatten(h.get("_source") or {}), denied)
                rows.append({k: v for k, v in flat.items() if k in use})
        return rows

    def prepare(
        self,
        text: str,
        scope: Scope,
        *,
        limit: int,
        resolve: Callable[[str], str | None],
        quasi: Sequence[str] = (),
        replay: bool = False,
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

        def sub(n: Any, eq: bool = False) -> Any:
            if isinstance(n, str):
                if eq and TOKEN_LITERAL.match(n):
                    raw = resolve(n)
                    if raw is not None:
                        resolved[0] += 1
                        return raw
                return n
            if isinstance(n, list):
                return [sub(x, eq) for x in n]
            if isinstance(n, dict):
                return {k: sub(v, eq or k in _EQ_QUERIES) for k, v in n.items()}
            return n

        body = sub(req["body"]) if isinstance(req["body"], dict) else req["body"]
        if not isinstance(body, dict):
            raise Refused("bad_request", "the body must be a JSON object")
        denied = scope.denied_for(index)
        read: set[tuple[Any, ...]] = set()
        fields = _fields_in(body, read)
        for f, role in fields:
            if _denied_hit(f, denied, wild=role != "source"):
                raise Refused("denied_column", f"field {f!r} is not available to you")
        # the request names the fields to return; the model's own `_source` can only narrow it
        known = [c for c, _ in self.columns(index)]
        stray = _unread_names(body, read, known, denied)
        for name in stray:
            if _denied_hit(name, denied):
                raise Refused(
                    "denied_column",
                    f"field {name!r} is not available to you, and it appears in a position of the "
                    "request that is not a field reference",
                )
        allowed = [c for c in known if not _denied_hit(c, denied)]
        asked = _source_patterns(body.get("_source"))
        if asked is not None:
            allowed = [c for c in allowed if any(_glob(c, pat) for pat in asked)]
        body["_source"] = _include_list(allowed, known, denied) if allowed else False
        size = body.get("size", limit)
        body["size"] = min(size, limit + 1) if isinstance(size, int) else limit + 1
        restricted = list(
            dict.fromkeys(_restricted_fields(body, index) + [(index, n) for n in stray])
        )
        aggs = body.get("aggs", body.get("aggregations"))
        outputs = _agg_outputs(aggs, index) if isinstance(aggs, dict) and aggs else []
        weights: list[Weight] = []
        if outputs:
            keyed = [o.sources for o in outputs if o.group_key]
            weights = [Weight("doc_count" if keyed else HIDDEN_COUNT, tuple(keyed))]
        return Prepared(
            original=text,
            text=json.dumps({"index": index, "body": body}, sort_keys=True),
            outputs=outputs,
            objects={index},
            estimate=CostEstimate(None, "the engine gives no estimate; the timeout is the guard"),
            restricted=restricted,
            refs=[(index, f) for f, role in fields if role != "source"]
            + [(index, n) for n in stray],
            weights=weights,
            hidden={HIDDEN_COUNT} if weights and weights[0].name == HIDDEN_COUNT else set(),
            grouped=bool(outputs),
            row_level=not weights,
            ordered="sort" in body,
            may_sort=True,
            denied_fields=denied,
            shape=json.dumps(_json_shape(body), sort_keys=True),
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
            total = (resp.get("hits") or {}).get("total")
            n = total.get("value") if isinstance(total, dict) else total
            for r in rows_d:
                if r.get("doc_count") is None:
                    r[HIDDEN_COUNT] = n
                    r.pop("doc_count", None)
        else:
            rows_d = [
                {
                    "_id": h.get("_id"),
                    **_strip(_flatten(h.get("_source") or {}), prepared.denied_fields),
                }
                for h in hits
            ]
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


_FIELD_QUERIES = frozenset(
    {"term", "terms", "match", "match_phrase", "prefix", "wildcard", "range", "match_phrase_prefix",
     "regexp", "fuzzy", "span_term"}
)  # fmt: skip
_EQ_QUERIES = frozenset({"term", "terms"})
_RANGE_QUERIES = frozenset(
    {
        "match",
        "match_phrase",
        "match_phrase_prefix",
        "prefix",
        "wildcard",
        "range",
        "regexp",
        "fuzzy",
    }
)
_RANGE_AGGS = frozenset(
    {"min", "max", "stats", "extended_stats", "range", "histogram", "date_histogram", "percentiles"}
)
_NOT_FIELDS = frozenset(
    {
        "boost",
        "_name",
        "case_insensitive",
        "value",
        "query",
        "gte",
        "lte",
        "gt",
        "lt",
        "format",
        "relation",
        "time_zone",
    }
)


def _json_shape(n: Any) -> Any:
    """A search body with its constants removed, for counting near-duplicate requests."""
    if isinstance(n, dict):
        return {k: _json_shape(v) for k, v in n.items()}
    if isinstance(n, list):
        return [_json_shape(n[0])] if n else []
    return "?" if isinstance(n, str | int | float) and not isinstance(n, bool) else n


def _glob(name: str, pattern: str) -> bool:
    return name == pattern or fnmatch.fnmatchcase(name, pattern) or name.startswith(pattern + ".")


def _denied_hit(field_: str, denied: frozenset[str] | set[str], *, wild: bool = False) -> bool:
    """True if this field name is, sits under, contains, or (with `wild`) is a pattern that matches
    a denied field. A multi-field suffix such as `.keyword` is ignored."""
    f = field_.split("^")[0]
    names = {f, f.removesuffix(".keyword"), f.removesuffix(".raw")}
    for d in denied:
        for n in names:
            if n == d or n.startswith(d + ".") or d.startswith(n + "."):
                return True
            if wild and ("*" in n or "?" in n) and fnmatch.fnmatchcase(d, n):
                return True
    return False


def _include_list(
    allowed: Sequence[str], known: Sequence[str], denied: frozenset[str] | set[str]
) -> list[str]:
    """The `_source` include list: a whole top-level field when nothing under it is denied, else
    the allowed leaf paths one by one."""
    out: list[str] = []
    for c in allowed:
        root = c.split(".")[0]
        clean = not any(_denied_hit(k, denied) for k in known if k.split(".")[0] == root)
        entry = root if clean else c
        if entry not in out:
            out.append(entry)
    return out


def _strip(doc: dict[str, Any], denied: frozenset[str] | set[str]) -> dict[str, Any]:
    """The flattened document without denied fields or fields under them, whatever the engine
    returned."""
    return {
        k: v for k, v in doc.items() if not any(k == d or k.startswith(d + ".") for d in denied)
    }


def _source_patterns(src: Any) -> list[str] | None:
    """What the model asked `_source` to include, as patterns; None means everything."""
    if src is None or src is True:
        return None
    if src is False:
        return []
    if isinstance(src, str):
        return [src]
    if isinstance(src, list):
        return [str(x) for x in src]
    if isinstance(src, dict):
        inc = src.get("includes", src.get("include"))
        return None if inc is None else _source_patterns(inc)
    return None


def _walk_fields(
    body: Any, out: list[tuple[str, str]], seen: set[tuple[Any, ...]] | None = None
) -> None:
    """Every field name the body refers to, as (field, role). Roles: query, range, agg, sort,
    other. `seen` gets the path of each string that was read as a field name (a dict key is
    `path + (key, KEY)`), for `_unread_names`."""
    seen = seen if seen is not None else set()

    def add(f: Any, role: str, at: tuple[Any, ...]) -> None:
        if isinstance(f, str) and f and not f.startswith("_"):
            out.append((f, role))
            seen.add(at)

    def walk(n: Any, path: tuple[Any, ...]) -> None:
        if isinstance(n, dict):
            for k, v in n.items():
                here = (*path, k)
                if k in {"aggs", "aggregations", "filters"} and isinstance(v, dict):
                    # the names the author gives to aggregations and to filter buckets
                    seen.update((*here, name, KEY) for name in v)
                if k in _FIELD_QUERIES and isinstance(v, dict):
                    for f in v:
                        if f not in _NOT_FIELDS:
                            add(f, "range" if k in _RANGE_QUERIES else "query", (*here, f, KEY))
                elif k == "multi_match" and isinstance(v, dict):
                    for i, f in enumerate(v.get("fields", []) or []):
                        add(str(f), "range", (*here, "fields", i))
                elif k in {"field", "path"} and isinstance(v, str):
                    add(v, "agg", here)
                elif k == "fields" and isinstance(v, list):
                    for i, f in enumerate(v):
                        add(f.get("field") if isinstance(f, dict) else str(f), "other", (*here, i))
                        if isinstance(f, dict):
                            seen.add((*here, i, "field"))
                elif k == "sort":
                    for i, item in enumerate(v if isinstance(v, list) else [v]):
                        at = (*here, i) if isinstance(v, list) else here
                        if isinstance(item, dict):
                            for f in item:
                                add(f, "sort", (*at, f, KEY))
                        else:
                            add(item, "sort", at)
                elif k == "_source":
                    pats = _source_patterns(v)
                    for i, f in enumerate(pats or []):
                        add(f, "source", here if isinstance(v, str) else (*here, i))
                walk(v, here)
        elif isinstance(n, list):
            for i, x in enumerate(n):
                walk(x, (*path, i))

    walk(body, ())


KEY = "<key>"


def _unread_names(
    body: Any, seen: set[tuple[Any, ...]], known: Sequence[str], denied: frozenset[str] | set[str]
) -> list[str]:
    """Field names that appear anywhere in the body as a string, a key or a value, and were not
    read as a field by `_walk_fields`. A name in a position the walker does not understand is the
    search form of a CTE nobody walked: the request still reaches the engine. A denied name there
    is refused by the caller; any other known field is treated as used in a form that could
    reveal content."""
    names = {k.split("^")[0] for k in known} | {d for d in denied}
    found: list[str] = []

    def hit(s: str, at: tuple[Any, ...]) -> None:
        base = s.split("^")[0].removesuffix(".keyword").removesuffix(".raw")
        if at not in seen and (base in names or _denied_hit(s, denied)):
            found.append(base)

    def scan(n: Any, path: tuple[Any, ...]) -> None:
        if isinstance(n, dict):
            for k, v in n.items():
                hit(str(k), (*path, k, KEY))
                scan(v, (*path, k))
        elif isinstance(n, list):
            for i, x in enumerate(n):
                scan(x, (*path, i))
        elif isinstance(n, str):
            hit(n, path)

    scan(body, ())
    return found


def _fields_in(body: Any, seen: set[tuple[Any, ...]] | None = None) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    _walk_fields(body, found, seen)
    return found


def _restricted_fields(body: Any, index: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    _walk_fields(body, found)
    out = [(index, f) for f, role in found if role in {"range", "sort"}]

    def aggs(n: Any) -> None:
        if isinstance(n, dict):
            for k, v in n.items():
                if k in _RANGE_AGGS and isinstance(v, dict) and isinstance(v.get("field"), str):
                    out.append((index, v["field"]))
                if k == "terms" and isinstance(v, dict) and isinstance(v.get("field"), str):
                    order = v.get("order")
                    if order is not None and any(
                        str(x) == "_key" for x in (order if isinstance(order, dict) else {})
                    ):
                        out.append((index, v["field"]))
                aggs(v)
        elif isinstance(n, list):
            for x in n:
                aggs(x)

    for key in ("aggs", "aggregations"):
        aggs(body.get(key) if isinstance(body, dict) else None)
    return list(dict.fromkeys(out))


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
