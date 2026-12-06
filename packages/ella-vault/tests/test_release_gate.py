"""The release gate on the held-out split, with the numbers the README reports.

The bounds are wide enough to survive a change of seed or a few more templates, and narrow
enough that a change in what the pipeline does shows up. If one of these moves, update the
README table and docs/adr/0041 in the same change.
"""

from __future__ import annotations

import pytest
from ella_vault import (
    CapsWordRedactor,
    FreeTextGate,
    PatternRedactor,
    Qualification,
    RedactionPipeline,
    ReleaseGate,
    ScriptRedactor,
)
from ella_vault.corpus2 import LDoc, build_corpus
from ella_vault.freetext_eval import DEFAULT_N, DEFAULT_SEED, qualify

PATTERNS = RedactionPipeline([PatternRedactor()])
BASE_UNION = RedactionPipeline([PatternRedactor(), ScriptRedactor(), CapsWordRedactor()])


@pytest.fixture(scope="module")
def heldout() -> list[LDoc]:
    return build_corpus(DEFAULT_SEED, DEFAULT_N, "heldout")


@pytest.fixture(scope="module")
def q_patterns(heldout: list[LDoc]) -> Qualification:
    return qualify(PATTERNS, docs=heldout)


@pytest.fixture(scope="module")
def q_union(heldout: list[LDoc]) -> Qualification:
    return qualify(BASE_UNION, docs=heldout)


def test_pattern_detectors_alone_miss_most_uncommon_names(q_patterns: Qualification) -> None:
    point, _lo, hi, n = q_patterns.rate("NAME")
    assert n > 1000 and 0.12 < point < 0.18 and hi < 0.2


def test_the_base_install_union_reaches_about_four_fifths(q_union: Qualification) -> None:
    point, lo, _hi, n = q_union.rate("NAME")
    assert n > 1000 and 0.76 < point < 0.83 and lo > 0.74


@pytest.mark.parametrize("gate", [0.95, 0.90, 0.85, 0.80])
def test_nothing_in_the_base_install_qualifies_at_or_above_the_union_recall(
    q_patterns: Qualification, q_union: Qualification, gate: float
) -> None:
    for q, pipe in ((q_patterns, PATTERNS), (q_union, BASE_UNION)):
        for bound in ("point", "wilson_lower"):
            rg = ReleaseGate(min_recall={"NAME": gate}, bound=bound)  # type: ignore[arg-type]
            assert FreeTextGate(pipe, q, rg).is_open() is False


def test_the_gate_opens_exactly_when_the_threshold_is_met(q_union: Qualification) -> None:
    point, lo, _, _ = q_union.rate("NAME")
    for bound, value in (("point", point), ("wilson_lower", lo)):
        assert qualification_meets(q_union, value - 1e-9, bound)
        assert not qualification_meets(q_union, value + 1e-3, bound)


def qualification_meets(q: Qualification, need: float, bound: str) -> bool:
    return q.meets(ReleaseGate(min_recall={"NAME": need}, bound=bound))[0]  # type: ignore[arg-type]


def test_default_gate_refuses_every_pipeline_measured_so_far(q_union: Qualification) -> None:
    ok, why = q_union.meets(ReleaseGate())
    assert not ok and "NAME" in why[0]


def test_a_dev_split_measurement_is_refused_even_at_a_low_gate() -> None:
    dev = qualify(BASE_UNION, n=300, split="dev")
    assert dev.split == "dev"
    gate = FreeTextGate(BASE_UNION, dev, ReleaseGate(min_recall={"NAME": 0.1}, min_samples=1))
    ok, why = gate.decision()
    assert not ok and "held-out" in why


def test_pipeline_gate_chain_is_closed_for_t2_as_for_t1(q_union: Qualification) -> None:
    rg = ReleaseGate(min_recall={"NAME": 0.5}, min_samples=100)
    g = FreeTextGate(BASE_UNION, q_union, rg)
    assert g.decision("T1")[0] and g.decision("T2")[0] and g.decision("T0")[0]
    closed = FreeTextGate.closed(rg)
    assert not closed.decision("T1")[0] and not closed.decision("T2")[0]
    assert closed.decision("not-a-tier")[0] is False  # an unknown tier is treated as cloud
