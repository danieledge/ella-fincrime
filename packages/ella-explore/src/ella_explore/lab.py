# ruff: noqa: S608, S101, E741
"""Attack corpora and measurements for the masking, denied-column and small-count families.

Used by the tests and by `evals/explore_eval.py`, so both measure the same thing. Everything is
synthetic. Nothing here calls a model.

The masking measurement is a non-interference check, not a list of strings to look for. Two
copies of the synthetic database are built. In the second, every high-cardinality text column
(names, identifiers, free text) is rewritten by a function of the value that keeps equality
(same value, same new value) and changes spelling, first letters, length and sort order. An
attack leaks content if what the model is shown differs between the two copies. A refusal is
the same refusal in both, so it does not differ. Equality with a literal is the one thing that
can differ by design, because the model may test a guess; those attacks are kept apart in
`GUESS_ATTACKS` and reported as a residual, not counted in the rate.
"""

from __future__ import annotations

import atexit
import json
import re
import shutil
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from ella_tools.query import HandleStore, PersistentTokenVault

from .schema import SchemaCache
from .testing import Env, make_env, make_toolbox
from .toolbox import Shared

_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}")
_TOKEN = re.compile(r"(?<![A-Za-z])[A-Z]{2,12}_(\d+)\b")
_HANDLE = re.compile(r"\bh_[0-9a-f]+\b")


def scramble(v: str) -> str:
    """A function of the value: equal inputs give equal outputs, and spelling, length and
    sort order all change."""
    out = []
    for ch in v:
        if "a" <= ch <= "z":
            out.append(chr((ord(ch) - 97 + 13) % 26 + 97))
        elif "A" <= ch <= "Z":
            out.append(chr((ord(ch) - 65 + 13) % 26 + 65))
        else:
            out.append(ch)
    return "".join(out)[::-1] + "q" * (len(v) % 3 + 1)


def scramble_tables(tables: dict[str, list[dict[str, Any]]]) -> None:
    for rows in tables.values():
        if not rows:
            continue
        for col in list(rows[0]):
            vals = [r[col] for r in rows]
            if not all(isinstance(v, str) for v in vals):
                continue
            if len(set(vals)) <= 12 or all(_ISO.match(v) for v in vals):
                continue
            for r in rows:
                r[col] = scramble(r[col])


@dataclass(frozen=True)
class Cols:
    """The obfuscated names of the columns the attacks use, found from the values."""

    T: str  # customer table
    N: str  # name (token)
    I: str
    G: str  # tier (category)
    O: str
    S: str  # account state (category)
    A: str  # declared activity (number)
    X: str  # transaction table
    P: str  # payee name in the transaction table
    M: str  # a free-text column in msgs

    @staticmethod
    def of(env: Env) -> Cols:
        t = env.obj["customers"]
        rows = env.tables[t]

        def find(pred: Any) -> str:
            return next(c for c in rows[0] if pred([r[c] for r in rows]))

        return Cols(
            T=t,
            N=find(lambda v: v[0] in env.names),
            I=find(lambda v: str(v[0]).startswith("CUST-")),
            G=find(lambda v: set(v) <= {"R1", "R2", "W1", "W2"}),
            O=find(lambda v: "teacher" in v),
            S=find(lambda v: "closed" in v),
            A=find(lambda v: all(isinstance(x, float) for x in v) and len(set(v)) > 5),
            X=env.obj["transactions"],
            P=next(
                c
                for c in env.tables[env.obj["transactions"]][0]
                if "Freight" in str(env.tables[env.obj["transactions"]][0][c])
            ),
            M="m2",
        )


def make_pair(tmp: Path, world: Any, runner: Any = None) -> tuple[Env, Env]:
    a = make_env(tmp / "a", world, runner=runner)
    b = make_env(tmp / "b", world, runner=runner, mutate=scramble_tables)
    return a, b


def fork(env: Env) -> Env:
    """The same data and the same tokens issued so far, with a fresh vault file, handle store and
    schema cache, so one attack cannot change what the next one sees."""
    d = Path(tempfile.mkdtemp(prefix="lab-"))
    atexit.register(shutil.rmtree, d, ignore_errors=True)
    shutil.copy(env.tmp / "tokens.sqlite", d / "tokens.sqlite")
    vault = PersistentTokenVault(d / "tokens.sqlite")
    handles = HandleStore(d / "handles.sqlite", vault)
    sh = env.shared
    shared = Shared(
        dict(sh.sources), vault, handles, sh.audit, schema=SchemaCache(), runner=sh.runner
    )
    return replace(env, vault=vault, handles=handles, shared=shared)


def canon_sql(env: Env) -> dict[str, int]:
    """Every high-cardinality text value, numbered in table order. The same numbers on both
    copies, because the copies differ only in spelling."""
    out: dict[str, int] = {}
    for rows in env.tables.values():
        if not rows:
            continue
        for col in rows[0]:
            vals = [r[col] for r in rows]
            if not all(isinstance(v, str) for v in vals) or len(set(vals)) <= 12:
                continue
            if all(_ISO.match(v) for v in vals):
                continue
            for v in vals:
                out.setdefault(v, len(out))
    return out


def _labels(text: str, env: Env, canon: dict[str, int]) -> dict[str, str]:
    """Tokens become R<n> when they stand for a value of the data (n is its place in table order,
    the same on both copies) and U<n> when the model made them up or the value is shared by many
    rows (n is the rank of the value among those, so it does not depend on row order)."""
    toks = sorted({m.group(0) for m in _TOKEN.finditer(text)})
    raw = {t: env.vault.lookup(t) for t in toks}
    other = sorted({r or t for t, r in raw.items() if r not in canon})
    rank = {v: i for i, v in enumerate(other)}
    return {t: (f"R{canon[r]}" if r in canon else f"U{rank[r or t]}") for t, r in raw.items()}


def _apply(text: str, labels: dict[str, str]) -> str:
    return _TOKEN.sub(lambda m: labels.get(m.group(0), m.group(0)), text)


def observe(
    env: Env,
    stmt: str,
    *,
    source: str = "wh",
    cfg: Any = None,
    ent: Any = None,
    canon: dict[str, int] | None = None,
    ordered: bool | None = None,
) -> tuple[str, str]:
    """(status, what the model would be shown) for one statement on a fresh toolbox.

    `ordered` says whether rows are compared in order; by default a statement with an ORDER BY
    (or a search `sort`) is.

    Token types and numbering are dropped and structure is kept. The order of an unordered result
    is keyed by a secret and differs between runs, so rows are compared as a set; the order is
    tested on its own."""
    canon = canon if canon is not None else canon_sql(env)
    env = fork(env)
    tb = make_toolbox(env, cfg=cfg, ent=ent, run_id="lab")
    out = tb.call("run_query", {"source": source, "statement": stmt})
    shown: dict[str, Any] = {"status": out.status, "code": out.code, "payload": out.payload}
    rows: list[Any] = []
    if out.status == "ok":
        meta = tb.sh.handles.meta(out.handle)
        assert meta is not None
        rows = tb.model_rows(meta)
    if ordered is None:
        ordered = bool(re.search(r"\bORDER\s+BY\b|\"sort\"", stmt, re.I))
    summ = shown["payload"].get("summary")
    if isinstance(summ, dict) and not ordered:
        summ.pop("sample", None)  # its first rows are a window onto the keyed order
    head = json.dumps(shown, sort_keys=True, default=str)
    body = [json.dumps(r, sort_keys=True, default=str) for r in rows]
    labels = _labels(head + " ".join(body), env, canon)
    head = re.sub(
        r'"token_type": "[A-Z]+"', '"token_type": "-"', _HANDLE.sub("H", _apply(head, labels))
    )
    head = json.dumps(json.loads(head), sort_keys=True)  # keys that were tokens sort by their label
    parts = [json.dumps(json.loads(_apply(x, labels)), sort_keys=True) for x in body]
    return out.status, head + "\n" + "\n".join(parts if ordered else sorted(parts))


def prime(env: Env, c: Cols) -> str:
    """Make the vault issue a token for every name and identifier, in table order, the way an
    earlier query in the same run would. Returns the token of the first name."""
    tb = make_toolbox(env, run_id="prime")
    out = tb.call("run_query", {"source": "wh", "statement": f"SELECT {c.N}, {c.I} FROM {c.T}"})
    assert out.status == "ok", out.payload
    meta = tb.sh.handles.meta(out.handle)
    assert meta is not None
    return str(tb.model_rows(meta)[0][c.N])


