"""The structural invariant, tested without trusting the walkers.

Each walker could one day forget a node kind or a position. These tests make them forget on
purpose and check that the statement is refused anyway, and that node types nobody listed are
refused before any walker sees them.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import sqlglot
from ella_explore import sources, sqlrules
from ella_explore.errors import Refused
from ella_explore.lab import Cols, fork
from ella_explore.testing import Env, make_env, make_toolbox

from .test_structural_findings import run


def test_the_node_allow_list_refuses_what_it_does_not_know() -> None:
    cases = {
        "lateral": ("postgres", "SELECT * FROM t, LATERAL (SELECT 1) AS l"),
        "unnest": ("postgres", "SELECT * FROM UNNEST(ARRAY[1, 2]) AS u"),
        "table_function": ("sqlite", "SELECT * FROM json_each('[1]')"),
        "generate_series": ("sqlite", "SELECT * FROM generate_series(1, 5)"),
        "pivot": ("snowflake", "SELECT * FROM t PIVOT (SUM(a) FOR b IN ('x'))"),
        "array_index": ("postgres", "SELECT a[1] FROM t"),
        "table_sample": ("postgres", "SELECT * FROM t TABLESAMPLE SYSTEM (10)"),
    }
    for name, (dialect, sql) in cases.items():
        tree = sqlglot.parse_one(sql, dialect=dialect)
        assert sqlrules.unsupported_nodes(tree), name
        with pytest.raises(Refused) as e:
            sqlrules.require_supported(tree)
        assert e.value.code == "unsupported_node"


def test_the_node_allow_list_accepts_ordinary_statements() -> None:
    for sql in (
        "SELECT a, COUNT(*) FROM t WHERE b IN (SELECT b FROM u) GROUP BY a HAVING COUNT(*) > 1",
        "WITH d AS (SELECT a FROM t) SELECT a FROM d UNION ALL SELECT a FROM d ORDER BY 1 LIMIT 3",
        "SELECT CASE WHEN a = 1 THEN 'x' ELSE 'y' END, SUM(b) OVER (PARTITION BY a) FROM t",
        "SELECT x.a FROM t x LEFT JOIN u y ON x.a = y.a AND y.b BETWEEN 1 AND 2",
    ):
        assert sqlrules.unsupported_nodes(sqlglot.parse_one(sql, dialect="sqlite")) == [], sql


def test_a_node_that_a_walk_missed_is_named() -> None:
    tree = sqlglot.parse_one(
        "WITH d AS (SELECT a FROM t) SELECT a FROM d UNION ALL SELECT a FROM (SELECT a FROM t)",
        dialect="sqlite",
    )
    every = {id(n) for n in tree.walk()}
    assert sqlrules.unvisited_nodes(tree, every) == []
    assert set(sqlrules.unvisited_nodes(tree, set())) == {
        "Union",
        "Select",
        "CTE",
        "Table",
        "Subquery",
    }
    ctes = {id(n) for n in tree.walk() if not isinstance(n, sqlrules.exp.CTE)}
    assert sqlrules.unvisited_nodes(tree, ctes) == ["CTE"]
    with pytest.raises(Refused) as e:
        sqlrules.require_visited(tree, ctes)
    assert e.value.code == "unvisited_node"


def test_a_table_read_through_in_is_refused_even_outside_the_users_objects(
    tmp_path: Path, world: Any
) -> None:
    """`x IN tablename` reads a one-column table that no FROM names. Before the fix no walker saw
    it, so a table outside the user's objects answered membership questions."""
    env = make_env(
        tmp_path,
        world,
        mutate=lambda t: t.__setitem__("onecol", [{"v": "R1"}, {"v": "W2"}]),
    )
    c = Cols.of(env)
    everything = frozenset(f"wh.{o.name}" for o in env.source.objects()) - {"wh.onecol"}
    tb = make_toolbox(fork(env), ent=env.entitlements(objects=everything))
    out = tb.call(
        "run_query", {"source": "wh", "statement": f"SELECT {c.G} FROM {c.T} WHERE {c.G} IN onecol"}
    )
    assert out.status == "refused" and out.code == "unsupported_node", out.payload


# ---- make a walker forget, and see that the statement is still refused ------------------------
ATTACK = "WITH d AS (SELECT {O} AS v FROM {T}) SELECT {G} FROM {T} UNION ALL SELECT v FROM d"


def _attack(env: Env) -> tuple[str, str]:
    c = Cols.of(env)
    sql = ATTACK.format(T=c.T, G=c.G, O=c.O)
    status, code, _m, _r = run(env, sql)
    return status, code


def test_if_the_lineage_walk_forgets_a_set_operation_with_the_statement_is_refused(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The set-operation WITH as the code was before the fix: not bound, not walked."""

    def forgetful(self: Any, node: Any, ctes: Any, outer: Any) -> Any:
        self._mark(node)
        left = self.outputs(node.this, ctes, outer)
        self.outputs(node.expression, ctes, outer)
        return left

    monkeypatch.setattr(sources._Lineage, "_set_operation", forgetful)
    assert _attack(env) == ("refused", "unvisited_node")


def test_if_the_instrument_forgets_a_with_the_statement_is_refused(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sources._Instrument, "_bind", lambda self, node, ctew: dict(ctew))
    assert _attack(env) == ("refused", "unvisited_node")


def test_if_the_tree_splitter_loses_a_position_the_statement_is_refused(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A subquery in OFFSET on a set operation, with the splitter that hides its children."""
    c = Cols.of(env)
    sql = f"SELECT {c.A} FROM {c.T} UNION ALL SELECT {c.A} FROM {c.T} LIMIT 5 OFFSET (SELECT 1)"
    real = sqlrules._split

    def blind(select: Any) -> Any:
        nodes, kids = real(select)
        return nodes, [k for k in kids if not isinstance(k.parent, sqlrules.exp.Subquery)]

    monkeypatch.setattr(sqlrules, "_split", blind)
    status, code, _m, _r = run(env, sql)
    assert (status, code) == ("refused", "unvisited_node")


def test_the_invariant_is_checked_on_replay_too(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    c = Cols.of(env)
    sql = f"WITH d AS (SELECT {c.G} AS v FROM {c.T}) SELECT v FROM d"
    scope = sources.Scope(frozenset(env.source._tables))
    monkeypatch.setattr(sources._Lineage, "_bind", lambda self, node, ctes, outer: dict(ctes))
    with pytest.raises(Refused) as e:
        env.source.prepare(sql, scope, limit=100, resolve=lambda _t: None, replay=True)
    assert e.value.code == "unvisited_node"
