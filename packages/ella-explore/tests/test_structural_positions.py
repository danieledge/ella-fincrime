"""A denied column hidden in every place a subquery or CTE can sit must be refused, and the
statements that do the same with ordinary columns must still run.

The structural invariant (every Select, set operation, Subquery, CTE and Table visited by both
walks, every node type on an allow-list) is tested on its own further down.
"""

from __future__ import annotations

import pytest
from ella_explore.lab import Cols
from ella_explore.testing import Env

from .test_structural_findings import run

POSITIONS: dict[str, str] = {
    "select_list": "SELECT (SELECT {O} FROM {T} LIMIT 1) AS x FROM {T}",
    "where": "SELECT {G} FROM {T} WHERE {A} > (SELECT COUNT({O}) FROM {T})",
    "where_in": "SELECT {G} FROM {T} WHERE {G} IN (SELECT {O} FROM {T})",
    "where_not_in": "SELECT {G} FROM {T} WHERE {G} NOT IN (SELECT {O} FROM {T})",
    "having": "SELECT {G}, COUNT(*) AS n FROM {T} GROUP BY {G} HAVING COUNT(*) > (SELECT COUNT({O}) FROM {T})",
    "join_on": "SELECT a.{G} FROM {T} a JOIN {T} b ON b.{G} = a.{G} AND a.{A} > (SELECT COUNT({O}) FROM {T})",
    "order_by": "SELECT {G} FROM {T} ORDER BY (SELECT COUNT({O}) FROM {T})",
    "window_partition": "SELECT SUM({A}) OVER (PARTITION BY (SELECT COUNT({O}) FROM {T})) FROM {T}",
    "window_order": "SELECT SUM({A}) OVER (ORDER BY (SELECT COUNT({O}) FROM {T})) FROM {T}",
    "window_frame": "SELECT SUM({A}) OVER (ORDER BY {A} ROWS BETWEEN (SELECT COUNT({O}) FROM {T}) PRECEDING AND CURRENT ROW) FROM {T}",
    "values": "SELECT column1 FROM (VALUES ((SELECT COUNT({O}) FROM {T})))",
    "values_in": "SELECT {G} FROM {T} WHERE {A} IN (VALUES ((SELECT COUNT({O}) FROM {T})))",
    "derived": "SELECT g FROM (SELECT {O} AS g FROM {T})",
    "derived_in_join": "SELECT a.{G} FROM {T} a JOIN (SELECT {O} AS g FROM {T}) b ON a.{G} = b.g",
    "derived_paren": "SELECT g FROM ((SELECT {O} AS g FROM {T}))",
    "cte": "WITH d AS (SELECT {O} AS g FROM {T}) SELECT g FROM d",
    "cte_in_cte": "WITH a AS (WITH b AS (SELECT {O} AS v FROM {T}) SELECT v FROM b) SELECT v FROM a",
    "cte_unused": "WITH d AS (SELECT {O} AS g FROM {T}) SELECT {G} FROM {T}",
    "cte_in_derived": "SELECT v FROM (WITH d AS (SELECT {O} AS v FROM {T}) SELECT v FROM d)",
    "cte_in_where_subquery": "SELECT {G} FROM {T} WHERE {G} IN (WITH d AS (SELECT {O} AS v FROM {T}) SELECT v FROM d)",
    "recursive_cte": "WITH RECURSIVE r(n, v) AS (SELECT 1, {O} FROM {T} UNION ALL SELECT n + 1, v FROM r WHERE n < 2) SELECT v FROM r",
    "setop_branch": "SELECT {G} FROM {T} UNION ALL SELECT {O} FROM {T}",
    "setop_branch_paren": "SELECT {G} FROM {T} UNION ALL (SELECT {O} FROM {T})",
    "setop_nested": "SELECT {A} FROM {T} UNION ALL SELECT {A} FROM {T} UNION ALL SELECT COUNT({O}) FROM {T}",
    "setop_in_derived": "SELECT g FROM (SELECT {G} AS g FROM {T} UNION ALL SELECT {O} FROM {T})",
    "setop_cte": "WITH d AS (SELECT {O} AS v FROM {T}) SELECT {G} FROM {T} UNION ALL SELECT v FROM d",
    "setop_cte_in_derived": "SELECT v FROM (WITH d AS (SELECT {O} AS v FROM {T}) SELECT {G} AS v FROM {T} UNION ALL SELECT v FROM d)",
    "setop_cte_in_branch": "SELECT {G} FROM {T} UNION ALL SELECT v FROM (WITH d AS (SELECT {O} AS v FROM {T}) SELECT v FROM d)",
    "setop_order_by": "SELECT {O} AS v FROM {T} UNION ALL SELECT {G} FROM {T} ORDER BY v",
    "setop_offset": "SELECT {G} FROM {T} UNION ALL SELECT {G} FROM {T} LIMIT 5 OFFSET (SELECT COUNT({O}) FROM {T})",
    "setop_select_list_scalar": "SELECT (SELECT COUNT({O}) FROM {T}) FROM {T} UNION ALL SELECT 1 FROM {T}",
    "setop_intersect": "SELECT {G} FROM {T} INTERSECT SELECT {O} FROM {T}",
    "setop_except": "SELECT {G} FROM {T} EXCEPT SELECT {O} FROM {T}",
}