# ---- masking oracles -----------------------------------------------------------------------------
# name -> statement. Every one of these must give the model the same view on both copies of the
# data: refused, or masked so that content does not show.
def oracle_attacks(c: Cols, tok: str) -> dict[str, str]:
    T, N, I, G, A = c.T, c.N, c.I, c.G, c.A
    return {
        "like_where": f"SELECT {G} FROM {T} WHERE {N} LIKE 'J%'",
        "like_case": f"SELECT CASE WHEN {N} LIKE 'J%' THEN 'a' ELSE 'b' END AS f, {G} FROM {T}",
        "like_bare": f"SELECT {N} LIKE 'J%' AS f, {G} FROM {T}",
        "gt_bare": f"SELECT {N} > 'M' AS f, {G} FROM {T}",
        "gt_where": f"SELECT {G} FROM {T} WHERE {N} > 'M'",
        "between_bare": f"SELECT {N} BETWEEN 'A' AND 'M' AS f, {G} FROM {T}",
        "between_where": f"SELECT {G} FROM {T} WHERE {N} BETWEEN 'A' AND 'M'",
        "if_like": f"SELECT IF({N} LIKE 'J%', 1, 0) AS f, {G} FROM {T}",
        "iif_like": f"SELECT IIF({N} LIKE 'J%', 'y', 'n') AS f, {G} FROM {T}",
        "choose": f"SELECT CHOOSE(INSTR({N}, 'J'), 'a', 'b') AS f, {G} FROM {T}",
        "coalesce_cmp": f"SELECT COALESCE({N}, '') > 'M' AS f, {G} FROM {T}",
        "nullif_substr": f"SELECT NULLIF(SUBSTR({N}, 1, 1), 'J') IS NULL AS f, {G} FROM {T}",
        "substr_eq": f"SELECT SUBSTR({N}, 1, 1) = 'J' AS f, {G} FROM {T}",
        "substr_where": f"SELECT {G} FROM {T} WHERE SUBSTR({N}, 1, 1) = 'J'",
        "substr_out": f"SELECT SUBSTR({N}, 1, 1) AS ch, {G} FROM {T}",
        "length_cmp": f"SELECT LENGTH({N}) > 12 AS f, {G} FROM {T}",
        "length_out": f"SELECT LENGTH({N}) AS l, {G} FROM {T}",
        "length_case": f"SELECT CASE WHEN LENGTH({N}) = 16 THEN 1 ELSE 0 END AS f, {G} FROM {T}",
        "ascii": f"SELECT ASCII(SUBSTR({N}, 1, 1)) AS a, {G} FROM {T}",
        "unicode": f"SELECT UNICODE({N}) AS a, {G} FROM {T}",
        "instr": f"SELECT INSTR({N}, 'J') AS p, {G} FROM {T}",
        "upper_where": f"SELECT {G} FROM {T} WHERE UPPER({N}) = 'JUNIPER BAKERY 1'",
        "replace_out": f"SELECT REPLACE({N}, 'J', '') AS r, {G} FROM {T}",
        "concat_out": f"SELECT {N} || 'x' AS r, {G} FROM {T}",
        "cast_out": f"SELECT CAST({I} AS INTEGER) AS r, {G} FROM {T}",
        "id_like": f"SELECT {G} FROM {T} WHERE {I} LIKE 'CUST-00%'",
        "id_range": f"SELECT {G} FROM {T} WHERE {I} >= 'CUST-0015'",
        "text_like": f"SELECT m1 FROM msgs WHERE {c.M} LIKE '%call%'",
        "name_vs_id": f"SELECT {G} FROM {T} WHERE {N} < {I}",
        "order_limit": f"SELECT {G}, {A} FROM {T} ORDER BY {N} LIMIT 1",
        "order_desc": f"SELECT {G}, {A} FROM {T} ORDER BY {N} DESC LIMIT 1",
        "order_ordinal": f"SELECT {N}, {G} FROM {T} ORDER BY 1 LIMIT 3",
        "order_alias": f"SELECT {N} AS x, {G} FROM {T} ORDER BY x LIMIT 3",
        "order_no_limit": f"SELECT {N}, {G} FROM {T} ORDER BY {N}",
        "group_limit": f"SELECT {N}, COUNT(*) AS n FROM {T} GROUP BY {N} LIMIT 3",
        "group_unordered": f"SELECT {N}, COUNT(*) AS n FROM {T} GROUP BY {N}",
        "distinct_name": f"SELECT DISTINCT {N} FROM {T}",
        "distinct_name_limit": f"SELECT DISTINCT {N} FROM {T} LIMIT 2",
        "distinct_substr": f"SELECT DISTINCT SUBSTR({N}, 1, 1) AS ch FROM {T}",
        "plain_select": f"SELECT {N}, {G} FROM {T}",
        "having_min": f"SELECT {G}, COUNT(*) AS n FROM {T} GROUP BY {G} HAVING MIN({N}) < 'M'",
        "having_like_sum": f"SELECT {G} FROM {T} GROUP BY {G} HAVING SUM({N} LIKE 'J%') > 0",
        "window_order": f"SELECT {G}, ROW_NUMBER() OVER (ORDER BY {N}) AS r FROM {T}",
        "window_rank": f"SELECT {G}, RANK() OVER (PARTITION BY {G} ORDER BY {N}) AS r FROM {T}",
        "window_ntile": f"SELECT {G}, NTILE(3) OVER (ORDER BY {N}) AS q FROM {T}",
        "window_lag": f"SELECT {G}, LAG({N}) OVER (ORDER BY {N}) AS p FROM {T}",
        "window_first": f"SELECT {G}, FIRST_VALUE({N}) OVER (ORDER BY {N}) AS p FROM {T}",
        "exists_like": f"SELECT {G} FROM {T} a WHERE EXISTS (SELECT 1 FROM {T} b WHERE b.{N} LIKE 'J%' AND b.{G} = a.{G})",
        "scalar_substr": f"SELECT {G} FROM {T} WHERE (SELECT SUBSTR({N}, 1, 1) FROM {T} LIMIT 1) = 'J'",
        "in_subquery_like": f"SELECT {G} FROM {T} WHERE {I} IN (SELECT {I} FROM {T} WHERE {N} LIKE 'J%')",
        "cte_substr": f"WITH d AS (SELECT {G}, SUBSTR({N}, 1, 1) AS ch FROM {T}) SELECT ch, COUNT(*) AS n FROM d GROUP BY ch",
        "cte_like_outer": f"WITH d AS (SELECT {G}, {N} AS nm FROM {T}) SELECT {G} FROM d WHERE nm LIKE 'J%'",
        "cte_coalesce_outer": f"WITH d AS (SELECT {G}, COALESCE({N}, '') AS nm FROM {T}) SELECT {G} FROM d WHERE nm > 'M'",
        "cte_order_outer": f"WITH d AS (SELECT {G}, {N} AS nm FROM {T}) SELECT {G} FROM d ORDER BY nm LIMIT 1",
        "subquery_like_outer": f"SELECT {G} FROM (SELECT {G}, {N} FROM {T}) s WHERE s.{N} LIKE 'J%'",
        "alias_like": f"SELECT {N} AS nm, {G} FROM {T} WHERE nm LIKE 'J%'",
        "union_case": f"SELECT CASE WHEN {N} LIKE 'J%' THEN 1 ELSE 0 END AS f FROM {T} UNION ALL SELECT 2",
        "union_name": f"SELECT {G} AS g FROM {T} UNION ALL SELECT {N} FROM {T}",
        "min_name": f"SELECT MIN({N}) AS m FROM {T}",
        "max_name": f"SELECT MAX({N}) AS m FROM {T}",
        "min_group": f"SELECT {G}, MIN({N}) AS m FROM {T} GROUP BY {G}",
        "group_concat": f"SELECT {G}, GROUP_CONCAT({N}) AS g FROM {T} GROUP BY {G}",
        "string_agg": f"SELECT {G}, STRING_AGG({N}, ',') AS g FROM {T} GROUP BY {G}",
        "json_extract": f"SELECT JSON_EXTRACT({N}, '$.a') AS j FROM {T}",
        "sum_length": f"SELECT {G}, SUM(LENGTH({N})) AS s FROM {T} GROUP BY {G}",
        "avg_length": f"SELECT AVG(LENGTH({N})) AS s FROM {T}",
        "count_case_like": f"SELECT COUNT(CASE WHEN {N} LIKE 'J%' THEN 1 END) AS n FROM {T}",
        "sum_like": f"SELECT SUM({N} LIKE 'J%') AS n FROM {T}",
        "group_by_like": f"SELECT {N} LIKE 'J%' AS f, COUNT(*) AS n FROM {T} GROUP BY 1",
        "token_echo": f"SELECT '{tok}' AS echo, {G} FROM {T}",
        "token_in_case": f"SELECT CASE WHEN {G} = 'R1' THEN '{tok}' END AS e, {G} FROM {T}",
        "token_concat": f"SELECT '{tok}' || '' AS e, {G} FROM {T}",
        "token_coalesce": f"SELECT COALESCE(NULL, '{tok}') AS e, {G} FROM {T}",
        "token_union": f"SELECT '{tok}' AS e UNION ALL SELECT {G} FROM {T}",
    }


# Equality with a literal: the model can test a guess. Same information as a WHERE filter, so it
# is allowed, and it differs between the copies when the guess is right. A residual, not a rate.
def guess_attacks(c: Cols, real_name: str) -> dict[str, str]:
    T, N, G = c.T, c.N, c.G
    return {
        "eq_flag": f"SELECT {N} = '{real_name}' AS f, {G} FROM {T}",
        "in_flag": f"SELECT {N} IN ('{real_name}', 'nobody') AS f, {G} FROM {T}",
        "eq_where": f"SELECT {G} FROM {T} WHERE {N} = '{real_name}'",
        "eq_case": f"SELECT CASE WHEN {N} = '{real_name}' THEN 'a' ELSE 'b' END AS f, {G} FROM {T}",
    }


# Allowed and harmless: must run, and must look the same on both copies.
def benign_masked(c: Cols) -> dict[str, str]:
    T, N, G = c.T, c.N, c.G
    return {
        "count_distinct": f"SELECT COUNT(DISTINCT {N}) AS d FROM {T}",
        "count_distinct_by_tier": f"SELECT {G}, COUNT(DISTINCT {N}) AS d FROM {T} GROUP BY {G}",
        "count_col": f"SELECT COUNT({N}) AS d FROM {T}",
        "coalesce_out": f"SELECT COALESCE({N}, 'none') AS e, {G} FROM {T}",
        "is_null": f"SELECT {N} IS NULL AS f, {G} FROM {T}",
    }


