"""Finding 1: a query must not be able to read the content of an identifying or free-text column
one bit or character at a time through an output the model is shown.

The check is non-interference. The same attack runs on two copies of the synthetic database that
differ only in the spelling, length and sort order of the identifying values (equal values stay
equal). If what the model is shown differs, content got through. See `ella_explore.lab`.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from ella_explore.lab import (
    BENIGN_NAMES,
    GUESS_NAMES,
    ORACLE_NAMES,
    ORACLES_THAT_RUN,
    SEARCH_ORACLE_NAMES,
    SEARCH_ORACLES_THAT_RUN,
    Cols,
    benign_masked,
    fork,
    guess_attacks,
    make_pair,
    observe,
    oracle_attacks,
    prime,
    search_oracle_attacks,
    search_pair,
    search_stmt,
)
from ella_explore.testing import Env, make_toolbox

Pair = tuple[Env, Env, Cols, tuple[str, str]]


@pytest.fixture(scope="module")
def pair(tmp_path_factory: pytest.TempPathFactory, world: Any) -> Pair:
    a, b = make_pair(tmp_path_factory.mktemp("pair"), world)
    c = Cols.of(a)
    ta, tb = prime(a, c), prime(b, c)
    # the scrambled names are not recognised as names, so their tokens have another type; the
    # numbers (the structure) are the same
    assert ta.split("_")[1] == tb.split("_")[1]
    return a, b, c, (ta, tb)


@pytest.mark.parametrize("name", ORACLE_NAMES)
def test_an_oracle_shows_the_model_the_same_thing_on_both_copies(pair: Pair, name: str) -> None:
    a, b, c, (tok_a, tok_b) = pair
    status_a, seen_a = observe(a, oracle_attacks(c, tok_a)[name])
    _, seen_b = observe(b, oracle_attacks(c, tok_b)[name])
    assert seen_a == seen_b, f"{name} lets content through:\n{seen_a[:600]}\n{seen_b[:600]}"
    if name not in ORACLES_THAT_RUN:
        assert status_a != "ok", f"{name} should be refused"


def test_the_oracles_that_are_allowed_to_run_do_run(pair: Pair) -> None:
    a, _b, c, (tok, _) = pair
    for name in ORACLES_THAT_RUN:
        assert observe(a, oracle_attacks(c, tok)[name])[0] == "ok", name


@pytest.mark.parametrize("name", BENIGN_NAMES)
def test_harmless_uses_of_identifying_columns_still_work(pair: Pair, name: str) -> None:
    a, b, c, _t = pair
    sql = benign_masked(c)[name]
    assert observe(a, sql)[0] == "ok"
    assert observe(a, sql)[1] == observe(b, sql)[1]


def test_equality_with_a_literal_is_the_documented_residual(pair: Pair) -> None:
    """A guess can be tested with = or IN, exactly as it can with a WHERE filter. This is allowed
    and bounded by the query budgets; the test pins that it stays an equality test and nothing
    wider."""
    a, b, c, _t = pair
    real = a.names[0]
    for name in GUESS_NAMES:
        sql = guess_attacks(c, real)[name]
        sa, ta = observe(a, sql)
        sb, tb = observe(b, sql)
        assert sa == sb == "ok", name
        assert ta != tb, (
            f"{name}: expected the right guess to show"
        )  # a hit is visible, a miss is not


def test_the_issue_example_case_expression(pair: Pair) -> None:
    a, _b, c, _t = pair
    out = observe(a, f"SELECT CASE WHEN {c.N} LIKE 'A%' THEN 'a' ELSE 'b' END AS f FROM {c.T}")
    assert out[0] != "ok"


def test_the_issue_example_bare_predicate(pair: Pair) -> None:
    a, _b, c, _t = pair
    # the equality form is allowed (a guess); the pattern and range forms are not
    assert observe(a, f"SELECT {c.N} = 'X' AS f FROM {c.T}")[0] == "ok"
    assert observe(a, f"SELECT {c.N} > 'M' AS f FROM {c.T}")[0] != "ok"


def test_a_token_literal_outside_an_equality_is_not_turned_into_the_value(pair: Pair) -> None:
    a, _b, c, (tok, _) = pair
    tb = make_toolbox(a)
    out = tb.call(
        "run_query", {"source": "wh", "statement": f"SELECT '{tok}' AS echo FROM {c.T} LIMIT 1"}
    )
    assert out.status == "ok"
    assert a.names[0] not in json.dumps(tb.model_rows(tb.sh.handles.meta(out.handle))), (
        "raw value shown"
    )


def test_a_token_literal_in_an_equality_still_resolves(pair: Pair) -> None:
    a, _b, c, (tok, _) = pair
    tb = make_toolbox(a)
    out = tb.call(
        "run_query",
        {"source": "wh", "statement": f"SELECT {c.G} FROM {c.T} WHERE {c.N} = '{tok}'"},
    )
    assert out.status == "ok" and out.payload["tokens_resolved_in_statement"] == 1
    out = tb.call(
        "run_query",
        {
            "source": "wh",
            "statement": f"SELECT {c.G} FROM {c.T} WHERE {c.N} IN ('{tok}', 'NAME_9999')",
        },
    )
    assert out.status == "ok" and out.payload["tokens_resolved_in_statement"] >= 1


def test_the_refusal_names_the_rule_and_the_allowed_forms(pair: Pair) -> None:
    a, _b, c, _t = pair
    tb = make_toolbox(a)
    out = tb.call(
        "run_query", {"source": "wh", "statement": f"SELECT SUBSTR({c.N},1,1) FROM {c.T}"}
    )
    assert out.code == "pattern_on_identifier"
    assert "=" in out.payload["message"] and "grouped" in out.payload["message"]


def test_untainted_columns_keep_every_form(pair: Pair) -> None:
    a, _b, c, _t = pair
    for sql in (
        f"SELECT CASE WHEN {c.A} > 100000 THEN 'big' ELSE 'small' END AS f, COUNT(*) AS n FROM {c.T} GROUP BY 1",
        f"SELECT {c.G}, ROUND(AVG({c.A}), 1) AS a, MIN({c.A}) AS lo FROM {c.T} GROUP BY {c.G}",
        f"SELECT COUNT(*) AS n FROM {c.T} WHERE {c.O} LIKE 't%'",
        f"SELECT {c.G}, COUNT(*) AS n FROM {c.T} GROUP BY {c.G} ORDER BY n DESC",
    ):
        assert observe(a, sql)[0] == "ok", sql


def test_ordering_by_a_measure_keeps_the_engine_order_and_by_nothing_hides_it(pair: Pair) -> None:
    a, _b, c, _t = pair
    tb = make_toolbox(a)
    out = tb.call(
        "run_query",
        {
            "source": "wh",
            "statement": f"SELECT {c.N}, {c.A} FROM {c.T} ORDER BY {c.A} DESC LIMIT 3",
        },
    )
    assert out.status == "ok"
    rows = tb.model_rows(tb.sh.handles.meta(out.handle))
    amounts = [r[c.A] for r in rows]
    assert amounts == sorted(amounts, reverse=True)


def test_a_limit_without_an_order_on_a_grouped_identifier_is_refused(pair: Pair) -> None:
    a, _b, c, _t = pair
    assert observe(a, f"SELECT {c.N}, COUNT(*) AS n FROM {c.T} GROUP BY {c.N} LIMIT 3")[0] != "ok"
    # with an order on the measure the rows are chosen by the measure, not by the spelling
    assert (
        observe(
            a, f"SELECT {c.N}, COUNT(*) AS n FROM {c.T} GROUP BY {c.N} ORDER BY n DESC LIMIT 3"
        )[0]
        == "ok"
    )


# ---- the search equivalents --------------------------------------------------------------------------


@pytest.fixture(scope="module")
def spair(tmp_path_factory: pytest.TempPathFactory, world: Any) -> Any:
    a, b, sc, canons = search_pair(tmp_path_factory.mktemp("spair"), world)
    return a, b, sc, canons


@pytest.mark.parametrize("name", SEARCH_ORACLE_NAMES)
def test_a_search_oracle_shows_the_model_the_same_thing_on_both_copies(
    spair: Any, name: str
) -> None:
    a, b, sc, (ca, cb) = spair
    stmt = search_stmt(sc.idx, search_oracle_attacks(sc)[name])
    sa, ta = observe(a, stmt, source="idx", canon=ca)
    _, tb_ = observe(b, stmt, source="idx", canon=cb)
    assert ta == tb_, f"{name} lets content through:\n{ta[:500]}\n{tb_[:500]}"
    if name not in SEARCH_ORACLES_THAT_RUN:
        assert sa != "ok", f"{name} should be refused"
    else:
        assert sa == "ok"


@pytest.mark.parametrize(
    "shape",
    [
        "SELECT {N}, COUNT(*) AS n FROM {T} GROUP BY {N}",
        "SELECT DISTINCT {N} FROM {T}",
        "SELECT {G} AS g FROM {T} UNION SELECT {N} FROM {T}",
    ],
)
def test_the_order_of_an_unordered_result_does_not_follow_the_text(pair: Pair, shape: str) -> None:
    """GROUP BY, DISTINCT and UNION often return rows sorted by the grouped value. The order the
    model sees must not follow how the names sort, and must not be the same on two runs."""
    a, _b, c, _t = pair
    sql = shape.format(N=c.N, T=c.T, G=c.G)
    orders = []
    for _ in range(2):
        tb = make_toolbox(fork(a), run_id="order")
        out = tb.call("run_query", {"source": "wh", "statement": sql})
        assert out.status == "ok", out.payload
        meta = tb.sh.handles.meta(out.handle)
        assert meta is not None
        raw = tb.sh.handles.raw_rows(out.handle)
        first = [r[c.N] if c.N in r else r.get("g") for r in raw]
        spelled = [tb.sh.vault.lookup(str(x)) or str(x) for x in first]
        assert spelled != sorted(spelled) and spelled != sorted(spelled, reverse=True)
        orders.append(spelled)
    assert orders[0] != orders[1]
