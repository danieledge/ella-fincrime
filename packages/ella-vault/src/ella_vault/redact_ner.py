"""Local named-entity redactor: spaCy, optionally through Microsoft Presidio.

Needs the `ner` extra (`pip install ella-vault[ner]`) and a spaCy model installed as a package.
Everything runs in process on CPU. Nothing is fetched at run time: the model is a wheel that
was installed beforehand, and Presidio is configured with a spaCy engine and no remote
recognisers. `tests/test_ner.py` runs a document with the network disabled.

Licences (also in THIRD_PARTY.md): spaCy MIT, Presidio MIT, the `en_core_web_*` models MIT
(trained on OntoNotes 5, which Explosion licenses for commercial use). Models with
non-commercial licences are not used and not accepted here: see `ALLOWED_MODEL_LICENCES`.

Which engine: `spacy` reads the `PERSON` entities directly. `presidio` goes through the
Presidio analyzer, which wraps the same spaCy model and adds its own pattern recognisers. On
names the two give the same spans for the same model (docs/adr/0042), so Presidio only adds
value when its structured recognisers are wanted, at the cost of a larger install.
"""

from __future__ import annotations

import importlib
from typing import Any

from .detectors import Detection
from .redact import RedactorError

ALLOWED_MODEL_LICENCES = frozenset({"MIT", "Apache-2.0", "BSD-3-Clause", "BSD-2-Clause"})
_PRESIDIO_KINDS = {
    "PERSON": "NAME",
    "PHONE_NUMBER": "PHONE",
    "EMAIL_ADDRESS": "EMAIL",
    "IBAN_CODE": "IBAN",
    "CREDIT_CARD": "CARD",
    "IP_ADDRESS": "IP",
    "CRYPTO": "CRYPTO",
    "UK_NHS": "NATIONAL_ID",
    "US_SSN": "NATIONAL_ID",
    "UK_NINO": "NATIONAL_ID",
}
# ORG is only used when asked for: small models often label an unfamiliar full name as an
# organisation, and the price is that real organisations are removed too.
_SPACY_KINDS = {"PERSON": "NAME", "ORG": "NAME"}


class NerUnavailable(RedactorError):
    """The `ner` extra or the model is not installed. Install it, or leave this redactor out."""


class NerRedactor:
    local = True

    def __init__(
        self,
        model: str = "en_core_web_sm",
        *,
        engine: str = "spacy",
        entities: tuple[str, ...] = ("PERSON",),
        min_score: float = 0.0,
    ) -> None:
        if engine not in ("spacy", "presidio"):
            raise ValueError("engine must be 'spacy' or 'presidio'")
        self.model, self.engine, self.entities, self._min = model, engine, entities, min_score
        extra = "".join(f"+{e.lower()}" for e in entities if e != "PERSON")
        self.name = f"ner-{engine}-{model}{extra}"
        self._nlp: Any = None
        self._analyzer: Any = None

    # ---- loading -----------------------------------------------------------------------
    def _load(self) -> None:
        if self._nlp is not None or self._analyzer is not None:
            return
        try:
            spacy = importlib.import_module("spacy")
        except ImportError as e:
            raise NerUnavailable("spaCy is not installed: pip install ella-vault[ner]") from e
        try:
            nlp = spacy.load(self.model, disable=["lemmatizer"])
        except OSError as e:
            raise NerUnavailable(
                f"spaCy model {self.model} is not installed (install the model wheel)"
            ) from e
        licence = str(nlp.meta.get("license", ""))
        if licence not in ALLOWED_MODEL_LICENCES:
            raise NerUnavailable(
                f"model {self.model} has licence {licence!r}, which is not allowed"
            )
        self._nlp = nlp
        if self.engine == "presidio":
            try:
                analyzer_mod = importlib.import_module("presidio_analyzer")
                engine_mod = importlib.import_module("presidio_analyzer.nlp_engine")
            except ImportError as e:
                raise NerUnavailable(
                    "Presidio is not installed: pip install ella-vault[ner]"
                ) from e
            provider = engine_mod.NlpEngineProvider(
                nlp_configuration={
                    "nlp_engine_name": "spacy",
                    "models": [{"lang_code": "en", "model_name": self.model}],
                }
            )
            self._analyzer = analyzer_mod.AnalyzerEngine(
                nlp_engine=provider.create_engine(), supported_languages=["en"]
            )

    def version(self) -> str:
        self._load()
        v = str(self._nlp.meta.get("version", ""))
        return f"{self.model}=={v}"

    # ---- detection ---------------------------------------------------------------------
    def spans(self, text: str) -> list[Detection]:
        self._load()
        if not text.strip():
            return []
        if self._analyzer is not None:
            res = self._analyzer.analyze(
                text=text, language="en", entities=list(self.entities), score_threshold=self._min
            )
            return [
                Detection(
                    _PRESIDIO_KINDS[r.entity_type], r.start, r.end, float(r.score), "presidio"
                )
                for r in res
                if r.entity_type in _PRESIDIO_KINDS
            ]
        doc = self._nlp(text)
        return [
            Detection(_SPACY_KINDS[e.label_], e.start_char, e.end_char, 0.7, "spacy")
            for e in doc.ents
            if e.label_ in self.entities and e.label_ in _SPACY_KINDS
        ]

    def fingerprint(self) -> dict[str, str]:
        return {
            "name": self.name, "kind": "ner", "engine": self.engine,
            "model": self.version(), "entities": ",".join(self.entities),
        }  # fmt: skip


__all__ = ["ALLOWED_MODEL_LICENCES", "NerRedactor", "NerUnavailable"]
