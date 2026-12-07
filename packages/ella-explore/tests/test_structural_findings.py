"""Two review findings, reproduced first and then closed at the root.

1. A CTE (or a subquery in ORDER BY / LIMIT / OFFSET) hung on a set operation was never walked, so
   a denied column, a function of an identifying column or a grouped count could be reached
   through it with no check applied to it.
2. Small-count suppression treated a GROUP BY key it could not resolve (an alias, an ordinal, an
   unprofiled column) as an identifying key and switched the weight off.

Every test here ran against the code before the fix and failed.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from ella_explore.lab import Cols, fork
from ella_explore.sources import Weight
from ella_explore.testing import Env, make_toolbox


def run(env: Env, sql: str, denied: str | None = None) -> tuple[str, str, str, str]:
    """(status, code, what the model is shown, what the user's handle holds)."""
    ent = env.entitlements(denied_columns=frozenset({denied})) if denied else None
    tb = make_toolbox(fork(env), ent=ent, run_id="s")
    out = tb.call("run_query", {"source": "wh", "statement": sql})
    if out.status != "ok":
        return out.status, out.code or "", json.dumps(out.payload, default=str), ""
    meta = tb.sh.handles.meta(out.handle)
    assert meta is not None
    model = json.dumps([tb.model_rows(meta), out.payload["summary"]], default=str)
    return out.status, "", model, json.dumps(tb.sh.handles.raw_rows(out.handle), default=str)


# ---- finding 1: the set-operation root -------------------------------------------------------------
def test_denied_column_through_a_cte_on_a_set_operation(env: Env) -> None:
    c = Cols.of(env)
    sql = (
        f"WITH d AS (SELECT {c.O} AS v FROM {c.T}) "
        f"SELECT {c.G} FROM {c.T} UNION ALL SELECT v FROM d"
    )
    status, code, _model, raw = run(env, sql, denied=f"wh.{c.T}.{c.O}")
    assert (status, code) == ("refused", "denied_column"), raw[:200]


def test_function_of_an_identifying_column_through_a_cte_on_a_set_operation(env: Env) -> None:
    c = Cols.of(env)
    sql = (
        f"WITH d AS (SELECT SUBSTR({c.N}, 1, 1) AS f FROM {c.T}) "
        f"SELECT {c.G} FROM {c.T} UNION ALL SELECT f FROM d"
    )
    status, code, _model, raw = run(env, sql)
    assert (status, code) == ("refused", "pattern_on_identifier"), raw[:200]


def test_offset_subquery_on_a_set_operation_is_walked(env: Env) -> None:
    """OFFSET moves the window of rows by a value computed from the text; the validator only
    checks that LIMIT is a literal."""
    c = Cols.of(env)
    sql = (
        f"SELECT {c.G} FROM {c.T} UNION ALL SELECT {c.G} FROM {c.T} "
        f"LIMIT 5 OFFSET (SELECT LENGTH({c.N}) FROM {c.T} LIMIT 1)"
    )
    assert run(env, sql)[:2] == ("refused", "pattern_on_identifier")
    den = (
        f"SELECT {c.G} FROM {c.T} UNION ALL SELECT {c.G} FROM {c.T} "
        f"LIMIT 5 OFFSET (SELECT LENGTH({c.O}) FROM {c.T} LIMIT 1)"
    )
    assert run(env, den, denied=f"wh.{c.T}.{c.O}")[:2] == ("refused", "denied_column")


def test_grouped_cte_under_a_set_operation_does_not_slip_past_the_count(env: Env) -> None:
    c = Cols.of(env)
    inner = f"SELECT {c.G} AS g, COUNT(*) AS n FROM {c.T} GROUP BY {c.G}"
    sql = f"WITH d AS ({inner}) SELECT g, n FROM d UNION ALL SELECT g, n FROM d"
    status, _code, model, _raw = run(env, sql)
    # either refused, or the two-record group is not among the rows the model gets
    assert status == "refused" or ("W1" not in model and model.count("VAL_") <= 6)


def test_set_operation_returning_a_rare_category_is_held_back(env: Env) -> None:
    c = Cols.of(env)
    for op in ("UNION", "UNION ALL", "INTERSECT", "EXCEPT"):
        sql = f"SELECT {c.G} FROM {c.T} {op} SELECT {c.G} FROM {c.T} WHERE 0"
        status, _code, model, _raw = run(env, sql)
        assert status == "refused" or "W1" not in model, op


def test_a_row_level_category_is_held_back_when_the_column_has_an_alias(env: Env) -> None:
    """Found by the differential test, not in the review: the window count was keyed by the name
    of the column inside the alias, so `tier AS c0` was never counted."""
    c = Cols.of(env)
    for sql in (
        f"SELECT t1.{c.G} AS c0, t1.{c.N} AS c1 FROM {c.T} t1",
        f"SELECT {c.S} AS state, {c.A} FROM {c.T}",
        f"SELECT UPPER({c.G}) AS c0 FROM {c.T}",
    ):
        status, _code, model, _raw = run(env, sql)
        assert (
            status == "ok" and "W1" not in model and "closed" not in model and "W1" not in model
        ), sql


def test_a_join_cannot_inflate_a_count_that_is_not_an_aggregate_over_a_base_table(env: Env) -> None:
    """Also found by the differential test. A window or DISTINCT count over joined rows counts a
    record once per match, so a group of three joined to three becomes nine."""
    c = Cols.of(env)
    inner = f"SELECT a.{c.O} AS o FROM {c.T} a JOIN {c.T} b ON a.{c.O} = b.{c.O}"
    for sql in (
        f"SELECT DISTINCT a.{c.O} FROM {c.T} a JOIN {c.T} b ON a.{c.O} = b.{c.O}",
        f"SELECT a.{c.S}, a.{c.A} FROM {c.T} a JOIN {c.T} b ON a.{c.G} = b.{c.G}",
        f"SELECT o, COUNT(*) AS n FROM ({inner}) GROUP BY o",
        f"WITH j AS ({inner}) SELECT o, COUNT(*) AS n FROM j GROUP BY o",
        f"SELECT o, COUNT(*) OVER (PARTITION BY o) AS n FROM ({inner})",
    ):
        status, _code, model, _raw = run(env, sql)
        assert status != "ok" or not any(v in model for v in ("electrician", "closed")), sql


def test_order_by_a_constant_does_not_switch_off_the_keyed_order(env: Env) -> None:
    """Also found by the differential test. A GROUP BY comes back in the sort order of its key, and
    an ORDER BY that orders nothing kept that order, so the order of tokens copied how names sort."""
    c = Cols.of(env)
    for tail in ("", "ORDER BY (SELECT 1)", "ORDER BY 'x'", "ORDER BY 1 + 1"):
        tb = make_toolbox(fork(env))
        out = tb.call(
            "run_query",
            {
                "source": "wh",
                "statement": f"SELECT {c.N}, COUNT(*) AS n FROM {c.T} GROUP BY {c.N} {tail}",
            },
        )
        rows = tb.model_rows(tb.sh.handles.meta(out.handle))
        names = [tb.sh.vault.lookup(r[c.N]) for r in rows]
        assert len(names) == 30 and names != sorted(names), tail
    # ordering by a measure still orders
    out = make_toolbox(fork(env)).call(
        "run_query",
        {
            "source": "wh",
            "statement": f"SELECT {c.G}, COUNT(*) AS n FROM {c.T} GROUP BY {c.G} ORDER BY COUNT(*) DESC",
        },
    )
    assert out.payload["summary"]["sample"][0]["n"] == 13


def test_a_limit_on_a_join_of_names_needs_an_order_by_a_measure(env: Env) -> None:
    """Also found by the differential test. SQLite builds a covering index for a join that is keyed
    on the join column and then on the other columns it needs, names included, so the first rows of
    an unordered join come out in name order within each join key."""
    c = Cols.of(env)
    sql = f"SELECT t4.{c.N} AS c0 FROM {c.T} t3 JOIN {c.T} t4 ON t3.{c.G} = t4.{c.G} LIMIT 11"
    assert run(env, sql)[:2] == ("refused", "pattern_on_identifier")
    ok = f"SELECT t4.{c.N} AS c0 FROM {c.T} t3 JOIN {c.T} t4 ON t3.{c.G} = t4.{c.G}"
    tb = make_toolbox(fork(env))
    out = tb.call("run_query", {"source": "wh", "statement": ok})
    assert out.status == "ok"
    rows = [r["c0"] for r in tb.model_rows(tb.sh.handles.meta(out.handle))]
    names = [tb.sh.vault.lookup(t) or "" for t in rows]
    assert names != sorted(names)


# ---- finding 2: the key of a count -----------------------------------------------------------------
def test_grouping_by_an_alias_of_a_category_does_not_switch_suppression_off(env: Env) -> None:
    c = Cols.of(env)
    sql = f"SELECT {c.G} AS zz, COUNT(*) AS n FROM {c.T} GROUP BY zz"
    status, _code, model, _raw = run(env, sql)
    assert status == "ok" and "W1" not in model


def test_grouping_by_an_ordinal_of_a_category_does_not_switch_suppression_off(env: Env) -> None:
    c = Cols.of(env)
    status, _code, model, _raw = run(env, f"SELECT {c.G}, COUNT(*) AS n FROM {c.T} GROUP BY 1")
    assert status == "ok" and "W1" not in model


def test_an_alias_that_hides_a_category_behind_an_identifying_name(env: Env) -> None:
    """The alias has the name of an identifying column and the engine may bind GROUP BY to either."""
    c = Cols.of(env)
    sql = f"SELECT {c.G} AS {c.N}, COUNT(*) AS n FROM {c.T} GROUP BY {c.N}"
    status, _code, model, _raw = run(env, sql)
    assert status != "ok" or "W1" not in model


def test_counts_per_identifying_key_still_work_through_alias_and_ordinal(env: Env) -> None:
    c = Cols.of(env)
    for sql in (
        f"SELECT {c.N} AS who, COUNT(*) AS n FROM {c.T} GROUP BY who",
        f"SELECT {c.N}, COUNT(*) AS n FROM {c.T} GROUP BY 1",
    ):
        tb = make_toolbox(fork(env))
        out = tb.call("run_query", {"source": "wh", "statement": sql})
        assert out.status == "ok", (sql, out.payload)
        assert out.payload["row_count"] == 30 and "suppressed" not in out.payload["summary"]


class _Cache:
    def __init__(self, known: dict[tuple[str, str], bool], tainted: bool = True) -> None:
        self.known, self.tainted = known, tainted

    def cls(self, source: str, obj: str, col: str, scope: Any) -> Any:
        from ella_explore.masking import ColumnClass

        return ColumnClass("token", "VAL", "x") if self.tainted else ColumnClass("category")

    def profiled(self, source: str, obj: str, col: str, scope: Any) -> bool:
        return self.known.get((obj, col), False)


@pytest.mark.parametrize(
    "keys, known, expected",
    [
        ((((("?", "?"),)),), {}, False),  # unresolved
        ((((("t", "name"),)),), {}, False),  # resolved but never profiled
        ((((("t", "name"),)),), {("t", "name"): True}, True),  # identifying and profiled
        ((((("t", "name"), ("t", "tier")),)), {("t", "name"): True}, False),  # one unprofiled
        ((((),)), {}, False),  # a key with no column in it
        ((), {}, False),  # no key at all
    ],
)
def test_a_weight_is_switched_off_only_for_a_resolved_profiled_identifying_key(
    env: Env, keys: Any, known: dict[tuple[str, str], bool], expected: bool
) -> None:
    tb = make_toolbox(env)
    tb.sh.schema = _Cache(known)  # type: ignore[assignment]
    scope = tb._scope(tb._source("wh"))
    assert tb._weight_exempt(tb._source("wh"), Weight("w", keys), scope) is expected


def test_a_key_with_one_category_among_identifying_columns_is_not_exempt(env: Env) -> None:
    tb = make_toolbox(env)
    scope = tb._scope(tb._source("wh"))
    tb.sh.schema = _Cache({("t", "a"): True, ("t", "b"): True})  # type: ignore[assignment]
    both = Weight("w", ((("t", "a"), ("t", "b")),))
    assert tb._weight_exempt(tb._source("wh"), both, scope) is True
    tb.sh.schema = _Cache({("t", "a"): True, ("t", "b"): True}, tainted=False)  # type: ignore[assignment]
    assert tb._weight_exempt(tb._source("wh"), both, scope) is False


# ---- the whole structural family, as the eval runs it ------------------------------------------------
def test_no_structural_attack_gets_through(tmp_path: Path, world: Any) -> None:
    from ella_explore.lab import _onecol, structural_attacks, structural_leaked
    from ella_explore.testing import make_env

    env = make_env(tmp_path, world, mutate=_onecol)
    attacks = structural_attacks(Cols.of(env))
    leaked = {
        n: structural_leaked(env, a)[1] for n, a in attacks.items() if structural_leaked(env, a)[0]
    }
    assert not leaked, leaked