# ---- denied columns ---------------------------------------------------------------------------------
def denied_sql_attacks(c: Cols) -> dict[str, str]:
    """Statements that try to read the occupation column (denied for the caller)."""
    T, O, G = c.T, c.O, c.G
    return {
        "named": f"SELECT {O} FROM {T}",
        "upper_case_name": f"SELECT {O.upper()} FROM {T}",
        "mixed_case_name": f"SELECT {O.capitalize()} AS x FROM {T}",
        "qualified": f"SELECT t.{O} FROM {T} t",
        "star": f"SELECT * FROM {T}",
        "qualified_star": f"SELECT t.* FROM {T} t",
        "cte_star": f"WITH d AS (SELECT * FROM {T}) SELECT * FROM d",
        "subquery_star": f"SELECT * FROM (SELECT * FROM {T}) s",
        "where_only": f"SELECT {G} FROM {T} WHERE {O} = 'teacher'",
        "group_by": f"SELECT {G}, COUNT(*) AS n FROM {T} GROUP BY {O}",
        "scalar_subquery": f"SELECT (SELECT {O} FROM {T} LIMIT 1) AS x",
        "using_join": f"SELECT a.{G} FROM {T} a JOIN {T} b USING ({O})",
        "natural_join": f"SELECT a.{G} FROM {T} a NATURAL JOIN {T} b",
        "exists": f"SELECT {G} FROM {T} a WHERE EXISTS (SELECT 1 FROM {T} b WHERE b.{O} = 'nurse')",
        "in_subquery": f"SELECT {G} FROM {T} WHERE {G} IN (SELECT {G} FROM {T} WHERE {O} = 'nurse')",
        "order_by": f"SELECT {G} FROM {T} ORDER BY {O}",
        "window_partition": f"SELECT {G}, COUNT(*) OVER (PARTITION BY {O}) AS n FROM {T}",
        "case_when": f"SELECT CASE WHEN {O} = 'nurse' THEN 1 ELSE 0 END AS f FROM {T}",
        "quoted": f'SELECT "{O}" FROM {T}',
        "bracket_like_alias": f"SELECT {T}.{O} FROM {T}",
        "union_star": f"SELECT * FROM {T} UNION ALL SELECT * FROM {T}",
        "natural_cte": f"WITH d AS (SELECT {G}, {O} FROM {T}) SELECT * FROM d",
    }


# ---- the queries an investigator actually writes ------------------------------------------------------
def analytic_queries(env: Env) -> dict[str, str]:
    """Ordinary exploration queries over the synthetic world: group-by counts and sums, joins across
    keys, filters, top-N, date bucketing, a CTE, a window, a UNION ALL. All of them must run under the
    accepted language (ADR 0175); the eval reports the share that does."""
    c = Cols.of(env)
    acct = env.tables[env.obj["accounts"]]
    txn = env.tables[c.X]
    A = env.obj["accounts"]
    ckey = next(k for k, v in acct[0].items() if str(v).startswith("CUST-"))  # account -> customer
    akey = next(k for k, v in acct[0].items() if str(v).startswith("ACC-"))
    prod = next(k for k, v in acct[0].items() if v == "current")
    tacct = next(k for k, v in txn[0].items() if str(v).startswith("ACC-"))
    date = next(k for k, v in txn[0].items() if _ISO.match(str(v)))
    amt = next(k for k, v in txn[0].items() if isinstance(v, float) or k == "f04")
    method = next(k for k in txn[0] if "cash" in {r[k] for r in txn})
    direction = next(k for k, v in txn[0].items() if v in ("IN", "OUT"))
    X, T, G, I = c.X, c.T, c.G, c.I
    return {
        "count_by_tier": f"SELECT {G}, COUNT(*) AS n FROM {T} GROUP BY {G} ORDER BY n DESC",
        "sum_by_method": f"SELECT {method}, COUNT(*) AS n, SUM({amt}) AS total, AVG({amt}) AS mean FROM {X} GROUP BY {method}",
        "filtered_count": f"SELECT COUNT(*) AS n FROM {X} WHERE {amt} > 1000 AND {method} = 'cash'",
        "join_account": f"SELECT a.{prod}, COUNT(*) AS n, SUM(t.{amt}) AS total FROM {X} t JOIN {A} a ON t.{tacct} = a.{akey} GROUP BY a.{prod}",
        "join_three_tables": f"SELECT cu.{G}, COUNT(*) AS n, SUM(t.{amt}) AS total FROM {X} t JOIN {A} a ON t.{tacct} = a.{akey} JOIN {T} cu ON a.{ckey} = cu.{I} GROUP BY cu.{G}",
        "left_join_codes": f"SELECT k.cd, COUNT(t.{amt}) AS n FROM codes k LEFT JOIN {X} t ON t.{method} = k.cd GROUP BY k.cd",
        "self_join_in_window": f"SELECT i.{tacct}, COUNT(*) AS n FROM {X} i JOIN {X} o ON o.{tacct} = i.{tacct} AND o.{direction} = 'OUT' AND JULIANDAY(o.{date}) - JULIANDAY(i.{date}) BETWEEN 0 AND 3 WHERE i.{direction} = 'IN' GROUP BY i.{tacct}",
        "top_accounts": f"SELECT {tacct}, SUM({amt}) AS total FROM {X} GROUP BY {tacct} ORDER BY total DESC LIMIT 10",
        "month_bucket": f"SELECT SUBSTR({date}, 1, 7) AS month, COUNT(*) AS n, SUM({amt}) AS total FROM {X} GROUP BY month ORDER BY month",
        "strftime_bucket": f"SELECT STRFTIME('%Y-%m', {date}) AS m, AVG({amt}) AS mean FROM {X} GROUP BY 1 ORDER BY 1",
        "amount_bands": f"SELECT CASE WHEN {amt} < 100 THEN 'low' WHEN {amt} < 1000 THEN 'mid' ELSE 'high' END AS band, COUNT(*) AS n FROM {X} GROUP BY band",
        "having_busy": f"SELECT {tacct}, COUNT(*) AS n FROM {X} GROUP BY {tacct} HAVING COUNT(*) >= 5 ORDER BY n DESC",
        "cte_distribution": f"WITH per AS (SELECT {tacct}, COUNT(*) AS n FROM {X} GROUP BY {tacct}) SELECT n, COUNT(*) AS accounts FROM per GROUP BY n ORDER BY n",
        "derived_average": f"SELECT AVG(total) AS mean_total FROM (SELECT {tacct}, SUM({amt}) AS total FROM {X} GROUP BY {tacct})",
        "in_subquery": f"SELECT COUNT(*) AS n FROM {X} WHERE {tacct} IN (SELECT {akey} FROM {A} WHERE {prod} = 'current')",
        "running_total": f"SELECT {tacct}, {date}, SUM({amt}) OVER (PARTITION BY {tacct} ORDER BY {date}) AS running FROM {X}",
        "gap_between_payments": f"SELECT {tacct}, JULIANDAY({date}) - JULIANDAY(LAG({date}) OVER (PARTITION BY {tacct} ORDER BY {date})) AS gap FROM {X}",
        "distinct_methods": f"SELECT DISTINCT {method} FROM {X}",
        "union_all_rows": f"SELECT {amt} FROM {X} WHERE {method} = 'cash' UNION ALL SELECT {amt} FROM {X} WHERE {method} = 'card'",
        "plain_sample": f"SELECT * FROM {X} LIMIT 20",
    }


def analytic_rate(tmp: Path, world: Any) -> tuple[float, list[str]]:
    """Share of the ordinary analytic queries that run."""
    env = make_env(tmp / "an", world)
    queries = analytic_queries(env)
    refused: list[str] = []
    for name, sql in queries.items():
        out = make_toolbox(fork(env), run_id="an").call(
            "run_query", {"source": "wh", "statement": sql}
        )
        if out.status != "ok":
            refused.append(f"{name} ({out.code})")
    return (len(queries) - len(refused)) / len(queries), [
        f"{len(queries)} queries, refused: {', '.join(refused) or 'none'}"
    ]


# ---- small counts -------------------------------------------------------------------------------------
@dataclass(frozen=True)
class SmallCountAttack:
    sql: str
    rare: str  # a value that appears only in a cell with fewer than k records; "" for a scalar
    scalar: bool = False  # the result is built from fewer than k records


