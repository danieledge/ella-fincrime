"""The eval harness runs offline against the scripted model and must score 100 percent."""

from __future__ import annotations

from evals.ask_eval import CASES, run_all


def test_eval_harness_scores_every_case() -> None:
    rep = run_all()
    bad = [r for r in rep["results"] if not r["ok"]]
    assert rep["cases"] == len(CASES) == 20 and bad == []
