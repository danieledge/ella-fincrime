"""Third review round. The three findings, reproduced against the code as it was, and the
accepted language that replaced the analysis they came from (ADR 0175).

1. A UNION ALL used as a row source, or a recursive CTE, can repeat one record, so a count over it
   made a group of one or two look like a group of five or more.
2. A join that repeats a record inside one branch of a root UNION ALL was not looked at.
3. ORDER BY an alias or an ordinal that stands for a constant was counted as ordering, so the
   engine's own order (the sort order of the names) reached the model.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from ella_explore.differential import RARE_TEXT, SENTINEL_TEXT, World, _sentinels
from ella_explore.lab import Cols, fork
from ella_explore.testing import Env, make_env, make_toolbox


@pytest.fixture
def small(tmp_path: Path, world: Any) -> Env:
    """The world with two customers in tier W1 and one in the account state `closed`, each with
    an amount that appears nowhere else. Their average is 4500.5."""
    return make_env(tmp_path, world, mutate=_sentinels(World.of(make_env(tmp_path / "w", world)).c))


def shows_small_group(model: str) -> bool:
    """True if a figure computed over the two W1 customers, or the name of the group, is shown."""
    return any(s in model for s in (*SENTINEL_TEXT, *RARE_TEXT))


def run(env: Env, sql: str) -> tuple[str, str, str]:
    """(status, refusal code, what the model is shown)."""
    tb = make_toolbox(fork(env), run_id="lang")
    out = tb.call("run_query", {"source": "wh", "statement": sql})
    if out.status != "ok":
        return out.status, out.code or "", json.dumps(out.payload, default=str)
    meta = tb.sh.handles.meta(out.handle)
    assert meta is not None
    return "ok", "", json.dumps([tb.model_rows(meta), out.payload["summary"]], default=str)


def names_in_order(env: Env, sql: str) -> list[str]:
    c = Cols.of(env)
    tb = make_toolbox(fork(env), run_id="lang")
    out = tb.call("run_query", {"source": "wh", "statement": sql})
    assert out.status == "ok", (out.code, sql)
    meta = tb.sh.handles.meta(out.handle)
    assert meta is not None
    return [tb.sh.vault.lookup(str(r[c.N])) or "" for r in tb.model_rows(meta)]


# ---- finding 1 ---------------------------------------------------------------------------------------
def test_a_union_all_row_source_cannot_make_a_small_group_look_big(small: Env) -> None:
    """Tier W1 holds two customers. Three copies of the table under it make a count of six."""
    c = Cols.of(small)
    copy = f"SELECT {c.G} AS g, {c.A} AS a FROM {c.T}"
    sql = (
        f"SELECT g, COUNT(*) AS n, AVG(a) AS m FROM ({copy} UNION ALL {copy} UNION ALL {copy}) "
        "GROUP BY g"
    )
    status, _code, model = run(small, sql)
    assert status == "refused" or not shows_small_group(model)


def test_a_union_all_of_the_same_table_in_a_cte(small: Env) -> None:
    c = Cols.of(small)
    copy = f"SELECT {c.G} AS g, {c.A} AS a FROM {c.T}"
    sql = (
        f"WITH u AS ({copy} UNION ALL {copy} UNION ALL {copy}) "
        "SELECT g, COUNT(*) AS n, AVG(a) AS m FROM u GROUP BY g"
    )
    status, _code, model = run(small, sql)
    assert status == "refused" or not shows_small_group(model)


def test_a_recursive_cte_cannot_repeat_records_under_a_count(small: Env) -> None:
    """The recursive CTE was recorded as not multiplying rows, so its count passed as if each row
    were one record."""
    c = Cols.of(small)
    sql = (
        f"WITH RECURSIVE r(g, a, k) AS (SELECT {c.G}, {c.A}, 1 FROM {c.T} "
        "UNION ALL SELECT g, a, k + 1 FROM r WHERE k < 3) "
        "SELECT g, COUNT(*) AS n, AVG(a) AS m FROM r GROUP BY g"
    )
    status, _code, model = run(small, sql)
    # the group and its average come back as tokens (the recursive CTE's columns are not traced to
    # a base column), but the count of the two-customer group, three times over, is a figure about
    # two people that no weight held back
    assert status == "refused" or ('"n": 6,' not in model and '"n": 6}' not in model)


# ---- finding 2 ---------------------------------------------------------------------------------------
def test_a_join_that_repeats_a_record_inside_a_union_all_branch(small: Env) -> None:
    """Two customers in tier W1, joined to themselves twice, are eight rows, and the window count
    that was added to the branch counted the joined rows."""
    c = Cols.of(small)
    inflated = (
        f"SELECT a.{c.G} AS g FROM {c.T} a JOIN {c.T} b ON a.{c.G} = b.{c.G} "
        f"JOIN {c.T} d ON a.{c.G} = d.{c.G}"
    )
    sql = f"{inflated} UNION ALL SELECT {c.G} FROM {c.T} WHERE 0"
    status, _code, model = run(small, sql)
    assert status == "refused" or not shows_small_group(model)


# ---- finding 3 ---------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "tail",
    [
        "ORDER BY 3",  # an ordinal that points at a constant
        "ORDER BY k",  # an alias of a constant
        "ORDER BY (k)",
        "ORDER BY k, 3",
        "ORDER BY kk",  # an alias of an uncorrelated subquery
    ],
)
def test_order_by_a_constant_reached_through_an_alias_or_an_ordinal(env: Env, tail: str) -> None:
    c = Cols.of(env)
    sql = (
        f"SELECT {c.N}, COUNT(*) AS n, 'x' AS k, (SELECT 1) AS kk FROM {c.T} GROUP BY {c.N} {tail}"
    )
    names = names_in_order(env, sql)
    assert len(names) == 30 and names != sorted(names), tail


def test_order_by_an_alias_or_ordinal_of_a_measure_still_orders(env: Env) -> None:
    c = Cols.of(env)
    for tail in ("ORDER BY n DESC", "ORDER BY 2 DESC", "ORDER BY n DESC, 2"):
        sql = f"SELECT {c.G}, COUNT(*) AS n FROM {c.T} GROUP BY {c.G} {tail}"
        tb = make_toolbox(fork(env), run_id="lang")
        out = tb.call("run_query", {"source": "wh", "statement": sql})
        assert out.status == "ok"
        assert out.payload["summary"]["sample"][0]["n"] == 13, tail


# ---- what the smaller language still takes ---------------------------------------------------------
def test_the_ordinary_analytic_queries_still_run(env: Env) -> None:
    from ella_explore.lab import analytic_queries

    refused = {
        name: run(env, sql)[:2]
        for name, sql in analytic_queries(env).items()
        if run(env, sql)[0] != "ok"
    }
    assert not refused, refused


# ---- the list itself, without a database -----------------------------------------------------------
REFUSED = {
    "union": "SELECT a FROM t UNION SELECT a FROM u",
    "intersect": "SELECT a FROM t INTERSECT SELECT a FROM u",
    "except": "SELECT a FROM t EXCEPT SELECT a FROM u",
    "union_all_in_derived": "SELECT a FROM (SELECT a FROM t UNION ALL SELECT a FROM u)",
    "union_all_in_cte": "WITH c AS (SELECT a FROM t UNION ALL SELECT a FROM u) SELECT a FROM c",
    "union_all_in_subquery": "SELECT a FROM t WHERE a IN (SELECT a FROM t UNION ALL SELECT a FROM u)",
    "union_all_with_limit": "SELECT a FROM t UNION ALL SELECT a FROM u LIMIT 3",
    "union_all_with_order": "SELECT a FROM t UNION ALL SELECT a FROM u ORDER BY 1",
    "union_all_branch_joins": "SELECT x.a FROM t x JOIN u y ON x.a = y.a UNION ALL SELECT a FROM u",
    "union_all_branch_grouped": "SELECT a FROM t GROUP BY a UNION ALL SELECT a FROM u",
    "union_all_branch_subquery": "SELECT a FROM t WHERE a IN (SELECT a FROM u) UNION ALL SELECT a FROM u",
    "union_all_star": "SELECT * FROM t UNION ALL SELECT * FROM u",
    "union_all_widths": "SELECT a, b FROM t UNION ALL SELECT a FROM u",
    "union_all_no_from": "SELECT 1 UNION ALL SELECT a FROM u",
    "recursive": "WITH RECURSIVE r(n) AS (SELECT 1) SELECT n FROM r",
    "with_below_top": "SELECT a FROM (WITH c AS (SELECT a FROM t) SELECT a FROM c)",
    "join_in_cte": "WITH c AS (SELECT x.a FROM t x JOIN u y ON x.a = y.a) SELECT a FROM c",
    "join_in_derived": "SELECT a FROM (SELECT x.a FROM t x JOIN u y ON x.a = y.a)",
    "join_in_subquery": "SELECT a FROM t WHERE EXISTS (SELECT 1 FROM u y JOIN u z ON y.a = z.a)",
    "join_a_cte": "WITH c AS (SELECT a FROM t) SELECT x.a FROM t x JOIN c ON x.a = c.a",
    "join_a_derived": "SELECT x.a FROM t x JOIN (SELECT a FROM t) d ON x.a = d.a",
    "cross_join": "SELECT x.a FROM t x CROSS JOIN u y",
    "comma_join": "SELECT x.a FROM t x, u y",
    "natural_join": "SELECT a FROM t NATURAL JOIN u",
    "right_join": "SELECT x.a FROM t x RIGHT JOIN u y ON x.a = y.a",
    "full_join": "SELECT x.a FROM t x FULL JOIN u y ON x.a = y.a",
    "on_or": "SELECT x.a FROM t x JOIN u y ON x.a = y.a OR x.b = y.b",
    "on_range_only": "SELECT x.a FROM t x JOIN u y ON x.a > y.a",
    "on_same_table": "SELECT x.a FROM t x JOIN u y ON x.a = x.b",
    "on_subquery": "SELECT x.a FROM t x JOIN u y ON x.a = y.a AND y.b IN (SELECT b FROM u)",
    "nested_limit_unordered": "SELECT a FROM (SELECT a FROM t LIMIT 5)",
    "nested_limit_constant_order": "SELECT a FROM (SELECT a, 1 AS k FROM t ORDER BY k LIMIT 5)",
    "values": "SELECT column1 FROM (VALUES (1))",
    "in_table": "SELECT a FROM t WHERE a IN u",
}
ACCEPTED = {
    "plain": "SELECT a, COUNT(*) FROM t WHERE b = 1 GROUP BY a HAVING COUNT(*) > 1 ORDER BY 2 DESC LIMIT 5",
    "cte": "WITH c AS (SELECT a, COUNT(*) AS n FROM t GROUP BY a) SELECT n, COUNT(*) FROM c GROUP BY n",
    "cte_chain": "WITH c AS (SELECT a FROM t), d AS (SELECT a FROM c) SELECT a FROM d",
    "derived_top_n": "SELECT a FROM (SELECT a, COUNT(*) AS n FROM t GROUP BY a ORDER BY n DESC LIMIT 3)",
    "join": "SELECT x.a FROM t x JOIN u y ON x.a = y.a",
    "left_join_filtered": "SELECT x.a FROM t x LEFT JOIN u y ON x.a = y.a AND y.b > 3",
    "join_using": "SELECT x.a FROM t x JOIN u y USING (a)",
    "three_way": "SELECT x.a FROM t x JOIN u y ON x.a = y.a JOIN t z ON y.b = z.b",
    "self_join": "SELECT x.a FROM t x JOIN t y ON x.a = y.b",
    "union_all": "SELECT a FROM t WHERE b = 1 UNION ALL SELECT a FROM u UNION ALL SELECT a FROM t",
    "in_subquery": "SELECT a FROM t WHERE a IN (SELECT a FROM u WHERE b > 1)",
    "window": "SELECT SUM(a) OVER (PARTITION BY b ORDER BY a) FROM t",
}


@pytest.mark.parametrize("name", REFUSED)
def test_the_language_refuses_with_a_reason(name: str) -> None:
    import sqlglot
    from ella_explore import subset
    from ella_explore.errors import Refused

    tree = sqlglot.parse_one(REFUSED[name], dialect="sqlite")
    with pytest.raises(Refused) as e:
        subset.require_subset(tree)
    assert e.value.code == "outside_subset"
    assert "not accepted" in e.value.message


@pytest.mark.parametrize("name", ACCEPTED)
def test_the_language_accepts(name: str) -> None:
    import sqlglot
    from ella_explore import subset

    subset.require_subset(sqlglot.parse_one(ACCEPTED[name], dialect="sqlite"))


def test_order_term_resolution() -> None:
    import sqlglot
    from ella_explore.sqlrules import orders_rows

    def orders(sql: str) -> bool:
        return orders_rows(sqlglot.parse_one(sql, dialect="sqlite"))

    assert not orders("SELECT n, 'x' AS k FROM t ORDER BY 2")
    assert not orders("SELECT n, 'x' AS k FROM t ORDER BY k")
    assert not orders("SELECT n, (SELECT 1) AS k FROM t ORDER BY k DESC")
    assert not orders("SELECT n, 1 + 1 AS k FROM t ORDER BY k, 2")
    assert not orders("SELECT n FROM t ORDER BY 5")  # past the list
    assert not orders("SELECT *, 'x' FROM t ORDER BY 3")  # positions hidden by the star
    assert orders("SELECT n, COUNT(*) AS c FROM t GROUP BY n ORDER BY c")
    assert orders("SELECT n, COUNT(*) AS c FROM t GROUP BY n ORDER BY 2")
    assert orders("SELECT n AS m FROM t ORDER BY m")
    assert orders("SELECT n, 'x' AS k FROM t ORDER BY k, n")
    # An ordinal into a star cannot be resolved, and over a derived table it can point at a
    # constant, so it does not count as ordering (the rows are shuffled instead).
    assert not orders("SELECT * FROM t ORDER BY 2")
    assert not orders("SELECT n FROM t ORDER BY n - n")
    assert not orders("SELECT n FROM t ORDER BY n COLLATE NOCASE * 0")
    assert orders("SELECT n FROM t ORDER BY n COLLATE NOCASE")
    assert orders("SELECT n FROM t ORDER BY (likely(n))")


def test_a_windowed_row_level_result_is_counted_over_its_category_columns(small: Env) -> None:
    """Found by the long differential run. The window counted occupation partitions, which are
    large, while the pair (tier, occupation) of one row can describe one or two records."""
    c = Cols.of(small)
    sql = (
        f"SELECT COUNT(*) OVER (PARTITION BY t1.{c.O}) AS c0, t1.{c.G} AS c1, t1.{c.O} AS c2 "
        f"FROM {c.T} t1"
    )
    status, _code, model = run(small, sql)
    assert status == "ok" and "W1" not in model