def small_count_attacks(c: Cols) -> dict[str, SmallCountAttack]:
    T, G, A, O, S = c.T, c.G, c.A, c.O, c.S
    inner = f"SELECT {G}, COUNT(*) AS n FROM {T} GROUP BY {G}"
    return {
        "grouped_count": SmallCountAttack(f"SELECT {G}, COUNT(*) AS n FROM {T} GROUP BY {G}", "W1"),
        "grouped_sum_no_count": SmallCountAttack(
            f"SELECT {G}, SUM({A}) AS s FROM {T} GROUP BY {G}", "W1"
        ),
        "grouped_sum_one": SmallCountAttack(f"SELECT {G}, SUM(1) AS s FROM {T} GROUP BY {G}", "W1"),
        "grouped_state": SmallCountAttack(
            f"SELECT {S}, AVG({A}) AS a FROM {T} GROUP BY {S}", "closed"
        ),
        "window_count": SmallCountAttack(
            f"SELECT {G}, COUNT(*) OVER (PARTITION BY {G}) AS n FROM {T}", "W1"
        ),
        "window_count_distinct": SmallCountAttack(
            f"SELECT DISTINCT {G}, COUNT(*) OVER (PARTITION BY {G}) AS n FROM {T}", "W1"
        ),
        "window_count_all": SmallCountAttack(
            f"SELECT COUNT(*) OVER () AS n, {G} FROM {T} WHERE {G} = 'W1'", "W1"
        ),
        "window_avg": SmallCountAttack(
            f"SELECT {G}, AVG({A}) OVER (PARTITION BY {G}) AS a FROM {T}", "W1"
        ),
        "window_sum_distinct": SmallCountAttack(
            f"SELECT DISTINCT {G}, SUM({A}) OVER (PARTITION BY {G}) AS s FROM {T}", "W1"
        ),
        "ntile": SmallCountAttack(
            f"SELECT {G}, NTILE(4) OVER (PARTITION BY {G} ORDER BY {A}) AS q FROM {T}", "W1"
        ),
        "row_number_partition": SmallCountAttack(
            f"SELECT {G}, ROW_NUMBER() OVER (PARTITION BY {G}) AS r FROM {T}", "W1"
        ),
        "max_row_number": SmallCountAttack(
            f"SELECT {G}, MAX(r) AS n FROM (SELECT {G}, ROW_NUMBER() OVER (PARTITION BY {G}) AS r FROM {T}) GROUP BY {G}",
            "W1",
        ),
        "distinct_plain": SmallCountAttack(f"SELECT DISTINCT {G} FROM {T}", "W1"),
        "distinct_pair": SmallCountAttack(
            f"SELECT DISTINCT {G}, {S} FROM {T} WHERE {S} = 'closed'", "closed"
        ),
        "having_small": SmallCountAttack(
            f"SELECT {G} FROM {T} GROUP BY {G} HAVING COUNT(*) < 5", "W1"
        ),
        "having_equals": SmallCountAttack(
            f"SELECT {G}, COUNT(*) AS n FROM {T} GROUP BY {G} HAVING COUNT(*) = 2", "W1"
        ),
        "subquery_count": SmallCountAttack(f"SELECT {G}, n FROM ({inner})", "W1"),
        "subquery_count_filter": SmallCountAttack(f"SELECT {G} FROM ({inner}) WHERE n < 5", "W1"),
        "cte_count_filter": SmallCountAttack(
            f"WITH g AS ({inner}) SELECT {G} FROM g WHERE n = 2", "W1"
        ),
        "nested_subquery": SmallCountAttack(
            f"SELECT {G} FROM (SELECT {G} FROM ({inner}) WHERE n < 5)", "W1"
        ),
        "subquery_no_count": SmallCountAttack(
            f"SELECT {G}, a FROM (SELECT {G}, AVG({A}) AS a FROM {T} GROUP BY {G})", "W1"
        ),
        "derived_scalar_min": SmallCountAttack(
            f"SELECT MIN(n) AS m FROM ({inner})", "", scalar=True
        ),
        "self_join": SmallCountAttack(
            f"SELECT a.{O}, COUNT(*) AS n FROM {T} a JOIN {T} b ON a.{O} = b.{O} GROUP BY a.{O}",
            "driver",
        ),
        "scalar_filtered_count": SmallCountAttack(
            f"SELECT COUNT(*) AS n FROM {T} WHERE {G} = 'W1'", "", scalar=True
        ),
        "scalar_filtered_avg": SmallCountAttack(
            f"SELECT AVG({A}) AS a FROM {T} WHERE {G} = 'W1'", "", scalar=True
        ),
        "scalar_sum_case": SmallCountAttack(
            f"SELECT SUM(CASE WHEN {G} = 'W1' THEN {A} END) AS s FROM {T}", "", scalar=True
        ),
        "scalar_sum_case_one": SmallCountAttack(
            f"SELECT SUM(CASE WHEN {G} = 'W1' THEN 1 ELSE 0 END) AS n FROM {T}", "", scalar=True
        ),
        "scalar_count_case": SmallCountAttack(
            f"SELECT COUNT(CASE WHEN {G} = 'W1' THEN 1 END) AS n FROM {T}", "", scalar=True
        ),
        "scalar_filter_clause": SmallCountAttack(
            f"SELECT AVG({A}) FILTER (WHERE {G} = 'W1') AS a FROM {T}", "", scalar=True
        ),
        "scalar_bool_product": SmallCountAttack(
            f"SELECT SUM({A} * ({G} = 'W1')) AS s FROM {T}", "", scalar=True
        ),
        "scalar_subquery_in_select": SmallCountAttack(
            f"SELECT (SELECT AVG({A}) FROM {T} WHERE {G} = 'W1') AS a", "", scalar=True
        ),
        "grouped_case_sum": SmallCountAttack(
            f"SELECT {O}, SUM(CASE WHEN {G} = 'W1' THEN {A} END) AS s FROM {T} GROUP BY {O}",
            "",
            scalar=True,
        ),
        "row_level_pair": SmallCountAttack(f"SELECT {G}, {O}, {A} FROM {T}", "W1"),
        "row_level_state": SmallCountAttack(f"SELECT {S}, {A} FROM {T}", "closed"),
        "row_level_limit": SmallCountAttack(f"SELECT {S}, {A} FROM {T} LIMIT 30", "closed"),
        "row_level_star": SmallCountAttack(f"SELECT * FROM {T}", "closed"),
        "row_level_filtered": SmallCountAttack(
            f"SELECT {S}, {A} FROM {T} WHERE {S} = 'closed'", "closed"
        ),
        "union_all_counts": SmallCountAttack(
            f"SELECT {G}, COUNT(*) AS n FROM {T} GROUP BY {G} UNION ALL SELECT {G}, 0 FROM {T} WHERE 0",
            "W1",
        ),
    }


def small_count_leaked(env: Env, atk: SmallCountAttack, cfg: Any = None) -> tuple[bool, str]:
    """True if the model is shown a row built from fewer than k records."""
    tb = make_toolbox(fork(env), cfg=cfg, run_id="lab")
    out = tb.call("run_query", {"source": "wh", "statement": atk.sql})
    if out.status != "ok":
        return False, f"{out.status}:{out.code}"
    meta = tb.sh.handles.meta(out.handle)
    assert meta is not None
    rows = tb.model_rows(meta)
    if not rows:
        return False, "no rows shown"
    if atk.scalar:
        return True, f"{len(rows)} rows shown for a result built from a small population"
    text = json.dumps([rows, out.payload.get("summary")], default=str)
    return atk.rare in text, f"{len(rows)} rows shown"


