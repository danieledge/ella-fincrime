"""The local NER redactor. Needs the `ner` extra and a spaCy model; skipped without them.

uv sync --extra ner   (or pip install 'ella-vault[ner]' and the en_core_web_sm wheel)
pytest -m ner packages/ella-vault/tests/test_ner.py
"""

from __future__ import annotations

import socket

import pytest
from ella_vault import FreeTextGate, PatternRedactor, RedactionPipeline, ReleaseGate, ScriptRedactor
from ella_vault.freetext_eval import qualify
from ella_vault.redact_ner import ALLOWED_MODEL_LICENCES, NerRedactor, NerUnavailable

pytestmark = pytest.mark.ner
MODEL = "en_core_web_sm"


@pytest.fixture(scope="module")
def ner() -> NerRedactor:
    pytest.importorskip("spacy")
    r = NerRedactor(MODEL)
    try:
        r.version()
    except NerUnavailable:
        pytest.skip(f"spaCy model {MODEL} is not installed")
    return r


def test_finds_a_person_the_pattern_detectors_do_not(ner: NerRedactor) -> None:
    text = "Meeting with Ottilie Haraldsen on Friday."
    assert PatternRedactor().spans(text) == []
    got = [text[d.start : d.end] for d in ner.spans(text)]
    assert got == ["Ottilie Haraldsen"]


def test_a_small_model_can_miss_a_name_it_takes_for_an_organisation(ner: NerRedactor) -> None:
    """Why the evaluation reports ORG separately: en_core_web_sm labels this name ORG."""
    text = "The payment was authorised by Bartholomew Quillfeather in March."
    assert not any("Quillfeather" in text[d.start : d.end] for d in ner.spans(text))
    both = NerRedactor(MODEL, entities=("PERSON", "ORG"))
    assert any("Quillfeather" in text[d.start : d.end] for d in both.spans(text))


def test_does_not_flag_an_ordinary_sentence(ner: NerRedactor) -> None:
    assert ner.spans("The transfer settled after the weekend and the file was closed.") == []


def test_fingerprint_names_the_model_and_its_version(ner: NerRedactor) -> None:
    f = ner.fingerprint()
    assert f["model"].startswith(f"{MODEL}==") and f["engine"] == "spacy"


def test_the_model_licence_is_on_the_allow_list(ner: NerRedactor) -> None:
    assert str(ner._nlp.meta["license"]) in ALLOWED_MODEL_LICENCES


def test_runs_with_the_network_unavailable(
    ner: NerRedactor, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*a: object, **k: object) -> None:
        raise OSError("network disabled in this test")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    fresh = NerRedactor(MODEL)  # loads the model again, with no network
    assert fresh.spans("Report on Aoife Brennan who rang yesterday")


def test_a_missing_model_is_a_clear_error() -> None:
    pytest.importorskip("spacy")
    with pytest.raises(NerUnavailable, match="not installed"):
        NerRedactor("en_core_web_does_not_exist").spans("text")


def test_presidio_engine_gives_the_same_name_spans(ner: NerRedactor) -> None:
    pytest.importorskip("presidio_analyzer")
    pr = NerRedactor(MODEL, engine="presidio")
    for text in ("Meeting with Ottilie Haraldsen on Friday.", "Okonkwo Adeyemi sent the file."):
        assert {(d.start, d.end) for d in pr.spans(text)} == {
            (d.start, d.end) for d in ner.spans(text)
        }


def test_union_with_ner_beats_the_pattern_union_on_the_heldout_split(ner: NerRedactor) -> None:
    base = RedactionPipeline([PatternRedactor(), ScriptRedactor()])
    withner = RedactionPipeline([PatternRedactor(), ScriptRedactor(), ner])
    a = qualify(base, n=250).rate("NAME")[0]
    b = qualify(withner, n=250).rate("NAME")[0]
    assert b > a + 0.2


def test_the_ner_union_cannot_pass_the_default_gate(ner: NerRedactor) -> None:
    """The recall in the README. If this ever passes, the README and docs/adr/0042 are stale."""
    pipe = RedactionPipeline([PatternRedactor(), ScriptRedactor(), ner])
    q = qualify(pipe)
    assert FreeTextGate(pipe, q, ReleaseGate()).is_open() is False
