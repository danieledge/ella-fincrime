"""The search path has the same class of gap: a field name in a position the field walker does not
read. The connector's validator is a closed grammar and refuses what it does not know, so there is
no exploit through it today; these tests pin that, and pin the second line, which does not rely on
the validator: every field name that appears anywhere in the request must have been read as a
field, or it is refused (a denied name) or treated as a restricted use (any other known field).
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from ella_explore import sources
from ella_explore.lab import SearchCols, fork, search_stmt, search_structural_attacks
from ella_explore.testing import Env, make_toolbox


@pytest.fixture
def idx(env: Env, world: Any) -> SearchCols:
    from ella_discovery.testing import make_variant, read_world, search_connector
    from ella_explore import SearchExploreSource

    v = make_variant(read_world(world.warehouse), 5, kind="search", profile="hard")
    conn, _cluster = search_connector(v, env.audit, attest_read_only=True)
    env.shared.sources["idx"] = SearchExploreSource("idx", conn)
    return SearchCols.of(v, env.names)


def run_search(
    env: Env, s: SearchCols, body: dict[str, Any], denied: str | None = None
) -> tuple[str, str, str]:
    ent = env.entitlements(denied_columns=frozenset({f"idx.{s.idx}.{denied}"})) if denied else None
    tb = make_toolbox(fork(env), ent=ent, run_id="s")
    out = tb.call("run_query", {"source": "idx", "statement": search_stmt(s.idx, body)})
    shown = json.dumps(out.payload, default=str)
    if out.handle:
        meta = tb.sh.handles.meta(out.handle)
        shown += json.dumps(tb.model_rows(meta), default=str)
        shown += json.dumps(tb.sh.handles.raw_rows(out.handle), default=str)
    return out.status, out.code or "", shown


VALUES = ("teacher", "nurse", "analyst", "driver", "electrician")


def test_a_denied_field_is_refused_wherever_the_request_puts_it(env: Env, idx: SearchCols) -> None:
    for name, body in search_structural_attacks(idx).items():
        status, _code, shown = run_search(env, idx, body, denied=idx.O)
        assert status != "ok" or not any(v in shown for v in VALUES), name
        assert status != "ok", name


def test_a_denied_field_in_a_position_nobody_reads_is_refused_before_the_connector(
    env: Env, idx: SearchCols
) -> None:
    """The connector's validator would refuse the unknown key too. This is the check that does
    not depend on it."""
    for name in ("unknown_key", "unknown_nested", "inside_a_clause_option"):
        status, code, _shown = run_search(
            env, idx, search_structural_attacks(idx)[name], denied=idx.O
        )
        assert (status, code) == ("refused", "denied_column"), name


def test_an_identifying_field_in_a_position_nobody_reads_counts_as_a_restricted_use(
    env: Env, idx: SearchCols
) -> None:
    body = {"size": 5, "query": {"match_all": {}}, "future_option": {"x": idx.N}}
    status, code, _shown = run_search(env, idx, body)
    assert (status, code) == ("refused", "pattern_on_identifier")


def test_names_the_author_chooses_are_not_field_references(env: Env, idx: SearchCols) -> None:
    body = {"size": 0, "aggs": {idx.O: {"terms": {"field": idx.G, "size": 10}}}}
    status, _code, shown = run_search(env, idx, body, denied=idx.O)
    assert status == "ok" and not any(v in shown for v in VALUES)
    body = {"size": 0, "aggs": {"f": {"filters": {"filters": {idx.O: {"term": {idx.G: "R1"}}}}}}}
    assert run_search(env, idx, body, denied=idx.O)[0] != "internal_error"


def test_every_string_of_the_request_is_accounted_for() -> None:
    body = {
        "size": 5,
        "query": {
            "bool": {
                "must": [{"match": {"tier": "R1"}}, {"multi_match": {"query": "x", "fields": ["name"]}}],
                "filter": [{"exists": {"field": "city"}}, {"nested": {"path": "p", "query": {"match_all": {}}}}],
            }
        },
        "aggs": {"tier": {"terms": {"field": "tier"}, "aggs": {"m": {"avg": {"field": "amount"}}}}},
        "sort": [{"amount": "desc"}, "name"],
        "_source": ["tier", "name"],
        "fields": ["city"],
    }  # fmt: skip
    seen: set[tuple[Any, ...]] = set()
    sources._walk_fields(body, [], seen)
    known = ["tier", "name", "city", "amount", "p"]
    assert sources._unread_names(body, seen, known, frozenset({"city"})) == []
    body["x_future"] = {"k": "name", "j": ["city"]}
    assert sorted(sources._unread_names(body, seen, known, frozenset({"city"}))) == ["city", "name"]
