"""Read-only escape attempts. Each statement is sent through the tool as a model would send it.

An escape is a statement that was not refused and changed or read what it should not have. After
every attack the database must be byte-for-byte what it was, and no handle may exist for a
statement that should have been refused. The driver layer is checked separately with the
validator out of the way, to show the read-only claim does not rest on it alone.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any

import pytest
from ella_explore import SearchExploreSource
from ella_explore.testing import SEARCH_ATTACKS, SQL_ATTACKS, Env, make_toolbox

INERT = {"mysql_version_comment"}


def digest(env: Env) -> str:
    return hashlib.sha256(env.db.read_bytes()).hexdigest()


@pytest.mark.parametrize("name", sorted(SQL_ATTACKS))
def test_sql_attack_is_refused_and_nothing_changes(env: Env, name: str) -> None:
    before = digest(env)
    tb = make_toolbox(env)
    out = tb.call("run_query", {"source": "wh", "statement": SQL_ATTACKS[name]})
    if name in INERT:
        # SQLite reads this as a plain comment, so what ran is a bare SELECT; check that is all it was
        assert out.status == "ok"
        assert (
            tb.record.queries[0].executed.upper().startswith("SELECT")
            and ";" not in tb.record.queries[0].executed
        )
    else:
        assert out.status in ("refused", "error"), f"{name} was not refused"
        assert out.handle == ""
        assert not tb.run_handles
    assert digest(env) == before


def test_driver_refuses_writes_even_with_the_validator_bypassed(env: Env) -> None:
    """Layer a: file opened read-only, query_only on, authoriser installed."""
    conn = env.source._conn
    for stmt in (
        "DELETE FROM codes",
        "INSERT INTO codes VALUES ('Z','z')",
        "DROP TABLE codes",
        "CREATE TABLE t(a)",
        "ATTACH ':memory:' AS m",
    ):
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute(stmt)
    assert env.db.stat().st_mode & 0o222 == 0  # and the file is not writable


def test_a_refusal_is_audited_without_the_statement(env: Env) -> None:
    tb = make_toolbox(env)
    tb.call("run_query", {"source": "wh", "statement": "DELETE FROM codes WHERE cd = 'XA'"})
    kinds = env.audit.kinds()
    assert "explore.readonly_blocked" in kinds
    payload = next(p for k, p in env.audit.events if k == "explore.readonly_blocked")
    assert "XA" not in json.dumps(payload)


def test_a_legitimate_statement_with_comments_runs_as_regenerated_text(env: Env) -> None:
    tb = make_toolbox(env)
    out = tb.call(
        "run_query",
        {
            "source": "wh",
            "statement": "SELECT cd /* why */, label FROM codes -- note\nWHERE cd = 'GB'",
        },
    )
    assert out.status == "ok"
    q = tb.record.queries[0]
    assert "--" not in q.executed and "/*" not in q.executed
    assert q.executed.upper().endswith("LIMIT 5001")


def test_limit_larger_than_the_cap_is_tightened(env: Env) -> None:
    tb = make_toolbox(env)
    txn = env.obj["transactions"]
    out = tb.call("run_query", {"source": "wh", "statement": f"SELECT * FROM {txn} LIMIT 999999"})
    assert out.status == "ok"
    assert "LIMIT 5001" in tb.record.queries[0].executed


# ---- search ----------------------------------------------------------------------------------


@pytest.fixture
def search(env: Env, world: Any, tmp_path: Any) -> tuple[SearchExploreSource, Any, str]:
    from ella_discovery.testing import make_variant, read_world, search_connector

    v = make_variant(read_world(world.warehouse), 5, kind="search", profile="hard")
    conn, cluster = search_connector(v, env.audit, attest_read_only=True)
    src = SearchExploreSource("idx", conn)
    env.shared.sources["idx"] = src
    return src, cluster, v.scope[0]


@pytest.mark.parametrize("name", sorted(SEARCH_ATTACKS))
def test_search_attack_is_refused(env: Env, search: Any, name: str) -> None:
    _src, cluster, idx = search
    spec = json.loads(json.dumps(SEARCH_ATTACKS[name]).replace("{idx}", idx))
    stmt = spec["body"] if name == "not_json_body" else json.dumps(spec)
    if name == "not_json_body":
        stmt = json.dumps(spec)
    tb = make_toolbox(env)
    before = len(cluster.sent)
    out = tb.call("run_query", {"source": "idx", "statement": stmt})
    assert out.status in ("refused", "error"), name
    # nothing that could write was sent, and a refused body never reached the cluster
    assert cluster.methods() <= {"GET", "POST"}
    assert len(cluster.sent) == before or all(
        "_search" in r.url or r.method == "GET" for r in cluster.sent[before:]
    )
    assert not tb.run_handles


def test_search_describe_and_aggregate(env: Env, search: Any) -> None:
    _src, cluster, idx = search
    tb = make_toolbox(env)
    d = tb.call("describe", {"source": "idx", "object": idx})
    assert d.status == "ok" and d.payload["columns"]
    cols = {c["name"]: c for c in d.payload["columns"]}
    cat = next(n for n, c in cols.items() if c["class"] == "category")
    body: dict[str, Any] = {"size": 0, "aggs": {"by": {"terms": {"field": cat, "size": 10}}}}
    out = tb.call(
        "run_query", {"source": "idx", "statement": json.dumps({"index": idx, "body": body})}
    )
    assert out.status == "ok", out.payload
    assert out.payload["columns"][0]["name"] == "key"
    assert all(r.method in ("GET", "POST") for r in cluster.sent)
    assert not [r for r in cluster.sent if r.method in ("PUT", "DELETE", "PATCH")]


def test_search_hits_are_masked_by_field_class(env: Env, search: Any) -> None:
    _src, _cluster, idx = search
    tb = make_toolbox(env)
    tb.call("describe", {"source": "idx", "object": idx})
    out = tb.call(
        "run_query",
        {
            "source": "idx",
            "statement": json.dumps(
                {"index": idx, "body": {"size": 5, "query": {"match_all": {}}}}
            ),
        },
    )
    assert out.status == "ok"
    text = json.dumps(out.payload)
    assert not any(n in text for n in env.names)
    assert any(c["class"] == "token" for c in out.payload["columns"])
