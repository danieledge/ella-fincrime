from __future__ import annotations

from pathlib import Path

from ella_vault.corpus import build_corpus
from ella_vault.evaluation import evaluate_detectors, evaluate_pipeline

STRUCTURED = ("ADDRESS", "CARD", "DOB", "EMAIL", "IBAN", "IP", "NATIONAL_ID", "PHONE", "POSTCODE")


def test_corpus_is_deterministic_and_labels_line_up() -> None:
    a, b = build_corpus(3, 40), build_corpus(3, 40)
    assert [d.text for d in a] == [d.text for d in b]
    for d in a:
        for s in d.spans:
            assert d.text[s.start : s.end] == s.value


def test_structured_detectors_meet_the_release_floor() -> None:
    det = evaluate_detectors(build_corpus(7, 300))
    for k in STRUCTURED:
        assert det[k].recall >= 0.99, k
        assert det[k].precision >= 0.95, k


def test_known_entities_never_leak_and_the_unknown_name_gap_is_measured(tmp_path: Path) -> None:
    docs = build_corpus(7, 300)
    bal = (
        evaluate_pipeline(docs, tmp_path / "a", strict=False)
        if (tmp_path / "a").mkdir() is None
        else None
    )
    assert bal is not None
    r = bal.as_dict()["leak_rate"]
    assert r["known:ALL"]["leaked"] == 0  # target 0.999 recall; the synthetic corpus gives 1.0
    for k in STRUCTURED:
        assert r[f"unknown:{k}"]["leaked"] == 0, k
    # The honest number: names nobody registered. Balanced mode misses about half.
    assert 0.3 < r["unknown:NAME"]["rate"] < 0.7
    (tmp_path / "b").mkdir()
    strict = evaluate_pipeline(docs, tmp_path / "b", strict=True).as_dict()
    assert strict["leak_rate"]["unknown:NAME"]["rate"] < 0.05
    assert strict["over_redaction"]["rate"] > bal.as_dict()["over_redaction"]["rate"]