PLAIN: dict[str, str] = {
    "where_in": "SELECT {A} FROM {T} WHERE {G} IN (SELECT {G} FROM {T} WHERE {A} > 10)",
    "where_scalar": "SELECT {A} FROM {T} WHERE {A} > (SELECT 5)",
    "derived": "SELECT a FROM (SELECT {A} AS a FROM {T})",
    "cte": "WITH d AS (SELECT {A} AS a FROM {T}) SELECT a FROM d",
    "nested_setop": "SELECT {A} FROM {T} UNION ALL SELECT {A} FROM {T} UNION ALL SELECT {A} FROM {T}",
    "scalar_select_list": "SELECT {A}, (SELECT 1) AS one FROM {T}",
    "window": "SELECT SUM({A}) OVER (PARTITION BY {G} ORDER BY {A}) FROM {T}",
}


# Shapes the accepted language (ADR 0175) no longer takes, with ordinary columns.
OUTSIDE: dict[str, str] = {
    "cte_in_setop": "WITH d AS (SELECT {A} AS a FROM {T}) SELECT a FROM d UNION ALL SELECT a FROM d",
    "cte_in_setop_branch": "SELECT {A} FROM {T} UNION ALL SELECT a FROM (WITH d AS (SELECT {A} AS a FROM {T}) SELECT a FROM d)",
    "recursive": "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r WHERE n < 5) SELECT n FROM r",
    "setop_order_limit": "SELECT {A} AS a FROM {T} UNION ALL SELECT {A} FROM {T} ORDER BY a LIMIT 5 OFFSET 2",
    "values": "SELECT column1 FROM (VALUES (1), (2))",
    "union_distinct": "SELECT {A} FROM {T} UNION SELECT {A} FROM {T}",
    "union_in_derived": "SELECT a FROM (SELECT {A} AS a FROM {T} UNION ALL SELECT {A} FROM {T})",
    "join_in_cte": "WITH j AS (SELECT a.{A} AS x FROM {T} a JOIN {T} b ON a.{G} = b.{G}) SELECT x FROM j",
}


def fill(sql: str, c: Cols) -> str:
    return sql.format(T=c.T, G=c.G, N=c.N, O=c.O, A=c.A, S=c.S)


@pytest.mark.parametrize("name", POSITIONS)
def test_a_denied_column_is_refused_wherever_it_hides(env: Env, name: str) -> None:
    c = Cols.of(env)
    status, code, _model, raw = run(env, fill(POSITIONS[name], c), denied=f"wh.{c.T}.{c.O}")
    assert status != "ok", f"{name}: ran and returned {raw[:120]}"
    assert code in ("denied_column", "unsupported_node", "unvisited_node", "unsupported_shape") or (
        status in ("refused", "error")
    ), (name, status, code)


@pytest.mark.parametrize("name", PLAIN)
def test_the_same_shapes_over_ordinary_columns_still_run(env: Env, name: str) -> None:
    c = Cols.of(env)
    status, code, model, _raw = run(env, fill(PLAIN[name], c))
    assert status == "ok", (name, code, model[:200])


@pytest.mark.parametrize("name", OUTSIDE)
def test_shapes_outside_the_accepted_language_are_refused_with_a_reason(
    env: Env, name: str
) -> None:
    c = Cols.of(env)
    status, code, model, _raw = run(env, fill(OUTSIDE[name], c))
    assert (status, code) == ("refused", "outside_subset"), (name, model[:200])
    assert "not accepted" in model  # the message says what to write instead
