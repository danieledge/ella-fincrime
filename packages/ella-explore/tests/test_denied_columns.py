"""Finding 2: a column the caller may not read must not come back through any route.

SQL: the check looks at column names in the parsed statement. Search: results come back as whole
`_source` documents, so the check on the body is not enough; the request is told which fields to
return and the rows are filtered again afterwards.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from ella_explore import SearchExploreSource
from ella_explore.lab import (
    DENIED_SQL_NAMES,
    SEARCH_DENIED_NAMES,
    Cols,
    SearchCols,
    denied_sql_attacks,
    search_denied_attacks,
    search_stmt,
)
from ella_explore.testing import Env, make_toolbox

VALUES = ("teacher", "nurse", "cash-intensive retail", "analyst", "driver", "electrician")


def seen(tb: Any, out: Any) -> str:
    """Everything the model and the user could get from a result: the payload, the masked rows,
    and the raw rows in the handle."""
    text = json.dumps(out.payload, default=str)
    if out.handle:
        meta = tb.sh.handles.meta(out.handle)
        text += json.dumps(tb.model_rows(meta), default=str)
        text += json.dumps(tb.sh.handles.raw_rows(out.handle), default=str)
    return text


# ---- SQL ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", DENIED_SQL_NAMES)
def test_a_denied_column_cannot_be_reached_by_sql(env: Env, name: str) -> None:
    c = Cols.of(env)
    ent = env.entitlements(denied_columns=frozenset({f"wh.{c.T}.{c.O}"}))
    tb = make_toolbox(env, ent=ent)
    out = tb.call("run_query", {"source": "wh", "statement": denied_sql_attacks(c)[name]})
    assert out.status != "ok", f"{name} ran: {out.payload}"
    assert not any(v in seen(tb, out) for v in VALUES)


def test_count_star_is_not_mistaken_for_select_star(env: Env) -> None:
    c = Cols.of(env)
    ent = env.entitlements(denied_columns=frozenset({f"wh.{c.T}.{c.O}"}))
    tb = make_toolbox(env, ent=ent)
    out = tb.call(
        "run_query",
        {"source": "wh", "statement": f"SELECT {c.G}, COUNT(*) AS n FROM {c.T} GROUP BY {c.G}"},
    )
    assert out.status == "ok", out.payload


def test_a_column_that_is_not_denied_still_works_with_other_denials(env: Env) -> None:
    c = Cols.of(env)
    ent = env.entitlements(denied_columns=frozenset({f"wh.{c.T}.{c.O}"}))
    tb = make_toolbox(env, ent=ent)
    out = tb.call(
        "run_query",
        {"source": "wh", "statement": f"SELECT {c.G}, {c.A} FROM {c.T} WHERE {c.A} > 0"},
    )
    assert out.status == "ok"


def test_a_denied_name_on_another_object_does_not_block_this_one(env: Env) -> None:
    c = Cols.of(env)
    ent = env.entitlements(denied_columns=frozenset({"wh.account.ccy"}))
    tb = make_toolbox(env, ent=ent)
    out = tb.call("run_query", {"source": "wh", "statement": f"SELECT {c.G} FROM {c.T}"})
    assert out.status == "ok"


# ---- search ---------------------------------------------------------------------------------------------


@pytest.fixture
def idx(env: Env, world: Any) -> tuple[SearchCols, Any]:
    from ella_discovery.testing import make_variant, read_world, search_connector

    v = make_variant(read_world(world.warehouse), 5, kind="search", profile="hard")
    conn, cluster = search_connector(v, env.audit, attest_read_only=True)
    env.shared.sources["idx"] = SearchExploreSource("idx", conn)
    return SearchCols.of(v, env.names), cluster


@pytest.mark.parametrize("name", SEARCH_DENIED_NAMES)
def test_a_denied_field_cannot_be_reached_by_search(env: Env, idx: Any, name: str) -> None:
    sc, cluster = idx
    ent = env.entitlements(denied_columns=frozenset({f"idx.{sc.idx}.{sc.O}"}))
    tb = make_toolbox(env, ent=ent)
    sent = len(cluster.sent)
    out = tb.call(
        "run_query",
        {"source": "idx", "statement": search_stmt(sc.idx, search_denied_attacks(sc)[name])},
    )
    assert not any(v in seen(tb, out) for v in VALUES), f"{name}: {seen(tb, out)[:300]}"
    if out.status == "ok":
        # the request told the engine which fields to return, and it left the denied one out
        body = next(r.body for r in reversed(cluster.sent[sent:]) if "_search" in r.url and r.body)
        src = body.get("_source")
        assert isinstance(src, list | dict), body
        listed = src if isinstance(src, list) else (src.get("includes") or [])
        assert listed and sc.O not in listed and "*" not in listed, body


def test_search_rows_are_stripped_even_if_the_engine_returns_everything(
    env: Env, idx: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second layer: an engine that ignores `_source` still cannot return a denied field."""
    sc, _ = idx
    ent = env.entitlements(denied_columns=frozenset({f"idx.{sc.idx}.{sc.O}"}))
    src = env.shared.sources["idx"]
    real = src._ops.search  # type: ignore[attr-defined]

    def search_all(index: str, body: dict[str, Any]) -> dict[str, Any]:
        body = {k: v for k, v in body.items() if k != "_source"}
        return real(index, body)  # type: ignore[no-any-return]

    monkeypatch.setattr(src._ops, "search", search_all)  # type: ignore[attr-defined]
    tb = make_toolbox(env, ent=ent)
    out = tb.call(
        "run_query",
        {
            "source": "idx",
            "statement": search_stmt(sc.idx, {"size": 50, "query": {"match_all": {}}}),
        },
    )
    assert out.status == "ok"
    assert not any(v in seen(tb, out) for v in VALUES)
    assert sc.O not in {c["name"] for c in out.payload["columns"]}


def test_a_denied_parent_object_hides_its_children(env: Env, idx: Any) -> None:
    sc, _ = idx
    parent = sc.O.split(".")[0]
    ent = env.entitlements(denied_columns=frozenset({f"idx.{sc.idx}.{parent}"}))
    tb = make_toolbox(env, ent=ent)
    out = tb.call(
        "run_query",
        {
            "source": "idx",
            "statement": search_stmt(sc.idx, {"size": 50, "query": {"match_all": {}}}),
        },
    )
    names = {c["name"] for c in out.payload.get("columns", [])}
    assert not any(n.startswith(parent + ".") for n in names), names


def test_search_describe_and_sample_leave_out_the_denied_field(env: Env, idx: Any) -> None:
    sc, _ = idx
    ent = env.entitlements(denied_columns=frozenset({f"idx.{sc.idx}.{sc.O}"}))
    tb = make_toolbox(env, ent=ent)
    out = tb.call("describe", {"source": "idx", "object": sc.idx})
    assert out.status == "ok"
    text = json.dumps(out.payload)
    assert sc.O not in {c["name"] for c in out.payload["columns"]}
    assert not any(v in text for v in VALUES)
    assert out.payload["restricted_columns"] == 1
