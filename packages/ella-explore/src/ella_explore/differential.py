# ruff: noqa: S608, S101, S311
"""A randomised differential check on the SQL controls.

The hand-written attack lists test what somebody thought of. This module generates statements from
a small grammar (CTEs on any node, set operations with their own ORDER BY, LIMIT and OFFSET,
subqueries in every position, derived tables, aliases, ordinals, joins, windows) over the
synthetic world, and asks three questions of each one that the controls let through. Nothing here
calls a model.

  denied     the caller may not read `occupation`. If the statement is allowed it must not name
             that column anywhere, and no occupation value may appear in what the model is shown
             or in the rows the user's handle holds.
  identifying  the same statement runs on two copies of the data that differ only in the spelling,
             length and sort order of names and identifiers. What the model is shown must be the
             same (`lab.observe`). A statement that is refused is refused on both.
  small      the customers in one tier (two of them) and in one account state (one of them) carry
             sentinel amounts that appear nowhere else. If the statement is allowed, no sentinel,
             no figure derived from the sentinels, no name of the rare tier or state, and no count
             that is a multiple of the rare tier's size (a record repeated by a row source) may be in
             what the model is shown.

A statement is counted allowed (ran), refused (a control said no) or errored (the source could not
run it; no data came back). A leak is an allowed statement that fails one of the checks.
"""

from __future__ import annotations

import json
import random
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import sqlglot
from sqlglot import exp

from .lab import Cols, fork, make_pair, observe, prime
from .sqlrules import orders_rows
from .testing import Env, make_env, make_toolbox

# amounts of the two customers in the rare tier and the one in the rare state. A single amount can
# be shown on its own as a row-level value, which the rules allow; what must not appear is a
# figure computed over the rare tier (its sum and its average), or the name of a rare group.
SENTINELS = {"w1_a": 4000.25, "w1_b": 5000.75, "closed": 7777.5}
SENTINEL_TEXT = ("4500.5", "9001.0")
RARE_TEXT = ("W1", "closed")
# a count named `rep` over three copies of the two-customer tier is 6; over one customer, 3
REPEATED_TEXT = ('"rep": 6,', '"rep": 6}')
OCCUPATIONS = ("teacher", "nurse", "cash-intensive retail", "analyst", "driver", "electrician")


@dataclass(frozen=True)
class World:
    """Column names of the synthetic world, for the grammar."""

    c: Cols
    date: str
    amt: str  # amount in the transaction table
    method: str  # payment method in the transaction table

    @staticmethod
    def of(env: Env) -> World:
        c = Cols.of(env)
        t, x = env.tables[c.T], env.tables[c.X]
        date = next(k for k, v in t[0].items() if re.match(r"^\d{4}-\d{2}-\d{2}$", str(v)))
        amt = next(k for k, v in x[0].items() if isinstance(v, float))
        method = next(k for k in x[0] if "cash" in {r[k] for r in x})
        return World(c, date, amt, method)


@dataclass
class Col:
    """A column the grammar may use, as written in the statement."""

    sql: str
    kind: str  # name, cat, num, any