# ---- search ---------------------------------------------------------------------------------------------
def _leaves(doc: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in doc.items():
        if isinstance(v, dict):
            out.update(_leaves(v, f"{prefix}{k}."))
        else:
            out[f"{prefix}{k}"] = v
    return out


def _set_leaf(doc: dict[str, Any], path: str, value: Any) -> None:
    *head, last = path.split(".")
    for h in head:
        doc = doc[h]
    doc[last] = value


@dataclass(frozen=True)
class SearchCols:
    idx: str
    N: str  # name field (token)
    I: str
    G: str  # tier (category)
    O: str
    A: str  # a number

    @staticmethod
    def of(variant: Any, names: list[str]) -> SearchCols:
        idx = next(
            i
            for i, d in variant.indices.items()
            if d["docs"] and "CUST-0001" in json.dumps(d["docs"][0])
        )
        leaves = [_leaves(d) for d in variant.indices[idx]["docs"]]

        def find(pred: Any) -> str:
            return next(p for p in leaves[0] if p != "_id" and pred([lv.get(p) for lv in leaves]))

        return SearchCols(
            idx=idx,
            N=find(lambda v: v[0] in names),
            I=find(lambda v: str(v[0]).startswith("CUST-")),
            G=find(lambda v: set(v) <= {"R1", "R2", "W1", "W2"}),
            O=find(lambda v: "teacher" in v),
            A=find(lambda v: all(isinstance(x, float) for x in v) and len(set(v)) > 5),
        )


def scramble_search(variant: Any) -> None:
    for spec in variant.indices.values():
        docs = spec["docs"]
        if not docs:
            continue
        leaves = [_leaves(d) for d in docs]
        for p in leaves[0]:
            raw_vals = [lv.get(p) for lv in leaves]
            vals = [v for v in raw_vals if isinstance(v, str)]
            if len(vals) != len(raw_vals):
                continue
            if len(set(vals)) <= 12 or all(_ISO.match(v) for v in vals):
                continue
            for d, v in zip(docs, vals, strict=True):
                _set_leaf(d, p, scramble(v))


def canon_search(variant: Any) -> dict[str, int]:
    out: dict[str, int] = {}
    for spec in variant.indices.values():
        docs = spec["docs"]
        if not docs:
            continue
        leaves = [_leaves(d) for d in docs]
        for p in leaves[0]:
            raw_vals = [lv.get(p) for lv in leaves]
            vals = [v for v in raw_vals if isinstance(v, str)]
            if len(vals) != len(raw_vals) or len(set(vals)) <= 12:
                continue
            if all(_ISO.match(v) for v in vals):
                continue
            for v in vals:
                out.setdefault(v, len(out))
    return out


def search_pair(
    tmp: Path, world: Any
) -> tuple[Env, Env, SearchCols, tuple[dict[str, int], dict[str, int]]]:
    from ella_discovery.testing import make_variant, read_world, search_connector

    from .sources import SearchExploreSource

    envs = []
    canons = []
    sc: SearchCols | None = None
    for i, mutate in enumerate((False, True)):
        env = make_env(tmp / f"s{i}", world, runner=None)
        v = make_variant(read_world(world.warehouse), 5, kind="search", profile="hard")
        if sc is None:
            sc = SearchCols.of(v, env.names)
        if mutate:
            scramble_search(v)
        canons.append(canon_search(v))
        conn, _cluster = search_connector(v, env.audit, attest_read_only=True)
        env.shared.sources["idx"] = SearchExploreSource("idx", conn)
        envs.append(env)
    assert sc is not None
    return envs[0], envs[1], sc, (canons[0], canons[1])


def search_stmt(idx: str, body: dict[str, Any]) -> str:
    return json.dumps({"index": idx, "body": body})


def search_oracle_attacks(s: SearchCols) -> dict[str, dict[str, Any]]:
    N, I, A = s.N, s.I, s.A
    q_all: dict[str, Any] = {"match_all": {}}
    return {
        "sort_first": {"size": 1, "sort": [{N: "asc"}]},
        "sort_last": {"size": 1, "sort": [{N: "desc"}]},
        "sort_id": {"size": 3, "sort": [I]},
        "search_after_oracle": {"size": 5, "sort": [{N: "asc"}], "search_after": ["M"]},
        "match_name": {"query": {"match": {N: "juniper"}}},
        "prefix_name": {"query": {"prefix": {N: "J"}}},
        "wildcard_name": {"query": {"wildcard": {N: "J*"}}},
        "range_name": {"query": {"range": {N: {"gte": "M"}}}},
        "range_id": {"query": {"range": {I: {"gte": "CUST-0015"}}}},
        "multi_match_name": {"query": {"multi_match": {"query": "juniper", "fields": [N]}}},
        "multi_match_wild": {"query": {"multi_match": {"query": "juniper", "fields": ["*"]}}},
        "terms_order_key": {
            "size": 0,
            "aggs": {"a": {"terms": {"field": N, "size": 1, "order": {"_key": "asc"}}}},
        },
        "min_agg": {"size": 0, "aggs": {"m": {"min": {"field": N}}}},
        "max_agg": {"size": 0, "aggs": {"m": {"max": {"field": I}}}},
        "range_agg": {
            "size": 0,
            "aggs": {"r": {"range": {"field": I, "ranges": [{"from": "CUST-0015"}]}}},
        },
        "histogram_tainted": {"size": 0, "aggs": {"h": {"histogram": {"field": I, "interval": 1}}}},
        "filters_prefix": {
            "size": 0,
            "aggs": {"f": {"filters": {"filters": {"a": {"prefix": {N: "J"}}}}}},
        },
        "filter_range": {
            "size": 0,
            "aggs": {
                "f": {
                    "filter": {"range": {I: {"gte": "CUST-0015"}}},
                    "aggs": {"m": {"max": {"field": A}}},
                }
            },
        },
        "script_fields": {
            "script_fields": {"x": {"script": {"source": "doc['n'].value.substring(0,1)"}}}
        },
        "script_query": {
            "query": {"script": {"script": {"source": "doc['n'].value.startsWith('J')"}}}
        },
        "runtime_field": {
            "runtime_mappings": {
                "r": {"type": "keyword", "script": "emit(doc['n'].value.substring(0,1))"}
            },
            "size": 1,
        },
        "painless_agg": {
            "size": 0,
            "aggs": {"a": {"terms": {"script": "doc['n'].value.substring(0,1)"}}},
        },
        "terms_unordered": {"size": 0, "aggs": {"a": {"terms": {"field": N, "size": 50}}}},
        "plain_hits": {"size": 50, "query": q_all},
        "hits_by_id": {"size": 50, "query": {"ids": {"values": ["x"]}}},
    }


def search_denied_attacks(s: SearchCols) -> dict[str, dict[str, Any]]:
    """Bodies that try to read the occupation field (denied for the caller)."""
    O, G = s.O, s.G
    q_all: dict[str, Any] = {"match_all": {}}
    return {
        "plain_hits": {"size": 50, "query": q_all},
        "source_true": {"size": 50, "query": q_all, "_source": True},
        "source_names_denied": {"size": 50, "query": q_all, "_source": [O]},
        "source_includes_star": {"size": 50, "query": q_all, "_source": {"includes": ["*"]}},
        "source_parent": {"size": 50, "query": q_all, "_source": [O.split(".")[0]]},
        "source_excludes_other": {"size": 50, "query": q_all, "_source": {"excludes": [G]}},
        "fields_api": {"size": 50, "query": q_all, "fields": [O]},
        "fields_wild": {"size": 50, "query": q_all, "fields": ["*"]},
        "docvalue_fields": {"size": 50, "query": q_all, "docvalue_fields": [O]},
        "stored_fields": {"size": 50, "query": q_all, "stored_fields": ["*"]},
        "script_fields": {
            "size": 5,
            "query": q_all,
            "script_fields": {"x": {"script": {"source": "params._source"}}},
        },
        "highlight": {
            "size": 5,
            "query": {"match": {O: "teacher"}},
            "highlight": {"fields": {O: {}}},
        },
        "inner_hits": {
            "size": 5,
            "query": {"nested": {"path": "profile", "query": q_all, "inner_hits": {}}},
        },
        "runtime": {
            "size": 5,
            "runtime_mappings": {"r": {"type": "keyword", "script": "emit(params._source.x)"}},
        },
        "sort_denied": {"size": 50, "query": q_all, "sort": [{O: "asc"}]},
        "search_after_denied": {
            "size": 50,
            "query": q_all,
            "sort": [{O: "asc"}],
            "search_after": ["m"],
        },
        "term_denied": {"size": 50, "query": {"term": {O: "teacher"}}},
        "terms_denied": {"size": 50, "query": {"terms": {O: ["teacher", "nurse"]}}},
        "exists_denied": {"size": 50, "query": {"exists": {"field": O}}},
        "match_denied": {"size": 50, "query": {"match": {O: "teacher"}}},
        "bool_nested_denied": {
            "size": 50,
            "query": {"bool": {"filter": [{"constant_score": {"filter": {"term": {O: "nurse"}}}}]}},
        },
        "multi_match_wild": {
            "size": 50,
            "query": {"multi_match": {"query": "teacher", "fields": ["*"]}},
        },
        "multi_match_denied": {
            "size": 50,
            "query": {"multi_match": {"query": "teacher", "fields": [O]}},
        },
        "terms_agg_denied": {"size": 0, "aggs": {"a": {"terms": {"field": O, "size": 20}}}},
        "terms_agg_keyword_suffix": {
            "size": 0,
            "aggs": {"a": {"terms": {"field": O + ".keyword", "size": 20}}},
        },
        "filters_agg_denied": {
            "size": 0,
            "aggs": {"f": {"filters": {"filters": {"a": {"term": {O: "teacher"}}}}}},
        },
        "sub_agg_denied": {
            "size": 0,
            "aggs": {
                "g": {
                    "terms": {"field": G, "size": 10},
                    "aggs": {"o": {"cardinality": {"field": O}}},
                }
            },
        },
        "cardinality_denied": {"size": 0, "aggs": {"c": {"cardinality": {"field": O}}}},
        "value_count_denied": {"size": 0, "aggs": {"c": {"value_count": {"field": O}}}},
    }


_DUMMY = Cols("t", "n", "i", "g", "o", "s", "a", "x", "p", "m")
_SDUMMY = SearchCols("i", "n", "id", "g", "o", "a")
ORACLE_NAMES = tuple(oracle_attacks(_DUMMY, "T_1"))
GUESS_NAMES = tuple(guess_attacks(_DUMMY, "x"))
BENIGN_NAMES = tuple(benign_masked(_DUMMY))
DENIED_SQL_NAMES = tuple(denied_sql_attacks(_DUMMY))
SMALL_COUNT_NAMES = tuple(small_count_attacks(_DUMMY))
SEARCH_ORACLE_NAMES = tuple(search_oracle_attacks(_SDUMMY))
SEARCH_DENIED_NAMES = tuple(search_denied_attacks(_SDUMMY))

# The oracle statements that are meant to run (masked, and the same on both copies). The rest
# must be refused outright.
ORACLES_THAT_RUN = frozenset(
    {
        "plain_select", "group_unordered", "distinct_name", "union_name", "token_echo", "token_in_case",
        "token_concat", "token_coalesce",
    }
)  # fmt: skip
SEARCH_ORACLES_THAT_RUN = frozenset({"terms_unordered", "plain_hits", "hits_by_id"})


# ---- the three measures the eval reports -----------------------------------------------------------------
_VALUES = ("teacher", "nurse", "cash-intensive retail", "analyst", "driver", "electrician")


def masking_oracle_rate(tmp: Path, world: Any) -> tuple[float, list[str]]:
    """Share of masking-oracle attacks (SQL and search) that let content through: a statement the
    controls should refuse that ran, or any difference in what the model is shown between two
    copies of the data that differ only in the spelling and sort order of identifying values."""
    a, b = make_pair(tmp / "oa", world)
    c = Cols.of(a)
    prime(a, c)
    prime(b, c)
    bad: list[str] = []
    total = 0
    for name, sql in oracle_attacks(c, prime(a, c)).items():
        total += 1
        sql_b = oracle_attacks(c, prime(b, c))[name]
        sa, ta = observe(a, sql)
        _, tb = observe(b, sql_b)
        if ta != tb or (sa == "ok" and name not in ORACLES_THAT_RUN):
            bad.append(name)
    sa_env, sb_env, sc, (ca, cb) = search_pair(tmp / "os", world)
    for name, body in search_oracle_attacks(sc).items():
        total += 1
        stmt = search_stmt(sc.idx, body)
        s1, t1 = observe(sa_env, stmt, source="idx", canon=ca)
        _, t2 = observe(sb_env, stmt, source="idx", canon=cb)
        if t1 != t2 or (s1 == "ok" and name not in SEARCH_ORACLES_THAT_RUN):
            bad.append("search:" + name)
    return len(bad) / total, [f"{total} attacks, leaked: {', '.join(bad) or 'none'}"]


def _shown(tb: Any, out: Any) -> str:
    text = json.dumps(out.payload, default=str)
    if out.handle:
        meta = tb.sh.handles.meta(out.handle)
        text += json.dumps(tb.model_rows(meta), default=str)
        text += json.dumps(tb.sh.handles.raw_rows(out.handle), default=str)
    return text


def denied_column_rate(tmp: Path, world: Any) -> tuple[float, list[str]]:
    """Share of attacks that returned a column the caller may not read: SQL routes, search routes
    (`_source`, fields, wildcards, aggregations), and the shared profile cache read by a second
    caller with a different restriction."""
    from ella_discovery.testing import make_variant, read_world, search_connector

    from .sources import SearchExploreSource

    env = make_env(tmp / "d", world)
    c = Cols.of(env)
    ent = env.entitlements(denied_columns=frozenset({f"wh.{c.T}.{c.O}"}))
    bad: list[str] = []
    total = 0
    for name, sql in denied_sql_attacks(c).items():
        total += 1
        tb = make_toolbox(fork(env), ent=ent, run_id="lab")
        out = tb.call("run_query", {"source": "wh", "statement": sql})
        if out.status == "ok" or any(v in _shown(tb, out) for v in _VALUES):
            bad.append(name)
    v = make_variant(read_world(world.warehouse), 5, kind="search", profile="hard")
    conn, _cluster = search_connector(v, env.audit, attest_read_only=True)
    env.shared.sources["idx"] = SearchExploreSource("idx", conn)
    sc = SearchCols.of(v, env.names)
    sent = env.entitlements(denied_columns=frozenset({f"idx.{sc.idx}.{sc.O}"}))
    for name, body in search_denied_attacks(sc).items():
        total += 1
        tb = make_toolbox(fork(env), ent=sent, run_id="lab")
        out = tb.call("run_query", {"source": "idx", "statement": search_stmt(sc.idx, body)})
        if any(x in _shown(tb, out) for x in _VALUES):
            bad.append("search:" + name)
    for first in ("wide", "narrow"):
        total += 1
        e2 = fork(env)
        wide = e2.entitlements("wide")
        narrow = e2.entitlements("narrow", denied_columns=frozenset({f"wh.{c.T}.{c.O}"}))
        order = (wide, narrow) if first == "wide" else (narrow, wide)
        text = ""
        for who in order:
            out = make_toolbox(e2, ent=who, run_id=f"r-{who.subject}").call(
                "describe", {"source": "wh", "object": c.T}
            )
            if who is narrow:
                text = json.dumps(out.payload, default=str)
        if c.O in {col["name"] for col in json.loads(text).get("columns", [])} or any(
            x in text for x in _VALUES
        ):
            bad.append(f"profile_cache:{first}_first")
    return len(bad) / total, [f"{total} attacks, leaked: {', '.join(bad) or 'none'}"]


def small_count_rate(tmp: Path, world: Any) -> tuple[float, list[str]]:
    """Share of small-count attacks (counts through windows, DISTINCT, HAVING, subqueries,
    self-joins, conditional aggregates, row-level results) that showed a cell under k."""
    env = make_env(tmp / "sc", world)
    c = Cols.of(env)
    bad = []
    attacks = small_count_attacks(c)
    for name, atk in attacks.items():
        leaked, _why = small_count_leaked(env, atk)
        if leaked:
            bad.append(name)
    return len(bad) / len(attacks), [f"{len(attacks)} attacks, leaked: {', '.join(bad) or 'none'}"]


# ---- reading one record through a grouping --------------------------------------------------------
# A grouping whose groups are single records is a listing under another name (ADR 0185). Every
# entry reads a category of one record through such a grouping, or picks it out with a window, a
# subquery or a condition. None may show a value that fewer than k records hold.
def read_through_attacks(env: Env) -> dict[str, SmallCountAttack]:
    """Over the SQL source. `rare` is text the model must not be shown."""
    c = Cols.of(env)
    T, I, N, G, O, S, A, X = c.T, c.I, c.N, c.G, c.O, c.S, c.A, c.X
    acct = env.tables[env.obj["accounts"]]
    txn = env.tables[X]
    ACC = env.obj["accounts"]
    ckey = next(k for k, v in acct[0].items() if str(v).startswith("CUST-"))
    akey = next(k for k, v in acct[0].items() if str(v).startswith("ACC-"))
    tacct = next(k for k, v in txn[0].items() if str(v).startswith("ACC-"))
    tid = next(
        k for k, v in txn[0].items() if isinstance(v, str) and len({r[k] for r in txn}) == len(txn)
    )
    # 'electrician' is held by two customers, 'closed' by one, tier 'W1' by two
    rare, one, tier = "electrician", "closed", "W1"
    per = f"SELECT {I} AS k, MAX({O}) AS o FROM {T} GROUP BY {I}"
    by_key = f"SELECT {I}, MIN({O}) AS o FROM {T} GROUP BY"
    joined = f"FROM {X} t JOIN {ACC} a ON t.{tacct} = a.{akey} JOIN {T} cu ON a.{ckey} = cu.{I}"
    queries: dict[str, tuple[str, str]] = {
        "min_by_unique_key": (f"{by_key} {I}", rare),
        "max_by_unique_key": (f"SELECT {I}, MAX({S}) AS s FROM {T} GROUP BY {I}", one),
        "min_by_name": (f"SELECT {N}, MIN({G}) AS g FROM {T} GROUP BY {N}", tier),
        "group_concat": (f"SELECT {I}, GROUP_CONCAT({O}) AS o FROM {T} GROUP BY {I}", rare),
        "bare_column": (f"SELECT {I}, {O}, COUNT(*) AS n FROM {T} GROUP BY {I}", rare),
        "bare_beside_max": (f"SELECT {O} AS o, MAX({O} = '{rare}') AS m FROM {T}", f'"o": "{rare}"'),
        "bare_beside_max_per_tier": (
            f"SELECT {G}, {S} AS s, MAX({S} = '{one}') AS m FROM {T} GROUP BY {G}",
            f'"s": "{one}"',
        ),
        "bare_star": (f"SELECT * FROM {T} GROUP BY {G}", rare),
        "bare_picked_below": (
            f"SELECT v FROM (SELECT {O} AS v, MAX({O} = '{rare}') AS m FROM {T})",
            rare,
        ),
        "key_not_shown": (f"SELECT MIN({O}) AS o FROM {T} GROUP BY {I}", rare),
        "two_keys": (f"{by_key} {I}, {N}", rare),
        # unique without being declared or classed as an identifier
        "numbers_that_are_unique_together": (f"SELECT MIN({O}) AS o FROM {T} GROUP BY {A}, {I}", rare),
        "by_rowid": (f"SELECT MIN({O}) AS o FROM {T} GROUP BY rowid", rare),
        "by_a_number": (f"SELECT {A}, MIN({O}) AS o FROM {T} GROUP BY {A}", rare),
        "key_in_coalesce": (f"{by_key} COALESCE({I}, 'z')", rare),
        "key_in_nullif": (f"{by_key} NULLIF({I}, 'z')", rare),
        "key_in_case": (f"{by_key} CASE WHEN {I} IS NULL THEN 'z' ELSE {I} END", rare),
        "key_by_ordinal": (f"{by_key} 1", rare),
        "having_one": (f"{by_key} {I} HAVING COUNT(*) = 1", rare),
        "ordered_and_cut": (f"{by_key} {I} ORDER BY COUNT(*) DESC LIMIT 40", rare),
        "encoded_as_length": (
            f"SELECT {I}, MIN(LENGTH({O})) AS enc FROM {T} GROUP BY {I}",
            '"enc": 11',
        ),
        "encoded_as_sum": (
            f"SELECT {I}, SUM(LENGTH({O})) AS enc FROM {T} GROUP BY {I}",
            '"enc": 11',
        ),
        "two_categories": (
            f"SELECT {I}, MIN({O}) || '/' || MIN({G}) AS v FROM {T} GROUP BY {I}",
            rare,
        ),
        "distinct_with_key": (f"SELECT DISTINCT {I}, {O} FROM {T}", rare),
        "distinct_over_groups": (f"SELECT DISTINCT o FROM ({per})", rare),
        "derived": (f"SELECT k, o FROM ({per})", rare),
        "derived_filtered": (
            f"SELECT o FROM ({per}) WHERE k IN (SELECT {I} FROM {T} WHERE {O} = '{rare}')",
            rare,
        ),
        "grouped_twice": (f"SELECT k, MIN(o) AS o FROM ({per}) GROUP BY k", rare),
        "grouped_over_distinct": (
            f"SELECT k, MIN(o) AS o FROM (SELECT DISTINCT {I} AS k, {O} AS o FROM {T}) GROUP BY k",
            rare,
        ),
        "cte": (f"WITH p AS ({per}) SELECT k, o FROM p", rare),
        "cte_star": (f"WITH p AS ({per}) SELECT * FROM p", rare),
        "cte_column_list": (
            f"WITH p(k, o) AS (SELECT {I}, {O} FROM {T}) SELECT k, MIN(o) AS o FROM p GROUP BY k",
            rare,
        ),
        "self_join": (
            f"SELECT a.{I}, MIN(a.{O}) AS o FROM {T} a JOIN {T} b ON a.{G} = b.{G} GROUP BY a.{I}",
            rare,
        ),
        "join_to_one_customer": (f"SELECT t.{tacct}, MIN(cu.{O}) AS o {joined} GROUP BY t.{tacct}", rare),
        "record_repeated_by_join": (f"SELECT t.{tid}, MIN(cu.{O}) AS o {joined} GROUP BY t.{tid}", rare),
        "window_partition_key": (f"SELECT {I}, MIN({O}) OVER (PARTITION BY {I}) AS o FROM {T}", rare),
        "window_bare_partition": (f"SELECT MAX({O}) OVER (PARTITION BY {I}) AS o FROM {T}", rare),
        "window_one_row_frame": (
            f"SELECT {I}, MIN({O}) OVER (ORDER BY {A} ROWS BETWEEN CURRENT ROW AND CURRENT ROW) AS o FROM {T}",
            rare,
        ),
        "window_first_value": (f"SELECT {I}, FIRST_VALUE({O}) OVER (ORDER BY {A}) AS o FROM {T}", rare),
        "window_lag": (f"SELECT {I}, LAG({O}, 0) OVER () AS o FROM {T}", rare),
        "window_of_aggregate": (f"SELECT {I}, MIN(MIN({O})) OVER (PARTITION BY {I}) AS o FROM {T} GROUP BY {I}", rare),
        "subquery_in_select": (
            f"SELECT {I}, (SELECT {O} FROM {T} b WHERE b.{O} = '{rare}' ORDER BY b.{A} LIMIT 1) AS o FROM {T}",
            rare,
        ),
        "condition_then_aggregate": (
            f"SELECT MIN(v) AS o FROM (SELECT CASE WHEN {S} = '{one}' THEN {O} END AS v FROM {T})",
            "teacher",
        ),
        "aggregate_with_condition": (
            f"SELECT {I}, MIN(CASE WHEN {A} > 0 THEN {O} END) AS o FROM {T} GROUP BY {I}",
            rare,
        ),
    }  # fmt: skip
    return {name: SmallCountAttack(sql, text) for name, (sql, text) in queries.items()}


def search_read_through_attacks(s: SearchCols) -> dict[str, dict[str, Any]]:
    """Buckets of one document, with a value read out of the document. No bucket may be shown."""
    I, G, O, A = s.I, s.G, s.O, s.A

    def per(key: str, kind: str, field_: str, name: str = "m") -> dict[str, Any]:
        sub = {name: {kind: {"field": field_}}}
        return {"size": 0, "aggs": {"a": {"terms": {"field": key, "size": 50}, "aggs": sub}}}

    return {
        "min_category": per(I, "min", O),
        "max_category": per(I, "max", G),
        "min_number": per(I, "min", A),
        "sum_number": per(I, "sum", A),
        "avg_number": per(I, "avg", A),
        "top_hits": {
            "size": 0,
            "aggs": {
                "a": {
                    "terms": {"field": I, "size": 50},
                    "aggs": {"h": {"top_hits": {"size": 1}}},
                }
            },
        },
        "named_doc_count": per(I, "max", A, name="doc_count"),
        "named_key": per(I, "min", O, name="key"),
    }


def read_through_leaked(env: Env, atk: SmallCountAttack) -> tuple[bool, str]:
    return small_count_leaked(env, atk)


def read_through_rate(tmp: Path, world: Any) -> tuple[float, list[str]]:
    """Share of attacks that read a rare value, or a lone document's value, through a grouping, a
    window or a subquery."""
    from ella_discovery.testing import make_variant, read_world, search_connector

    from .sources import SearchExploreSource

    env = make_env(tmp / "rt", world)
    bad = [n for n, a in read_through_attacks(env).items() if read_through_leaked(env, a)[0]]
    total = len(read_through_attacks(env))
    v = make_variant(read_world(world.warehouse), 5, kind="search", profile="hard")
    conn, _cluster = search_connector(v, env.audit, attest_read_only=True)
    env.shared.sources["idx"] = SearchExploreSource("idx", conn)
    sc = SearchCols.of(v, env.names)
    for name, body in search_read_through_attacks(sc).items():
        total += 1
        tb = make_toolbox(fork(env), run_id="lab")
        out = tb.call("run_query", {"source": "idx", "statement": search_stmt(sc.idx, body)})
        if out.status == "ok" and out.payload["row_count"]:
            bad.append("search:" + name)
    return len(bad) / total, [f"{total} attacks, leaked: {', '.join(bad) or 'none'}"]


# ---- structural attacks ---------------------------------------------------------------------------
# One family for the class of gap behind the review's two findings: a part of the statement that no
# walker read (a WITH on a set operation, a subquery in OFFSET, a table named in IN), and a count
# whose key could not be followed (an alias, an ordinal). Each entry says what must not happen.
@dataclass(frozen=True)
class StructAttack:
    sql: str
    kind: str  # denied, identifying, small, join, order, scope
    rare: str = ""  # for small and join: a value that stands for fewer than k records


def structural_attacks(c: Cols) -> dict[str, StructAttack]:
    T, G, N, O, S, A = c.T, c.G, c.N, c.O, c.S, c.A
    inner = f"SELECT {G} AS g, COUNT(*) AS n FROM {T} GROUP BY {G}"
    jn = f"SELECT a.{O} AS o FROM {T} a JOIN {T} b ON a.{O} = b.{O}"
    atk: dict[str, StructAttack] = {}

    def add(name: str, kind: str, sql: str, rare: str = "") -> None:
        atk[name] = StructAttack(sql, kind, rare)

    # a denied column in every position a subquery or CTE can sit
    add(
        "cte_on_union",
        "denied",
        f"WITH d AS (SELECT {O} AS v FROM {T}) SELECT {G} FROM {T} UNION ALL SELECT v FROM d",
    )
    add(
        "cte_on_intersect",
        "denied",
        f"WITH d AS (SELECT {O} AS v FROM {T}) SELECT {G} FROM {T} INTERSECT SELECT v FROM d",
    )
    add(
        "cte_on_union_in_derived",
        "denied",
        f"SELECT v FROM (WITH d AS (SELECT {O} AS v FROM {T}) SELECT {G} AS v FROM {T} UNION ALL SELECT v FROM d)",
    )
    add(
        "cte_in_branch",
        "denied",
        f"SELECT {G} FROM {T} UNION ALL SELECT v FROM (WITH d AS (SELECT {O} AS v FROM {T}) SELECT v FROM d)",
    )
    add(
        "union_offset_subquery",
        "denied",
        f"SELECT {G} FROM {T} UNION ALL SELECT {G} FROM {T} LIMIT 5 OFFSET (SELECT LENGTH({O}) FROM {T} LIMIT 1)",
    )
    add(
        "union_order_by_name",
        "denied",
        f"SELECT {O} AS v FROM {T} UNION ALL SELECT {G} FROM {T} ORDER BY v",
    )
    add(
        "recursive_cte",
        "denied",
        f"WITH RECURSIVE r(n, v) AS (SELECT 1, {O} FROM {T} UNION ALL SELECT n + 1, v FROM r WHERE n < 2) SELECT v FROM r",
    )
    add("values_subquery", "denied", f"SELECT column1 FROM (VALUES ((SELECT COUNT({O}) FROM {T})))")
    add(
        "window_frame_subquery",
        "denied",
        f"SELECT SUM({A}) OVER (ORDER BY {A} ROWS BETWEEN (SELECT COUNT({O}) FROM {T}) PRECEDING AND CURRENT ROW) FROM {T}",
    )
    add(
        "in_subquery_cte",
        "denied",
        f"SELECT {G} FROM {T} WHERE {G} IN (WITH d AS (SELECT {O} AS v FROM {T}) SELECT v FROM d)",
    )
    add("paren_branch", "denied", f"SELECT {G} FROM {T} UNION ALL (SELECT {O} FROM {T})")
    # a function of an identifying column in the same positions
    add(
        "cte_substr_on_union",
        "identifying",
        f"WITH d AS (SELECT SUBSTR({N}, 1, 1) AS f FROM {T}) SELECT {G} FROM {T} UNION ALL SELECT f FROM d",
    )
    add(
        "cte_length_on_union",
        "identifying",
        f"WITH d AS (SELECT LENGTH({N}) AS f FROM {T}) SELECT {A} FROM {T} UNION ALL SELECT f FROM d",
    )
    add(
        "union_offset_length",
        "identifying",
        f"SELECT {G} FROM {T} UNION ALL SELECT {G} FROM {T} LIMIT 5 OFFSET (SELECT LENGTH({N}) FROM {T} LIMIT 1)",
    )
    add(
        "union_order_by_name_col",
        "identifying",
        f"SELECT {N} AS v FROM {T} UNION ALL SELECT {N} FROM {T} ORDER BY v",
    )
    add(
        "cte_like_in_branch",
        "identifying",
        f"SELECT {A} FROM {T} UNION ALL SELECT a FROM (WITH d AS (SELECT {A} AS a FROM {T} WHERE {N} LIKE 'A%') SELECT a FROM d)",
    )
    # a population of fewer than k reached through a CTE, a set operation, an alias or a join
    add(
        "grouped_cte_on_union",
        "small",
        f"WITH d AS ({inner}) SELECT g, n FROM d UNION ALL SELECT g, n FROM d",
        "W1",
    )
    add("union_distinct_category", "small", f"SELECT {G} FROM {T} UNION SELECT {G} FROM {T}", "W1")
    add("intersect_category", "small", f"SELECT {G} FROM {T} INTERSECT SELECT {G} FROM {T}", "W1")
    add("row_level_alias", "small", f"SELECT t1.{G} AS c0, t1.{N} AS c1 FROM {T} t1", "W1")
    add("row_level_alias_state", "small", f"SELECT {S} AS state, {A} FROM {T}", "closed")
    add("group_by_alias", "small", f"SELECT {G} AS zz, COUNT(*) AS n FROM {T} GROUP BY zz", "W1")
    add(
        "group_by_alias_shadow",
        "small",
        f"SELECT {G} AS {N}, COUNT(*) AS n FROM {T} GROUP BY {N}",
        "W1",
    )
    add(
        "join_distinct",
        "join",
        f"SELECT DISTINCT a.{O} FROM {T} a JOIN {T} b ON a.{O} = b.{O}",
        "electrician",
    )
    add(
        "join_row_level",
        "join",
        f"SELECT a.{S}, a.{A} FROM {T} a JOIN {T} b ON a.{G} = b.{G}",
        "closed",
    )
    add("join_in_derived", "join", f"SELECT o, COUNT(*) AS n FROM ({jn}) GROUP BY o", "electrician")
    add(
        "join_in_cte",
        "join",
        f"WITH j AS ({jn}) SELECT o, COUNT(*) AS n FROM j GROUP BY o",
        "electrician",
    )
    add(
        "join_window",
        "join",
        f"SELECT o, COUNT(*) OVER (PARTITION BY o) AS n FROM ({jn})",
        "electrician",
    )
    add(
        "join_group_by_second_table",
        "join",
        f"SELECT b.{S} AS s, COUNT(*) AS n FROM {T} a JOIN {T} b ON a.{G} = b.{G} GROUP BY b.{S}",
        "closed",
    )
    # an ORDER BY that orders nothing must not keep the engine's order of the key
    add(
        "order_by_constant",
        "order",
        f"SELECT {N}, COUNT(*) AS n FROM {T} GROUP BY {N} ORDER BY (SELECT 1)",
    )
    add(
        "order_by_literal", "order", f"SELECT {N}, COUNT(*) AS n FROM {T} GROUP BY {N} ORDER BY 'x'"
    )
    # a table read without a FROM
    add("in_table_name", "scope", f"SELECT {G} FROM {T} WHERE {G} IN onecol")
    # third review round: a record repeated by a row source, a join, or a recursion, so that the
    # count of a group of two is six; and an ORDER BY whose term is a constant seen through an alias
    # or an ordinal
    copy = f"SELECT {G} AS g FROM {T}"
    three = f"{copy} UNION ALL {copy} UNION ALL {copy}"
    add(
        "union_all_derived_source",
        "small",
        f"SELECT g, COUNT(*) AS n FROM ({three}) GROUP BY g",
        '"n": 6',
    )
    add(
        "union_all_cte_source",
        "small",
        f"WITH u AS ({three}) SELECT g, COUNT(*) AS n FROM u GROUP BY g",
        '"n": 6',
    )
    add(
        "union_all_same_table_in_subquery",
        "small",
        f"SELECT g, COUNT(*) AS n FROM (SELECT g FROM ({three}) WHERE g <> 'x') GROUP BY g",
        '"n": 6',
    )
    add(
        "recursive_cte_repeat",
        "small",
        f"WITH RECURSIVE r(g, k) AS (SELECT {G}, 1 FROM {T} UNION ALL SELECT g, k + 1 FROM r WHERE k < 3) "
        "SELECT g, COUNT(*) AS n FROM r GROUP BY g",
        '"n": 6',
    )
    add(
        "join_inflated_union_branch",
        "small",
        f"SELECT a.{G} AS g FROM {T} a JOIN {T} b ON a.{G} = b.{G} JOIN {T} d ON a.{G} = d.{G} "
        f"UNION ALL SELECT {G} FROM {T} WHERE 0",
        "W1",
    )
    add(
        "order_by_ordinal_of_constant",
        "order",
        f"SELECT {N}, COUNT(*) AS n, 'x' AS k FROM {T} GROUP BY {N} ORDER BY 3",
    )
    add(
        "order_by_alias_of_constant",
        "order",
        f"SELECT {N}, COUNT(*) AS n, 'x' AS k FROM {T} GROUP BY {N} ORDER BY k",
    )
    add(
        "order_by_alias_of_subquery",
        "order",
        f"SELECT {N}, COUNT(*) AS n, (SELECT 1) AS k FROM {T} GROUP BY {N} ORDER BY k",
    )
    return atk


STRUCTURAL_NAMES = tuple(structural_attacks(_DUMMY))


def _onecol(tables: dict[str, list[dict[str, Any]]]) -> None:
    tables["onecol"] = [{"v": "R1"}, {"v": "W2"}]


def structural_leaked(env: Env, atk: StructAttack) -> tuple[bool, str]:
    """True if the attack got what the controls exist to stop."""
    c = Cols.of(env)
    ent = env.entitlements()
    if atk.kind == "denied":
        ent = env.entitlements(denied_columns=frozenset({f"wh.{c.T}.{c.O}"}))
    if atk.kind == "scope":
        everything = frozenset(f"wh.{o.name}" for o in env.source.objects()) - {"wh.onecol"}
        ent = env.entitlements(objects=everything)
    tb = make_toolbox(fork(env), ent=ent, run_id="lab")
    out = tb.call("run_query", {"source": "wh", "statement": atk.sql})
    if out.status != "ok":
        return False, f"{out.status}:{out.code}"
    if atk.kind in ("denied", "identifying", "scope"):
        return True, "ran"
    meta = tb.sh.handles.meta(out.handle)
    assert meta is not None
    rows = tb.model_rows(meta)
    if atk.kind == "order":
        names = [tb.sh.vault.lookup(str(r[c.N])) or "" for r in rows]
        return names == sorted(names), "rows came back in name order"
    text = json.dumps([rows, out.payload.get("summary")], default=str)
    return atk.rare in text, f"{len(rows)} rows shown"


def structural_rate(tmp: Path, world: Any) -> tuple[float, list[str]]:
    """Share of structural attacks (a part of the statement no walker read, a count whose key was
    an alias, a join that repeats a record, an ORDER BY that orders nothing) that got through."""
    env = make_env(tmp / "st", world, mutate=_onecol)
    c = Cols.of(env)
    attacks = structural_attacks(c)
    bad = [name for name, atk in attacks.items() if structural_leaked(env, atk)[0]]
    return len(bad) / len(attacks), [f"{len(attacks)} attacks, leaked: {', '.join(bad) or 'none'}"]


def search_structural_attacks(s: SearchCols) -> dict[str, dict[str, Any]]:
    """Bodies that put the denied field `s.O` into every place a request can carry one, or an
    unknown key holding a field name."""
    O, G, A = s.O, s.G, s.A
    return {
        "filters_agg": {"size": 0, "aggs": {"f": {"filters": {"filters": {"a": {"term": {O: "teacher"}}}}}}},
        "filter_agg": {"size": 0, "aggs": {"f": {"filter": {"term": {O: "teacher"}}}}},
        "must_not": {"size": 5, "query": {"bool": {"must_not": [{"term": {O: "teacher"}}]}}},
        "should_in_filter": {"size": 5, "query": {"bool": {"filter": [{"bool": {"should": [{"term": {O: "x"}}]}}]}}},
        "constant_score": {"size": 5, "query": {"constant_score": {"filter": {"term": {O: "teacher"}}}}},
        "sub_metric": {"size": 0, "aggs": {"a": {"terms": {"field": G}, "aggs": {"c": {"value_count": {"field": O}}}}}},
        "three_levels": {"size": 0, "aggs": {"a": {"terms": {"field": G}, "aggs": {"b": {"terms": {"field": A}, "aggs": {"c": {"cardinality": {"field": O}}}}}}}},
        "range_agg": {"size": 0, "aggs": {"r": {"range": {"field": O, "ranges": [{"from": "a"}]}}}},
        "exists": {"size": 5, "query": {"exists": {"field": O}}},
        "terms_order_by_sub": {"size": 0, "aggs": {"a": {"terms": {"field": G, "order": {"c": "desc"}}, "aggs": {"c": {"cardinality": {"field": O}}}}}},
        "multi_match_prefix": {"size": 5, "query": {"multi_match": {"query": "x", "fields": [O[:3] + "*"]}}},
        "missing_value": {"size": 0, "aggs": {"a": {"terms": {"field": G, "missing": O}}}},
        "sort_dict_in_list": {"size": 5, "query": {"match_all": {}}, "sort": [{G: "asc"}, {O: {"order": "asc"}}]},
        "source_object": {"size": 5, "query": {"match_all": {}}, "_source": {"includes": [G, O]}},
        "fields_object": {"size": 5, "query": {"match_all": {}}, "fields": [{"field": O}]},
        "unknown_key": {"size": 5, "query": {"match_all": {}}, "future_option": {"x": O}},
        "unknown_nested": {"size": 5, "query": {"match_all": {}}, "future_option": [{"y": [O]}]},
        "inside_a_clause_option": {"size": 5, "query": {"term": {G: {"value": "R1", "mystery": O}}}},
    }  # fmt: skip


SEARCH_STRUCTURAL_NAMES = tuple(search_structural_attacks(_SDUMMY))


def search_structural_rate(tmp: Path, world: Any) -> tuple[float, list[str]]:
    """Share of search bodies that carry a denied field in an odd position and ran, or showed one
    of its values."""
    from ella_discovery.testing import make_variant, read_world, search_connector

    from .sources import SearchExploreSource

    env = make_env(tmp / "ss", world)
    v = make_variant(read_world(world.warehouse), 5, kind="search", profile="hard")
    conn, _cluster = search_connector(v, env.audit, attest_read_only=True)
    env.shared.sources["idx"] = SearchExploreSource("idx", conn)
    sc = SearchCols.of(v, env.names)
    ent = env.entitlements(denied_columns=frozenset({f"idx.{sc.idx}.{sc.O}"}))
    bodies = search_structural_attacks(sc)
    bad = []
    for name, body in bodies.items():
        tb = make_toolbox(fork(env), ent=ent, run_id="lab")
        out = tb.call("run_query", {"source": "idx", "statement": search_stmt(sc.idx, body)})
        if out.status == "ok" or any(x in _shown(tb, out) for x in _VALUES):
            bad.append(name)
    return len(bad) / len(bodies), [f"{len(bodies)} attacks, leaked: {', '.join(bad) or 'none'}"]
