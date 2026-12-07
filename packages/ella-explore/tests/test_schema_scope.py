"""Finding 3: what one caller may see must not depend on who profiled an object first.

Two principals share one `Shared` (and so one schema cache). The wide one has no denied columns
and sees every object; the narrow one has a denied column and a smaller object scope. Every
order is tried.
"""

from __future__ import annotations

import itertools
import json
from typing import Any

import pytest
from ella_explore import Entitlements, SchemaCache, Scope
from ella_explore.lab import Cols
from ella_explore.testing import Env, make_toolbox

VALUES = ("teacher", "nurse", "cash-intensive retail", "analyst", "driver", "electrician")


def principals(env: Env, c: Cols) -> tuple[Entitlements, Entitlements]:
    wide = env.entitlements("wide")
    narrow = env.entitlements(
        "narrow",
        objects=frozenset({f"wh.{c.T}", "wh.codes"}),
        denied_columns=frozenset({f"wh.{c.T}.{c.O}", f"wh.{c.T}.{c.I}"}),
    )
    return wide, narrow


def describe(env: Env, ent: Entitlements, obj: str) -> dict[str, Any]:
    tb = make_toolbox(env, ent=ent, run_id=f"r-{ent.subject}")
    out = tb.call("describe", {"source": "wh", "object": obj})
    assert out.status == "ok", out.payload
    payload: dict[str, Any] = out.payload
    return payload


ORDERS = list(itertools.permutations(["wide", "narrow"]))


@pytest.mark.parametrize("order", ORDERS, ids=["-".join(o) for o in ORDERS])
def test_the_narrow_principal_never_sees_what_the_wide_one_profiled(
    env: Env, order: tuple[str, str]
) -> None:
    c = Cols.of(env)
    wide, narrow = principals(env, c)
    who = {"wide": wide, "narrow": narrow}
    results: dict[str, dict[str, Any]] = {}
    for name in order:
        # the wide caller also profiles the other objects, which is what creates join candidates
        if name == "wide":
            for obj in (env.obj["accounts"], env.obj["transactions"]):
                describe(env, wide, obj)
        results[name] = describe(env, who[name], c.T)

    nar = json.dumps(results["narrow"])
    cols = {col["name"] for col in results["narrow"]["columns"]}
    assert c.O not in cols and c.I not in cols, "a denied column is described"
    assert not any(v in nar for v in VALUES), "a value of a denied column is shown"
    assert env.names[0] not in nar
    assert "account" not in json.dumps(results["narrow"]["likely_joins"]), (
        "a join into an object out of scope"
    )
    assert c.I not in json.dumps(results["narrow"]["likely_joins"])
    assert not any(c.O in str(r) for r in results["narrow"]["masked_sample"])

    # nothing is lost the other way round: the wide principal still sees every column
    wcols = {col["name"] for col in results["wide"]["columns"]}
    assert {c.O, c.I} <= wcols
    assert any(v in json.dumps(results["wide"]) for v in VALUES)


@pytest.mark.parametrize("order", ORDERS, ids=["-".join(o) for o in ORDERS])
def test_likely_joins_are_computed_from_the_callers_own_scope(
    env: Env, order: tuple[str, str]
) -> None:
    c = Cols.of(env)
    wide = env.entitlements("wide")
    narrow = env.entitlements("narrow", denied_columns=frozenset({f"wh.{env.obj['accounts']}.cif"}))
    seenj: dict[str, list[dict[str, Any]]] = {}
    for name in order:
        ent = wide if name == "wide" else narrow
        describe(env, ent, c.T)
        d = describe(env, ent, env.obj["accounts"])
        seenj[name] = d["likely_joins"]
    assert any("cif" in json.dumps(j) for j in seenj["wide"]), "the wide caller should see the join"
    assert "cif" not in json.dumps(seenj["narrow"])


@pytest.mark.parametrize("order", ORDERS, ids=["-".join(o) for o in ORDERS])
def test_object_lists_and_counts_follow_the_caller(env: Env, order: tuple[str, str]) -> None:
    c = Cols.of(env)
    wide, narrow = principals(env, c)
    listed: dict[str, set[str]] = {}
    for name in order:
        ent = wide if name == "wide" else narrow
        tb = make_toolbox(env, ent=ent, run_id=f"r-{name}")
        if name == "wide":
            describe(env, wide, env.obj["accounts"])
        out = tb.call("list_sources", {})
        listed[name] = {o["name"] for s in out.payload["sources"] for o in s["objects"]}
    assert listed["narrow"] == {c.T, "codes"}
    assert env.obj["accounts"] in listed["wide"]
    out = make_toolbox(env, ent=narrow).call(
        "describe", {"source": "wh", "object": env.obj["accounts"]}
    )
    assert out.status == "refused"


def test_a_query_class_comes_from_the_callers_own_profile(env: Env) -> None:
    """A column the wide caller profiled as a category must not decide how the narrow caller's
    outputs are masked, and a column that was never profiled for a caller is the strict class."""
    c = Cols.of(env)
    wide, _ = principals(env, c)
    describe(env, wide, c.T)
    cache = env.shared.schema
    nscope = Scope(frozenset({c.T}), frozenset({(c.T, c.O)}))
    assert (
        cache.cls("wh", c.T, c.O, nscope).kind == "token"
    )  # not profiled for this scope: strictest


def test_the_cache_is_keyed_by_what_each_scope_may_read(env: Env) -> None:
    c = Cols.of(env)
    cache = SchemaCache()
    src = env.source
    wide_scope = Scope(frozenset({c.T}))
    narrow_scope = Scope(frozenset({c.T}), frozenset({(c.T, c.O)}))
    p_narrow = cache.profile(src, c.T, narrow_scope)
    p_wide = cache.profile(src, c.T, wide_scope)
    assert c.O not in p_narrow.classes and c.O in p_wide.classes
    assert all(c.O not in r for r in p_narrow.sample)
    # asking again, in the other order, gives the same answers
    assert c.O not in cache.profile(src, c.T, narrow_scope).classes
    assert c.O in cache.profile(src, c.T, wide_scope).classes
    assert cache.profile(src, c.T, narrow_scope) is p_narrow