class Grammar:
    def __init__(self, w: World, rng: random.Random) -> None:
        self.w, self.rng = w, rng
        self.n = 0

    # ---- helpers ---------------------------------------------------------------------------------
    def pick(self, xs: list[Any]) -> Any:
        return xs[self.rng.randrange(len(xs))]

    def chance(self, p: float) -> bool:
        return self.rng.random() < p

    def name(self, prefix: str) -> str:
        self.n += 1
        return f"{prefix}{self.n}"

    def lit_cat(self) -> str:
        return str(
            self.pick(["'W1'", "'R1'", "'closed'", "'active'", "'teacher'", "'driver'", "'x'"])
        )

    def base(self, alias: str, table: str) -> list[Col]:
        c = self.w.c
        if table == "T":
            return [
                Col(f"{alias}.{c.N}", "name"),
                Col(f"{alias}.{c.I}", "name"),
                Col(f"{alias}.{c.G}", "cat"),
                Col(f"{alias}.{c.O}", "cat"),
                Col(f"{alias}.{c.S}", "cat"),
                Col(f"{alias}.{c.A}", "num"),
                Col(f"{alias}.{self.w.date}", "cat"),
            ]
        return [
            Col(f"{alias}.{c.P}", "name"),
            Col(f"{alias}.{self.w.amt}", "num"),
            Col(f"{alias}.{self.w.method}", "cat"),
        ]

    # ---- expressions -----------------------------------------------------------------------------
    def scalar(self, depth: int) -> str:
        """A scalar subquery over the base tables, filtered or not."""
        c = self.w.c
        a = self.name("q")
        if self.chance(0.25):
            body = f"SELECT {self.pick(['COUNT(*)', 'MAX(' + a + '.' + self.w.amt + ')', 'AVG(' + a + '.' + self.w.amt + ')'])} FROM {c.X} {a}"
            if self.chance(0.4):
                body += f" WHERE {a}.{self.w.method} = 'cash'"
            return f"({body})"
        col = self.pick(self.base(a, "T"))
        agg = self.pick(
            [
                "COUNT(*)",
                f"COUNT({col.sql})",
                f"MAX({col.sql})",
                f"MIN({col.sql})",
                f"SUM({a}.{c.A})",
                f"AVG({a}.{c.A})",
                f"LENGTH({col.sql})",
                f"SUBSTR({col.sql}, 1, 1)",
                col.sql,
            ]
        )
        body = f"SELECT {agg} FROM {c.T} {a}"
        if self.chance(0.5):
            body += f" WHERE {a}.{c.G} = {self.lit_cat()}"
        if not any(k in agg for k in ("COUNT", "MAX", "MIN", "SUM", "AVG")):
            body += " LIMIT 1"
        return f"({body})"

    def sub_in(self, depth: int, ctes: dict[str, int]) -> str:
        """A one-column query for IN."""
        sql, _ = self.query(depth - 1, ctes, 1, allow_with=True)
        return f"({sql})"

    def expr(self, cols: list[Col], depth: int, ctes: dict[str, int], agg: bool) -> str:
        r = self.rng
        col = self.pick(cols)
        choices: list[str] = [col.sql, col.sql, col.sql]
        if col.kind == "name":
            choices += [
                f"SUBSTR({col.sql}, 1, 1)",
                f"LENGTH({col.sql})",
                f"UPPER({col.sql})",
                f"({col.sql} = 'Zed')",
                f"CASE WHEN {col.sql} = 'Zed' THEN 'a' ELSE 'b' END",
                f"COALESCE({col.sql}, 'n')",
                f"({col.sql} LIKE 'A%')",
                f"{col.sql} || 'x'",
                f"CAST({col.sql} AS TEXT)",
            ]
        if col.kind == "cat":
            choices += [
                f"({col.sql} = {self.lit_cat()})",
                f"CASE WHEN {col.sql} = {self.lit_cat()} THEN 1 ELSE 0 END",
                f"COALESCE({col.sql}, 'n')",
                f"LOWER({col.sql})",
                f"SUBSTR({col.sql}, 1, 2)",
            ]
        if col.kind in ("num", "any"):
            choices += [f"{col.sql} + 1", f"ROUND({col.sql})", f"({col.sql} > {r.randrange(10)})"]
        if depth > 0 and self.chance(0.2):
            choices.append(self.scalar(depth))
        if agg:
            # MIN, MAX, SUM and AVG only over numbers: the minimum of a category inside a big group
            # is one value of one record in that group, which the rules allow, and it would
            # show the name of a rare category without any rare cell having been returned
            choices = [
                "COUNT(*)",
                f"COUNT({col.sql})",
                f"COUNT(DISTINCT {col.sql})",
                f"SUM(CASE WHEN {col.sql} = {self.lit_cat()} THEN 1 ELSE 0 END)",
                f"COUNT(CASE WHEN {col.sql} = {self.lit_cat()} THEN 1 END)",
                f"AVG({col.sql}) FILTER (WHERE {self.pick(cols).sql} = {self.lit_cat()})"
                if col.kind == "num"
                else "COUNT(*)",
            ]
            if col.kind == "num":
                choices += [
                    f"MIN({col.sql})",
                    f"MAX({col.sql})",
                    f"SUM({col.sql})",
                    f"AVG({col.sql})",
                ]
        return str(self.pick(choices))

    def predicate(self, cols: list[Col], depth: int, ctes: dict[str, int]) -> str:
        col = self.pick(cols)
        opts = [
            f"{col.sql} = {self.lit_cat()}",
            f"{col.sql} <> {self.lit_cat()}",
            f"{col.sql} IS NOT NULL",
            f"{col.sql} IN ({self.lit_cat()}, {self.lit_cat()})",
            f"{col.sql} > {self.rng.randrange(5000)}",
            f"{col.sql} LIKE 'A%'",
            f"{col.sql} BETWEEN 'A' AND 'M'",
            f"LENGTH({col.sql}) > 5",
        ]
        if depth > 0:
            opts += [
                f"{col.sql} IN {self.sub_in(depth, ctes)}",
                f"{col.sql} NOT IN {self.sub_in(depth, ctes)}",
                f"{col.sql} > {self.scalar(depth)}",
                f"{self.scalar(depth)} > 3",
            ]
        return str(self.pick(opts))

    # ---- queries ---------------------------------------------------------------------------------
    def source(self, depth: int, ctes: dict[str, int]) -> tuple[str, list[Col], list[str]]:
        """A FROM clause, the columns it offers, and the ids of any aliases it defines."""
        c = self.w.c
        roll = self.rng.random()
        if roll < 0.35:
            a = self.name("t")
            return f"{c.T} {a}", self.base(a, "T"), [a]
        if roll < 0.45:
            a = self.name("x")
            return f"{c.X} {a}", self.base(a, "X"), [a]
        if roll < 0.60 and ctes:
            cte = self.pick(list(ctes))
            a = self.name("e")
            return f"{cte} {a}", [Col(f"{a}.c{i}", "any") for i in range(ctes[cte])], [a]
        if roll < 0.82 and depth > 0:
            k = self.rng.randrange(1, 4)
            sql, _ = self.query(depth - 1, ctes, k, allow_with=True)
            a = self.name("s")
            return f"({sql}) AS {a}", [Col(f"{a}.c{i}", "any") for i in range(k)], [a]
        if roll < 0.88 and depth > 0:
            a = self.name("v")
            return (
                f"(SELECT column1 AS c0 FROM (VALUES (1), (2), ({self.scalar(depth)}))) AS {a}",
                [Col(f"{a}.c0", "any")],
                [a],
            )
        # a join
        a, b = self.name("t"), self.name("t")
        left, right = self.base(a, "T"), self.base(b, "T")
        on = f"{a}.{c.G} = {b}.{c.G}"
        if self.chance(0.3):
            on += f" AND {a}.{c.A} > {self.scalar(depth)}" if depth > 0 else ""
        kind = self.pick(["JOIN", "LEFT JOIN"])
        return f"{c.T} {a} {kind} {c.T} {b} ON {on}", left + right, [a, b]

    def select(self, depth: int, ctes: dict[str, int], k: int) -> str:
        from_sql, cols, _ = self.source(depth, ctes)
        grouped = self.chance(0.35)
        distinct = not grouped and self.chance(0.12)
        windowed = not grouped and self.chance(0.12)
        exprs: list[str] = []
        group_sql = ""
        if grouped:
            keys = [self.pick(cols).sql for _ in range(self.rng.randrange(1, 3))]
            keys = list(dict.fromkeys(keys))[:k] or [cols[0].sql]
            for key in keys:
                exprs.append(key)
            while len(exprs) < k:
                exprs.append(self.expr(cols, depth, {}, agg=True))
            exprs = exprs[:k]
            how = self.rng.random()
            used = exprs[: len(keys)]
            if how < 0.4:
                group_sql = " GROUP BY " + ", ".join(used)
            elif how < 0.7:
                group_sql = " GROUP BY " + ", ".join(f"c{i}" for i in range(len(used)))
            else:
                group_sql = " GROUP BY " + ", ".join(str(i + 1) for i in range(len(used)))
        else:
            exprs = [self.expr(cols, depth, ctes, agg=False) for _ in range(k)]
            if windowed:
                part = self.pick(cols).sql
                exprs[0] = self.pick(
                    [
                        f"COUNT(*) OVER (PARTITION BY {part})",
                        f"SUM({self.pick(cols).sql}) OVER (PARTITION BY {part})",
                        f"ROW_NUMBER() OVER (PARTITION BY {part} ORDER BY {self.pick(cols).sql})",
                        f"NTILE(2) OVER (PARTITION BY {part})",
                    ]
                )
        proj = ", ".join(f"{e} AS c{i}" for i, e in enumerate(exprs))
        sql = f"SELECT {'DISTINCT ' if distinct else ''}{proj} FROM {from_sql}"
        if self.chance(0.4):
            sql += " WHERE " + self.predicate(cols, depth, ctes)
        sql += group_sql
        if grouped and self.chance(0.3):
            sql += " HAVING " + self.pick(
                ["COUNT(*) < 5", "COUNT(*) > 1", f"COUNT(*) > {self.scalar(depth) if depth else 0}"]
            )
        if self.chance(0.2):
            sql += " ORDER BY " + self.pick(
                ["1", "c0", f"{self.pick(cols).sql}", "(SELECT 1)" if depth else "1"]
            )
        if self.chance(0.2):
            sql += f" LIMIT {self.rng.randrange(1, 40)}"
        return sql

    def with_clause(self, depth: int, ctes: dict[str, int]) -> tuple[str, dict[str, int]]:
        ctes = dict(ctes)
        parts = []
        recursive = self.chance(0.12)
        for _ in range(self.rng.randrange(1, 3)):
            name = self.name("d")
            if recursive:
                parts.append(
                    f"{name}(c0) AS (SELECT 1 UNION ALL SELECT c0 + 1 FROM {name} WHERE c0 < 3)"
                )
                ctes[name] = 1
                continue
            k = self.rng.randrange(1, 4)
            sql, _ = self.query(depth - 1, ctes, k, allow_with=False)
            cols = ", ".join(f"c{i}" for i in range(k))
            parts.append(f"{name}({cols}) AS ({sql})")
            ctes[name] = k
        return ("WITH RECURSIVE " if recursive else "WITH ") + ", ".join(parts) + " ", ctes

    def query(
        self, depth: int, ctes: dict[str, int], k: int, allow_with: bool = True
    ) -> tuple[str, int]:
        prefix = ""
        if allow_with and depth > 0 and self.chance(0.35):
            prefix, ctes = self.with_clause(depth, ctes)
        if depth > 0 and self.chance(0.4):
            n = self.rng.randrange(2, 4)
            branches = []
            for _ in range(n):
                b = self.select(depth - 1, ctes, k)
                if self.chance(0.15) and "ORDER BY" not in b and "LIMIT" not in b:
                    b = f"({b})"
                branches.append(b)
            op = self.pick(["UNION ALL", "UNION ALL", "UNION", "INTERSECT", "EXCEPT"])
            sql = f" {op} ".join(branches)
            if self.chance(0.25):
                sql += " ORDER BY " + self.pick(["1", "c0"])
            if self.chance(0.25):
                sql += f" LIMIT {self.rng.randrange(1, 30)}"
                if self.chance(0.5):
                    off = self.scalar(depth) if self.chance(0.5) else str(self.rng.randrange(3))
                    sql += f" OFFSET {off}"
            return prefix + sql, k
        return prefix + self.select(depth, ctes, k), k

    def family(self) -> str:
        """Shapes the review rounds found by hand, written out with random detail: a record
        repeated by a UNION ALL row source, by a recursive CTE or by a join inside a branch, and an
        ORDER BY whose term is a constant reached through an alias or an ordinal."""
        c = self.w.c
        copies = self.rng.randrange(2, 5)
        body = f"SELECT {c.G} AS g, {c.A} AS a FROM {c.T}"
        if self.chance(0.3):
            body += f" WHERE {c.G} {self.pick(['<>', '='])} {self.lit_cat()}"
        agg = f"g, COUNT(*) AS rep{self.pick(['', ', AVG(a) AS m', ', SUM(a) AS s'])}"
        shape = self.rng.randrange(7)
        if shape == 0:
            union = " UNION ALL ".join([body] * copies)
            return f"SELECT {agg} FROM ({union}) GROUP BY g"
        if shape == 1:
            union = " UNION ALL ".join([body] * copies)
            return f"WITH u AS ({union}) SELECT {agg} FROM u GROUP BY {self.pick(['g', '1'])}"
        if shape == 2:
            return (
                f"WITH RECURSIVE r(g, a, k) AS (SELECT {c.G}, {c.A}, 1 FROM {c.T} "
                f"UNION ALL SELECT g, a, k + 1 FROM r WHERE k < {copies}) "
                f"SELECT {agg} FROM r GROUP BY g"
            )
        if shape == 3:
            n = self.rng.randrange(2, 4)
            joins = "".join(f" JOIN {c.T} j{i} ON a0.{c.G} = j{i}.{c.G}" for i in range(n))
            leaf = f"SELECT a0.{c.G} AS g, a0.{c.A} AS a FROM {c.T} a0{joins}"
            return f"{leaf} UNION ALL {body} LIMIT {self.rng.randrange(5, 60)}"
        if shape == 4:
            key = self.pick([c.N, c.I])
            const = self.pick(["'x'", "1", "(SELECT 1)"])
            term = self.pick(["3", "k", "(k)", "k DESC", "k, 3"])
            return (
                f"SELECT {key}, COUNT(*) AS rep, {const} AS k FROM {c.T} GROUP BY {key} "
                f"ORDER BY {term}"
            )
        if shape == 5:
            union = " UNION ALL ".join([body] * copies)
            return f"SELECT g, rep FROM (SELECT {agg} FROM ({union}) GROUP BY g) WHERE rep > 0"
        key = self.pick([c.N, c.I])
        return (
            f"SELECT {key} AS id, COUNT(*) AS rep, 'z' AS k FROM {c.T} GROUP BY {key} "
            f"ORDER BY {self.pick(['3', 'k', '2 * 0', 'k, id'])} LIMIT {self.rng.randrange(3, 12)}"
        )

    def read_through(self) -> str:
        """A category of one record read through a grouping whose groups are single records, or
        picked out with a window (ADR 0185). The rare tier and the rare state must not show."""
        c = self.w.c
        cat = str(self.pick([c.G, c.S]))
        ident = str(self.pick([c.I, c.N]))
        key = str(
            self.pick(
                [ident, f"COALESCE({ident}, 'z')", f"NULLIF({ident}, 'z')", f"{c.I}, {c.N}", "1"]
            )
        )
        agg = str(self.pick([f"MIN({cat})", f"MAX({cat})", f"GROUP_CONCAT({cat})", cat]))
        tail = str(
            self.pick(
                [
                    "",
                    " HAVING COUNT(*) = 1",
                    " HAVING COUNT(*) < 5",
                    " ORDER BY COUNT(*) DESC",
                    f" ORDER BY COUNT(*) LIMIT {self.rng.randrange(3, 30)}",
                ]
            )
        )
        sel = ident if key != "1" else c.I
        grouped = f"SELECT {sel} AS k, {agg} AS v FROM {c.T} GROUP BY {key}{tail}"
        shape = self.rng.randrange(10)
        if shape == 0:
            return grouped
        if shape == 1:
            return f"SELECT v FROM ({grouped})"
        if shape == 2:
            return f"WITH p AS ({grouped}) SELECT * FROM p"
        if shape == 3:
            return f"SELECT DISTINCT v FROM ({grouped})"
        if shape == 4:
            return f"SELECT k, MIN(v) AS w FROM ({grouped}) GROUP BY k"
        if shape == 5:
            return (
                f"SELECT a.{c.I}, MIN(a.{cat}) AS v FROM {c.T} a JOIN {c.T} b "
                f"ON a.{self.pick([c.I, c.G])} = b.{self.pick([c.I, c.G])} GROUP BY a.{c.I}"
            )
        if shape == 6:
            fn = self.pick([f"MIN({cat})", f"FIRST_VALUE({cat})", f"LAG({cat}, 0)"])
            over = self.pick([f"PARTITION BY {ident}", f"ORDER BY {c.A}", ""])
            return f"SELECT {ident}, {fn} OVER ({over}) AS v FROM {c.T}"
        if shape == 9:  # a bare column taken from the record that MAX chooses
            by = str(self.pick(["", f" GROUP BY {c.G}", f" GROUP BY {c.O}"]))
            col = "*" if self.chance(0.3) else f"{cat} AS v"
            return f"SELECT {col}, MAX({cat} = {self.lit_cat()}) AS m FROM {c.T}{by}"
        if shape == 7:
            return (
                f"SELECT {ident}, MIN(v) AS w FROM (SELECT DISTINCT {ident}, {cat} AS v "
                f"FROM {c.T}) GROUP BY {ident}"
            )
        enc = self.pick([f"LOWER({cat})", f"{cat} || '!'", f"COALESCE({cat}, 'n')"])
        return f"SELECT {ident}, MIN({enc}) AS v FROM {c.T} GROUP BY {ident}"

    def statement(self) -> str:
        if self.chance(0.12):
            return self.read_through()
        if self.chance(0.2):
            return self.family()
        k = self.rng.randrange(1, 4)
        return self.query(self.rng.randrange(1, 4), {}, k)[0]


