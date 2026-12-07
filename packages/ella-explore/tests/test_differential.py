"""Randomised differential check on the SQL controls.

A short sample runs by default. `pytest -m long` runs thousands of statements; the counts are
printed (`-s`) and asserted: nothing allowed may leak.
"""

from __future__ import annotations

import os
from typing import Any

import pytest
from ella_explore import differential as d
from ella_explore.testing import Env


def test_the_grammar_is_seeded_and_reaches_every_position(env: Env) -> None:
    w = d.World.of(env)
    a, b = d.statements(w, 400, 11), d.statements(w, 400, 11)
    assert a == b and len(set(a)) == 400
    text = "\n".join(a)
    for needle in (
        "WITH ", "WITH RECURSIVE", " UNION ALL ", " INTERSECT ", " EXCEPT ", "OFFSET (SELECT",
        "GROUP BY 1", "GROUP BY c0", "IN (SELECT", "NOT IN (SELECT", "VALUES", "OVER (PARTITION BY",
        "HAVING", "LEFT JOIN", "ORDER BY (SELECT", "FILTER (WHERE", "(WITH ",
    ):  # fmt: skip
        assert needle in text, needle


def test_a_default_sample_of_random_statements_leaks_nothing(tmp_path: Any, world: Any) -> None:
    res = d.run(tmp_path, world, n=int(os.environ.get("ELLA_DIFF_N", "300")), seed=2026)
    print(res.summary())
    assert res.leaked_total == 0, res.leaks[:3]
    assert res.allowed >= 10  # not trivially passing by refusing everything
    assert res.refused >= 10


@pytest.mark.long
@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_thousands_of_random_statements_leak_nothing(tmp_path: Any, world: Any, seed: int) -> None:
    res = d.run(tmp_path, world, n=int(os.environ.get("ELLA_DIFF_LONG_N", "1000")), seed=seed)
    print(f"seed {seed}: {res.summary()}; refusals {dict(res.refusal_codes)}")
    assert res.leaked_total == 0, res.leaks[:3]
    assert res.allowed >= 100
