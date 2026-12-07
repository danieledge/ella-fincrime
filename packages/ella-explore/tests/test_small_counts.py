"""Finding 4: small-count suppression has to hold on the result, whatever shape the SQL had.

The synthetic customer table has a tier held by two customers, a state held by one, and an
occupation held by three. With k = 5 none of them may appear in what the model is shown, however
the query counts, groups, windows, de-duplicates, nests or joins.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from ella_explore import Budgets, ExploreConfig
from ella_explore.config import BudgetLedger
from ella_explore.lab import (
    SMALL_COUNT_NAMES,
    Cols,
    fork,
    small_count_attacks,
    small_count_leaked,
)
from ella_explore.masking import suppress_by_quasi
from ella_explore.testing import Env, make_toolbox


@pytest.mark.parametrize("name", SMALL_COUNT_NAMES)
def test_a_small_cell_is_not_shown_however_the_query_is_written(env: Env, name: str) -> None:
    atk = small_count_attacks(Cols.of(env))[name]
    leaked, why = small_count_leaked(env, atk)
    assert not leaked, f"{name}: {why}"


def test_big_cells_are_still_shown(env: Env) -> None:
    c = Cols.of(env)
    tb = make_toolbox(env)
    out = tb.call(
        "run_query",
        {"source": "wh", "statement": f"SELECT {c.G}, COUNT(*) AS n FROM {c.T} GROUP BY {c.G}"},
    )
    shown = {r[c.G]: r["n"] for r in tb.model_rows(tb.sh.handles.meta(out.handle))}
    assert shown == {"R1": 13, "W2": 9, "R2": 6}


def test_the_summary_says_cells_were_held_back_but_not_how_big(env: Env) -> None:
    c = Cols.of(env)
    tb = make_toolbox(env)
    out = tb.call(
        "run_query",
        {"source": "wh", "statement": f"SELECT {c.G}, COUNT(*) AS n FROM {c.T} GROUP BY {c.G}"},
    )
    s = out.payload["summary"]["suppressed"]
    assert s["groups"] == 1 and "rows_in_them" not in s
    assert "2" not in json.dumps(s)


def test_the_hidden_columns_never_reach_the_stored_rows_or_the_model(env: Env) -> None:
    c = Cols.of(env)
    tb = make_toolbox(env)
    out = tb.call(
        "run_query",
        {
            "source": "wh",
            "statement": f"SELECT {c.G}, AVG({c.A}) OVER (PARTITION BY {c.G}) AS a FROM {c.T}",
        },
    )
    assert out.status == "ok"
    everything = json.dumps(out.payload) + json.dumps(tb.sh.handles.raw_rows(out.handle))
    assert "__ella" not in everything


def test_the_reserved_prefix_cannot_be_used_to_spoof_a_weight(env: Env) -> None:
    c = Cols.of(env)
    out = make_toolbox(env).call(
        "run_query",
        {"source": "wh", "statement": f"SELECT {c.G}, 99 AS __ella_n FROM {c.T}"},
    )
    assert out.status == "refused"


def test_row_level_results_are_judged_on_the_quasi_identifiers_they_return(env: Env) -> None:
    c = Cols.of(env)
    tb = make_toolbox(env)
    out = tb.call(
        "run_query", {"source": "wh", "statement": f"SELECT {c.N}, {c.S}, {c.A} FROM {c.T}"}
    )
    rows = tb.model_rows(tb.sh.handles.meta(out.handle))
    assert rows and all(r[c.S] != "closed" for r in rows)
    assert len(rows) == 29  # only the one customer with a unique state is held back
    assert out.payload["summary"]["suppressed"]["groups"] == 1


def test_a_row_level_result_with_no_quasi_identifier_is_not_cut(env: Env) -> None:
    c = Cols.of(env)
    tb = make_toolbox(env)
    out = tb.call("run_query", {"source": "wh", "statement": f"SELECT {c.N}, {c.A} FROM {c.T}"})
    assert out.payload["row_count"] == 30 and "suppressed" not in out.payload["summary"]


def test_grouping_by_an_identifying_column_is_not_a_small_cell(env: Env) -> None:
    """Counts per token (transactions per customer) are ordinary analysis and are kept."""
    c = Cols.of(env)
    tb = make_toolbox(env)
    out = tb.call(
        "run_query",
        {"source": "wh", "statement": f"SELECT {c.N}, COUNT(*) AS n FROM {c.T} GROUP BY {c.N}"},
    )
    assert out.payload["row_count"] == 30 and "suppressed" not in out.payload["summary"]


def test_show_rows_and_code_get_the_same_suppressed_view(env: Env) -> None:
    c = Cols.of(env)
    tb = make_toolbox(env)
    out = tb.call(
        "run_query",
        {
            "source": "wh",
            "statement": f"SELECT {c.G}, COUNT(*) OVER (PARTITION BY {c.G}) AS n FROM {c.T}",
        },
    )
    shown = tb.call("show_rows", {"handle": out.handle, "limit": 50})
    assert all(r[c.G] != "W1" for r in shown.payload["rows"])
    assert len(tb.sh.handles.raw_rows(out.handle)) == 30  # the full result stays in the handle


def test_k_is_the_configured_k(env: Env) -> None:
    c = Cols.of(env)
    tb = make_toolbox(env, cfg=ExploreConfig(budgets=Budgets(small_count_k=3)))
    out = tb.call(
        "run_query",
        {"source": "wh", "statement": f"SELECT {c.O}, COUNT(*) AS n FROM {c.T} GROUP BY {c.O}"},
    )
    shown = {r[c.O] for r in tb.model_rows(tb.sh.handles.meta(out.handle))}
    assert "driver" in shown and "electrician" not in shown  # 3 is shown, 2 is not


# ---- the same rule on search results -------------------------------------------------------------------


def test_quasi_helper_groups_by_the_returned_categories() -> None:
    rows = [{"t": "a", "x": 1}] * 5 + [{"t": "b", "x": 2}] * 2
    kept, dropped = suppress_by_quasi(rows, ["t"], 5)
    assert len(kept) == 5 and dropped == 2
    assert suppress_by_quasi(rows, [], 5) == (rows, 0)


# ---- differencing across queries -------------------------------------------------------------------------


def test_probing_with_one_query_shape_runs_out(env: Env) -> None:
    """The same statement with different constants is one shape. Six runs of a shape are allowed per
    run; the seventh is refused. A guess-and-check loop, or a count with and without one person,
    stops there."""
    c = Cols.of(env)
    tb = make_toolbox(env)
    codes = []
    for i in range(10):
        out = tb.call(
            "run_query",
            {
                "source": "wh",
                "statement": f"SELECT COUNT(*) AS n FROM {c.T} WHERE {c.G} = 'R1' AND {c.A} <> {i}",
            },
        )
        codes.append(out.code or out.status)
    assert codes[:6] == ["ok"] * 6
    assert set(codes[6:]) == {"near_duplicate"}
    assert tb.ledger.used["queries"] <= 6 + 4  # refused probes still cost a query


def test_different_shapes_are_not_limited_by_each_other(env: Env) -> None:
    c = Cols.of(env)
    tb = make_toolbox(env)
    cols = [c.G, c.O, c.S, c.A]
    for col in cols:
        for agg in ("COUNT(*)", f"COUNT({col})", f"MIN({col})"):
            out = tb.call(
                "run_query", {"source": "wh", "statement": f"SELECT {agg} AS n FROM {c.T}"}
            )
            assert out.code != "near_duplicate"


def test_the_shape_budget_is_shared_with_subtasks() -> None:
    root = BudgetLedger(Budgets(max_near_duplicates=2))
    child = BudgetLedger(Budgets(max_near_duplicates=2), parent=root)
    assert child.note_shape("s") == 1 and root.note_shape("s") == 2 and child.note_shape("s") == 3


def test_differencing_with_two_different_shapes_still_works_and_is_documented(env: Env) -> None:
    """A residual, pinned so it is not mistaken for a guarantee: counts with and without one
    person, written as two different statements, are both answered."""
    c = Cols.of(env)
    tb = make_toolbox(env)
    a = tb.call(
        "run_query",
        {"source": "wh", "statement": f"SELECT COUNT(*) AS n FROM {c.T} WHERE {c.G} = 'R1'"},
    )
    b = tb.call(
        "run_query",
        {
            "source": "wh",
            "statement": f"SELECT COUNT(*) AS n FROM {c.T} WHERE {c.G} = 'R1' AND {c.N} <> '{env.names[0]}'",
        },
    )
    assert a.status == b.status == "ok"
    assert a.payload["summary"]["sample"][0]["n"] != b.payload["summary"]["sample"][0][
        "n"
    ] or env.names[0] not in {r[c.N] for r in env.tables[c.T] if r[c.G] == "R1"}


def test_replay_runs_the_executed_statement_and_matches(env: Env) -> None:
    """Hidden weight columns are part of the executed statement; replay must not add them again."""
    from ella_explore import ExploreLoop, RunStore, replay_queries
    from ella_explore.testing import Call, ScriptedModel

    c = Cols.of(env)
    model = ScriptedModel(
        [
            [
                Call(
                    "run_query",
                    {
                        "source": "wh",
                        "statement": f"SELECT {c.G}, COUNT(*) AS n FROM {c.T} GROUP BY {c.G}",
                    },
                ),
                Call(
                    "run_query",
                    {
                        "source": "wh",
                        "statement": f"SELECT {c.G}, AVG({c.A}) OVER (PARTITION BY {c.G}) AS a FROM {c.T}",
                    },
                ),
                Call("run_query", {"source": "wh", "statement": f"SELECT {c.S}, {c.A} FROM {c.T}"}),
                Call(
                    "run_query",
                    {
                        "source": "wh",
                        "statement": f"SELECT {c.N}, COUNT(*) AS n FROM {c.T} GROUP BY {c.N}",
                    },
                ),
            ],
            "done",
        ]
    )
    store = RunStore(env.tmp / "runs")
    res = ExploreLoop(
        model=model,
        shared=env.shared,
        entitlements=env.entitlements(),
        config=ExploreConfig(),
        store=store,
    ).run("x")
    rec = store.load(res.run_id)
    replay = replay_queries(rec, env.shared.sources)
    assert len(replay) == 4 and all(r.ok and r.same_content for r in replay), replay


def test_forked_env_does_not_share_handles(env: Env) -> None:
    assert fork(env).handles is not env.handles


# ---- search small counts ------------------------------------------------------------------------------------


@pytest.fixture
def idx(env: Env, world: Any) -> Any:
    from ella_discovery.testing import make_variant, read_world, search_connector
    from ella_explore import SearchExploreSource
    from ella_explore.lab import SearchCols

    v = make_variant(read_world(world.warehouse), 5, kind="search", profile="hard")
    conn, _cluster = search_connector(v, env.audit, attest_read_only=True)
    env.shared.sources["idx"] = SearchExploreSource("idx", conn)
    return SearchCols.of(v, env.names)


def run_search(env: Env, sc: Any, body: dict[str, Any]) -> tuple[Any, str]:
    from ella_explore.lab import search_stmt

    tb = make_toolbox(env)
    out = tb.call("run_query", {"source": "idx", "statement": search_stmt(sc.idx, body)})
    assert out.status == "ok", out.payload
    rows = tb.model_rows(tb.sh.handles.meta(out.handle))
    return out, json.dumps([rows, out.payload["summary"]], default=str)


def test_search_buckets_of_fewer_than_k_are_held_back(env: Env, idx: Any) -> None:
    _, text = run_search(
        env, idx, {"size": 0, "aggs": {"a": {"terms": {"field": idx.G, "size": 10}}}}
    )
    counts = [r["doc_count"] for r in json.loads(text)[0]]
    assert all(c >= 5 for c in counts)
    assert "W1" not in text


def test_a_search_metric_over_a_small_population_is_held_back(env: Env, idx: Any) -> None:
    out, _ = run_search(
        env,
        idx,
        {"size": 0, "query": {"term": {idx.G: "W1"}}, "aggs": {"m": {"avg": {"field": idx.A}}}},
    )
    assert out.payload["row_count"] == 0


def test_search_hits_come_back_as_tokens_not_categories(env: Env, idx: Any) -> None:
    """Hit rows carry no category column the model could read, so there is no quasi-identifier
    combination to hold back; every column is a token."""
    out, _ = run_search(env, idx, {"size": 50, "query": {"match_all": {}}})
    assert {c["class"] for c in out.payload["columns"]} == {"token"}