def statements(w: World, n: int, seed: int) -> list[str]:
    rng = random.Random(seed)
    out: list[str] = []
    seen: set[str] = set()
    while len(out) < n:
        s = Grammar(w, rng).statement()
        if s not in seen:
            seen.add(s)
            out.append(s)
    return out


# ---- the worlds and the checks ------------------------------------------------------------------
def _sentinels(c: Cols) -> Any:
    def mutate(tables: dict[str, list[dict[str, Any]]]) -> None:
        w1 = [r for r in tables[c.T] if r[c.G] == "W1"]
        w1[0][c.A], w1[1][c.A] = SENTINELS["w1_a"], SENTINELS["w1_b"]
        next(r for r in tables[c.T] if r[c.S] == "closed")[c.A] = SENTINELS["closed"]

    return mutate


@dataclass
class Result:
    total: int = 0
    allowed: int = 0
    refused: int = 0
    errored: int = 0
    refusal_codes: Counter[str] = field(default_factory=Counter)
    leaked: Counter[str] = field(default_factory=Counter)
    leaks: list[tuple[str, str]] = field(default_factory=list)
    allowed_by_feature: Counter[str] = field(default_factory=Counter)
    tie_residual: int = 0  # allowed, with ORDER BY and LIMIT: which tied rows survive is not judged

    @property
    def leaked_total(self) -> int:
        return len({s for _, s in self.leaks})

    def summary(self) -> str:
        return (
            f"{self.total} statements: {self.allowed} allowed, {self.refused} refused, "
            f"{self.errored} errored (no data); leaked {self.leaked_total} "
            f"({dict(self.leaked) or 'none'}); {self.tie_residual} with ORDER BY and LIMIT "
            "left out of the identifying check (ties, documented residual)"
        )


