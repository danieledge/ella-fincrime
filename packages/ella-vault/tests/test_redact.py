"""The redactors and the union pipeline."""

from __future__ import annotations

import pytest
from ella_vault import (
    CapsWordRedactor,
    PatternRedactor,
    RedactionPipeline,
    RedactorError,
    ScriptRedactor,
)
from ella_vault.detectors import Detection


def spans_text(r: RedactionPipeline, text: str) -> list[str]:
    return [text[d.start : d.end] for d in r.spans(text)]


def test_pattern_redactor_finds_structured_values() -> None:
    p = RedactionPipeline([PatternRedactor()])
    got = spans_text(
        p, "Mail ann.lee@example.org or call +44 20 7946 0123 about GB82WEST12345698765432."
    )
    assert "ann.lee@example.org" in got and "GB82WEST12345698765432" in got
    assert any("7946" in g for g in got)


def test_script_redactor_takes_non_latin_runs_as_names() -> None:
    p = RedactionPipeline([ScriptRedactor()])
    text = "Customer Екатерина Петрова and 王伟 and محمد الراشد paid on 2026-01-02"
    got = spans_text(p, text)
    assert "Екатерина Петрова" in got and "王伟" in got and "محمد الراشد" in got
    assert not any("2026" in g for g in got)


def test_caps_words_skips_sentence_starts_and_common_words() -> None:
    p = RedactionPipeline([CapsWordRedactor()])
    got = spans_text(
        p, "Payment from Quillfeather arrived. The case is open. Sent to J. R. Okonkwo today"
    )
    assert "Quillfeather" in got
    assert any(g.startswith("J. R.") and g.endswith("Okonkwo") for g in got)
    assert not any(g in ("The", "Payment") for g in got)


def test_caps_words_takes_all_caps_names_but_not_short_acronyms() -> None:
    p = RedactionPipeline([CapsWordRedactor()])
    got = spans_text(p, "see OKONKWO and the KYC file")
    assert got == ["OKONKWO"]


def test_union_merges_overlaps_and_adjacent_name_parts() -> None:
    class Fixed:
        local = True

        def __init__(self, name: str, spans: list[tuple[int, int]]) -> None:
            self.name, self._s = name, spans

        def spans(self, text: str) -> list[Detection]:
            return [Detection("NAME", a, b, 0.7, self.name) for a, b in self._s]

        def fingerprint(self) -> dict[str, str]:
            return {"name": self.name}

    text = "Aoife Okonkwo paid"
    p = RedactionPipeline([Fixed("a", [(0, 5)]), Fixed("b", [(6, 13)]), Fixed("c", [(3, 8)])])
    out = p.spans(text)
    assert [(d.start, d.end) for d in out] == [(0, 13)]


def test_union_any_detector_is_enough() -> None:
    text = "Note: Aoife Quillfeather rang from 07700 900123"
    only_caps = RedactionPipeline([CapsWordRedactor()])
    only_pat = RedactionPipeline([PatternRedactor()])
    both = RedactionPipeline([only_caps.redactors[0], only_pat.redactors[0]])
    assert any("Quillfeather" in t for t in spans_text(both, text))
    assert any("900123" in t for t in spans_text(both, text))


def test_spans_survive_zero_width_characters_and_map_to_original_offsets() -> None:
    text = "Report from Quill​feather arrived"
    d = RedactionPipeline([CapsWordRedactor()]).spans(text)
    assert len(d) == 1
    assert text[d[0].start : d[0].end].replace("​", "") == "Quillfeather"


def test_existing_tokens_are_not_redacted_again() -> None:
    p = RedactionPipeline([CapsWordRedactor(), PatternRedactor()])
    assert p.spans("Report on PERSON_417 and ACCT_052") == []


def test_apply_tokenises_every_span_and_counts_kinds() -> None:
    p = RedactionPipeline([PatternRedactor(), CapsWordRedactor()])
    seen: list[tuple[str, str]] = []

    def tok(kind: str, raw: str) -> str:
        seen.append((kind, raw))
        return f"{kind}_{len(seen):03d}"

    out, counts = p.apply("Mail zed@example.org about the Quillfeather file", tok)
    assert "zed@example.org" not in out and "Quillfeather" not in out
    assert counts == {"EMAIL": 1, "NAME": 1}


def test_failing_redactor_raises_instead_of_returning_nothing() -> None:
    class Broken:
        name, local = "broken", True

        def spans(self, text: str) -> list[Detection]:
            raise ValueError("boom")

        def fingerprint(self) -> dict[str, str]:
            return {"name": "broken"}

    with pytest.raises(RedactorError):
        RedactionPipeline([PatternRedactor(), Broken()]).spans("anything")


def test_fingerprint_changes_with_the_components() -> None:
    a = RedactionPipeline([PatternRedactor()])
    b = RedactionPipeline([PatternRedactor(strict=True)])
    c = RedactionPipeline([PatternRedactor(), ScriptRedactor()])
    assert len({a.fingerprint(), b.fingerprint(), c.fingerprint()}) == 3
    assert a.fingerprint() == RedactionPipeline([PatternRedactor()]).fingerprint()


def test_script_redactor_keeps_combining_marks_inside_a_name() -> None:
    p = RedactionPipeline([ScriptRedactor()])
    text = "Customer राजेश जोशी paid"
    assert spans_text(p, text) == ["राजेश जोशी"]
