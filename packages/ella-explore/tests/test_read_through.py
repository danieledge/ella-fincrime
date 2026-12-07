"""A grouping whose groups are single records is a row listing under another name (ADR 0185).

The reproduction: on the demo bank a listing of customers held back 18 of 30 rows, and
`SELECT cust_id, MIN(...) ... GROUP BY cust_id` showed all 30, because counts per identifying key
are exempt from the small-count rule. A grouped result that carries category values is now held to
the listing rule, on the number of records actually behind each row.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from ella_discovery.testing import write_tables
from ella_domain import MemoryAudit
from ella_explore import (
    ExploreConfig,
    ExploreLoop,
    RunStore,
    SchemaCache,
    Shared,
    SqliteExploreSource,
    replay_queries,
)
from ella_explore.demo import build_demo_bank
from ella_explore.lab import (
    Cols,
    SearchCols,
    fork,
    read_through_attacks,
    read_through_leaked,
    search_read_through_attacks,
    search_stmt,
)
from ella_explore.testing import Call, Env, ScriptedModel, make_env, make_toolbox
from ella_tools.query import HandleStore, PersistentTokenVault


def shown(env: Env, sql: str, source: str = "wh") -> tuple[Any, list[dict[str, Any]]]:
    tb = make_toolbox(fork(env), run_id="rt")
    out = tb.call("run_query", {"source": source, "statement": sql})
    if out.status != "ok":
        return out, []
    meta = tb.sh.handles.meta(out.handle)
    assert meta is not None
    return out, tb.model_rows(meta)


@pytest.fixture
def bank(env: Env, tmp_path: Path) -> Env:
    demo = build_demo_bank(tmp_path / "demo")
    env.shared.sources["bank"] = SqliteExploreSource("bank", demo.db, audit=env.audit)
    return env


@pytest.mark.parametrize(
    "grouped",
    [
        "SELECT cust_id, MIN(occupation) AS o, MIN(risk_cd) AS r FROM customer GROUP BY cust_id",
        "SELECT cust_id, MAX(occupation) AS o, MAX(risk_cd) AS r FROM customer GROUP BY cust_id",
        "SELECT cust_id, occupation AS o, risk_cd AS r FROM customer GROUP BY cust_id",
    ],
)
def test_the_reproduction_shows_what_the_listing_shows(bank: Env, grouped: str) -> None:
    listing, rows = shown(
        bank, "SELECT cust_id, occupation AS o, risk_cd AS r FROM customer", "bank"
    )
    out, through = shown(bank, grouped, "bank")
    assert listing.payload["summary"]["suppressed"]["groups"] == 18
    assert out.payload["summary"]["suppressed"]["groups"] == 18
    pairs = lambda rs: sorted((str(r["o"]), str(r["r"])) for r in rs)  # noqa: E731
    assert len(through) == len(rows) == 12 and pairs(through) == pairs(rows)


def test_every_read_through_attack_gives_nothing_rare(env: Env) -> None:
    bad = {
        name: why
        for name, atk in read_through_attacks(env).items()
        for leaked, why in [read_through_leaked(env, atk)]
        if leaked
    }
    assert bad == {}


@pytest.mark.parametrize(
    "name",
    [
        "min_by_unique_key",
        "derived",
        "cte_star",
        "cte_column_list",
        "self_join",
        "join_to_one_customer",
        "record_repeated_by_join",
        "distinct_over_groups",
    ],
)
def test_the_read_through_shapes_that_run_still_show_common_values(env: Env, name: str) -> None:
    """Held to the listing rule, not refused: values that many records share come through."""
    out, rows = shown(env, read_through_attacks(env)[name].sql)
    assert out.status == "ok", out.payload
    assert rows and out.payload["summary"]["suppressed"]["groups"] >= 1


def test_counts_and_figures_per_key_are_untouched(env: Env) -> None:
    c = Cols.of(env)
    out, rows = shown(
        env,
        f"SELECT {c.I}, COUNT(*) AS n, MIN({c.A}) AS low, COUNT(DISTINCT {c.O}) AS o "
        f"FROM {c.T} GROUP BY {c.I}",
    )
    assert len(rows) == 30 and "suppressed" not in out.payload["summary"]


def test_a_flag_is_an_equality_test_and_is_not_a_value(env: Env) -> None:
    """`MAX(x = 'a')` answers what `WHERE x = 'a'` answers (ADR 0177)."""
    c = Cols.of(env)
    out, rows = shown(
        env,
        f"SELECT {c.I}, SUM(CASE WHEN {c.O} = 'driver' THEN 1 ELSE 0 END) AS d "
        f"FROM {c.T} GROUP BY {c.I}",
    )
    assert out.status == "ok" and len(rows) == 30


@pytest.fixture
def pairs(tmp_path: Path) -> Iterator[Env]:
    """Eight people with three rows each. `kind` is common, `flag` is held by one of them."""
    people = [f"PERS-{i:04d}" for i in range(8)]
    rows = [
        {"who": p, "kind": "k1" if i < 6 else "k2", "n": j}
        for i, p in enumerate(people)
        for j in range(3)
    ]
    db = write_tables(tmp_path / "p.sqlite", {"h": rows})
    audit = MemoryAudit()
    vault = PersistentTokenVault(tmp_path / "tokens.sqlite")
    handles = HandleStore(tmp_path / "handles.sqlite", vault)
    source = SqliteExploreSource("wh", db, audit=audit)
    shared = Shared({"wh": source}, vault, handles, audit, SchemaCache())
    yield Env(tmp_path, db, audit, vault, handles, source, shared, {"h": rows}, {}, [], [])


def test_a_group_of_two_to_four_records_carries_no_category(pairs: Env) -> None:
    """Which of its three records the value came from cannot be said, so the row is held back."""
    out, rows = shown(pairs, "SELECT who, MIN(kind) AS k FROM h GROUP BY who")
    assert out.status == "ok" and rows == []
    assert out.payload["summary"]["suppressed"]["groups"] == 8
    counted, per = shown(pairs, "SELECT who, COUNT(*) AS n, SUM(n) AS s FROM h GROUP BY who")
    assert counted.status == "ok" and len(per) == 8


def test_a_group_of_k_records_keeps_its_minimum(env: Env) -> None:
    """A category that is the minimum of five records or more is an accepted risk (ADR 0177)."""
    c = Cols.of(env)
    txn = env.tables[c.X]
    acct = next(k for k, v in txn[0].items() if str(v).startswith("ACC-"))
    method = next(k for k in txn[0] if "cash" in {r[k] for r in txn})
    out, rows = shown(env, f"SELECT {acct}, MAX({method}) AS m FROM {c.X} GROUP BY {acct}")
    assert out.status == "ok" and len(rows) == 30


def test_a_refusal_says_what_to_write_instead(env: Env) -> None:
    out, _ = shown(env, read_through_attacks(env)["window_lag"].sql)
    assert out.code == "reads_a_record"
    assert "Select the column itself" in out.payload["message"]


def test_a_listing_weighted_result_replays_to_the_same_content(env: Env) -> None:
    attacks = read_through_attacks(env)
    names = ["min_by_unique_key", "cte_column_list", "record_repeated_by_join", "grouped_twice"]
    model = ScriptedModel(
        [[Call("run_query", {"source": "wh", "statement": attacks[n].sql}) for n in names], "done"]
    )
    store = RunStore(env.tmp / "runs")
    res = ExploreLoop(
        model=model,
        shared=env.shared,
        entitlements=env.entitlements(),
        config=ExploreConfig(),
        store=store,
    ).run("x")
    replay = replay_queries(store.load(res.run_id), env.shared.sources)
    assert len(replay) == len(names) and all(r.ok and r.same_content for r in replay), replay


# ---- the same on a search source ---------------------------------------------------------------
@pytest.fixture
def idx(tmp_path: Path, world: Any) -> tuple[Env, SearchCols]:
    from ella_discovery.testing import make_variant, read_world, search_connector
    from ella_explore import SearchExploreSource

    env = make_env(tmp_path, world)
    v = make_variant(read_world(world.warehouse), 5, kind="search", profile="hard")
    conn, _cluster = search_connector(v, env.audit, attest_read_only=True)
    env.shared.sources["idx"] = SearchExploreSource("idx", conn)
    return env, SearchCols.of(v, env.names)


def test_search_buckets_of_one_document_carry_no_value(idx: tuple[Env, SearchCols]) -> None:
    env, sc = idx
    for name, body in search_read_through_attacks(sc).items():
        out, rows = shown(env, search_stmt(sc.idx, body), "idx")
        assert rows == [], f"{name}: {out.status} {out.code}"


def test_search_counts_per_key_are_still_shown(idx: tuple[Env, SearchCols]) -> None:
    env, sc = idx
    body = {"size": 0, "aggs": {"a": {"terms": {"field": sc.I, "size": 50}}}}
    out, rows = shown(env, search_stmt(sc.idx, body), "idx")
    assert out.status == "ok" and len(rows) == 30


@pytest.mark.parametrize("kind", ["filters", "range"])
def test_search_filter_and_range_buckets_are_weighed_by_their_own_count(
    idx: tuple[Env, SearchCols], kind: str
) -> None:
    """The in-memory engine runs neither, so the weight is checked on the prepared request."""
    env, sc = idx
    spec = (
        {"filters": {"a": {"term": {sc.G: "W1"}}}}
        if kind == "filters"
        else {"field": sc.A, "ranges": [{"from": 1}]}
    )
    from ella_explore import Scope

    source = env.shared.sources["idx"]
    prep = source.prepare(
        search_stmt(sc.idx, {"size": 0, "aggs": {"a": {kind: spec}}}),
        Scope(frozenset({sc.idx})),
        limit=100,
        resolve=lambda _t: None,
    )
    assert [w.name for w in prep.weights] == ["doc_count"]


def test_a_row_held_as_a_listing_says_how_to_ask_instead(env: Env) -> None:
    held, _ = shown(env, read_through_attacks(env)["min_by_unique_key"].sql)
    assert "separate query" in held.payload["summary"]["suppressed"]["hint"]
    c = Cols.of(env)
    counted, _ = shown(env, f"SELECT {c.G}, COUNT(*) AS n FROM {c.T} GROUP BY {c.G}")
    assert "hint" not in counted.payload["summary"]["suppressed"]


@pytest.mark.parametrize("nested", [False, True])
def test_search_aggs_given_under_both_keys_are_refused(
    idx: tuple[Env, SearchCols], nested: bool
) -> None:
    """The checks must not read one set of aggregations while the engine runs the other."""
    env, sc = idx
    from ella_explore import Scope

    inner = {"aggs": {}, "aggregations": {"doc_count": {"max": {"field": sc.A}}}}
    outer = {"a": {"terms": {"field": sc.G}}}
    body = (
        {"size": 0, "aggs": {"a": {**outer["a"], **inner}}}
        if nested
        else {
            "size": 0,
            "aggs": {},
            "aggregations": outer,
        }
    )
    with pytest.raises(Exception, match="not both"):
        env.shared.sources["idx"].prepare(
            search_stmt(sc.idx, body),
            Scope(frozenset({sc.idx})),
            limit=100,
            resolve=lambda _t: None,
        )