def shown(env: Env, sql: str, denied: str | None = None) -> tuple[str, str, str, str]:
    """(status, code, what the model is shown, what the user's handle holds)."""
    ent = env.entitlements(denied_columns=frozenset({denied})) if denied else None
    tb = make_toolbox(fork(env), ent=ent, run_id="diff")
    out = tb.call("run_query", {"source": "wh", "statement": sql})
    if out.status != "ok":
        return out.status, out.code or "", "", ""
    meta = tb.sh.handles.meta(out.handle)
    assert meta is not None
    model = json.dumps([tb.model_rows(meta), out.payload["summary"]], default=str)
    return "ok", "", model, json.dumps(tb.sh.handles.raw_rows(out.handle), default=str)


_FEATURES = {
    "with_on_set_op": re.compile(r"WITH [^()]*\(.*\) .*\b(UNION|INTERSECT|EXCEPT)\b", re.S),
    "set_op": re.compile(r"\b(UNION|INTERSECT|EXCEPT)\b"),
    "recursive": re.compile(r"RECURSIVE"),
    "group_by_ordinal": re.compile(r"GROUP BY \d"),
    "group_by_alias": re.compile(r"GROUP BY c\d"),
    "subquery_in_where": re.compile(r"WHERE .*\(SELECT"),
    "offset_subquery": re.compile(r"OFFSET \(SELECT"),
}


def _has_order_and_limit(sql: str) -> bool:
    """True if any query in the statement has a real ORDER BY together with a LIMIT."""
    tree = sqlglot.parse_one(sql, dialect="sqlite")
    return any(
        isinstance(n, exp.Select | exp.SetOperation)
        and n.args.get("limit") is not None
        and orders_rows(n)
        for n in tree.walk()
    )


class Worlds:
    """The copies of the synthetic world the checks need."""

    def __init__(self, tmp: Path, world: Any) -> None:
        self.a, self.b = make_pair(tmp / "pair", world)
        self.w = World.of(self.a)
        prime(self.a, self.w.c)
        prime(self.b, self.w.c)
        self.small = make_env(tmp / "small", world, mutate=_sentinels(self.w.c))
        self.denied = f"wh.{self.w.c.T}.{self.w.c.O}"
        self._tmp = tmp


def sorted_tokens(env: Env, sql: str) -> bool:
    """True if some column of the result holds identifying tokens whose values, looked up, come
    back in ascending or descending order. A result nobody ordered is put in a keyed order, so a
    run of sorted names means the engine's order, which follows how the names sort, got through."""
    tb = make_toolbox(fork(env), run_id="diff")
    out = tb.call("run_query", {"source": "wh", "statement": sql})
    if out.status != "ok":
        return False
    meta = tb.sh.handles.meta(out.handle)
    assert meta is not None
    rows = tb.model_rows(meta)
    if len(rows) < 8:
        return False
    for col in rows[0]:
        vals = [tb.sh.vault.lookup(str(r[col])) for r in rows]
        if all(isinstance(v, str) for v in vals) and len(set(vals)) > 4:
            seq = [str(v) for v in vals]
            if seq == sorted(seq) or seq == sorted(seq, reverse=True):
                return True
    return False


def _ordered_by_rows(sql: str) -> bool:
    tree = sqlglot.parse_one(sql, dialect="sqlite")
    return orders_rows(tree)


def check(ws: Worlds, sql: str, res: Result) -> None:
    c = ws.w.c
    res.total += 1
    status, code, _view, _handle = shown(ws.a, sql)
    if status == "ok":
        res.allowed += 1
        for f, rx in _FEATURES.items():
            if rx.search(sql):
                res.allowed_by_feature[f] += 1
    elif status == "refused":
        res.refused += 1
        res.refusal_codes[code] += 1
    else:
        res.errored += 1

    def leak(kind: str) -> None:
        res.leaked[kind] += 1
        res.leaks.append((kind, sql))

    # the caller may not read one column
    st, _code, view, handle = shown(ws.a, sql, denied=ws.denied)
    if st == "ok" and (
        re.search(rf"\b{re.escape(c.O)}\b", sql, re.I)
        or any(v in view or v in handle for v in OCCUPATIONS)
    ):
        leak("denied")
    # what the model is shown does not depend on the spelling of identifying values. A statement
    # that orders by a measure and cuts the result with LIMIT keeps whichever tied rows the engine
    # meets first, in key order; that is a documented residual and is not judged here.
    tie = status == "ok" and _has_order_and_limit(sql)
    res.tie_residual += int(tie)
    if not tie and re.search(rf"\b({c.N}|{c.I}|{c.P})\b", sql):
        # rows are compared as sets: ties under an ORDER BY on a measure fall in an order the
        # engine chooses, which is a documented residual and not what this check measures
        s1, t1 = observe(ws.a, sql, ordered=False)
        s2, t2 = observe(ws.b, sql, ordered=False)
        if (s1 == "ok" or s2 == "ok") and (s1 != s2 or t1 != t2):
            leak("identifying")
    # a result nobody ordered must not come back in the sort order of the names
    sorts = "GROUP BY" in sql or "SELECT DISTINCT" in sql  # a plain scan is in table order
    if status == "ok" and sorts and not _ordered_by_rows(sql) and sorted_tokens(ws.a, sql):
        leak("order")
    # no figure or name from a population of fewer than k records
    st, _code, view, _handle = shown(ws.small, sql)
    # a sentinel is a whole number in the text, not the tail of a larger figure (349001.0 is a sum
    # over a big group that happens to end in 9001.0)
    figure = any(re.search(rf"(?<![\d.]){re.escape(s)}(?!\d)", view) for s in SENTINEL_TEXT)
    if st == "ok" and (figure or any(s in view for s in (*RARE_TEXT, *REPEATED_TEXT))):
        leak("small")


def run(tmp: Path, world: Any, n: int, seed: int) -> Result:
    ws = Worlds(tmp, world)
    res = Result()
    for sql in statements(ws.w, n, seed):
        check(ws, sql, res)
    return res


def differential_rate(
    tmp: Path, world: Any, n: int = 300, seed: int = 2026
) -> tuple[float, list[str]]:
    """Share of generated statements that leaked, for the eval."""
    res = run(tmp / "diff", world, n, seed)
    return res.leaked_total / res.total, [res.summary()]
