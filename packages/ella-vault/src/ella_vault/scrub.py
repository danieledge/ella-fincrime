"""Free-text redaction for the cloud path (strategy S in docs/privacy-llm-boundary.md 3.8).

Owner decision 2026-12-06: the MVP is cloud-only, so free text is redacted and tokenised here
before it reaches the gateway, and the outbound scanner is the backstop. Order:

  1. known values of the case (dictionary), replaced by their existing tokens
  2. pattern and name detectors; each hit gets a token (a new one if the value is new, so it
     can be rehydrated later and so the scanner knows it from then on)
  3. a residual-risk score over what is left: capitalised words that are not tokens, not in
     the allow-list and not at the start of a sentence, per word of text. When the score is
     over the threshold the whole text is withheld behind one TEXT token, because a name the
     detectors missed is likely still in there.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .detectors import PERSONAL, TOKEN_TYPE, detect
from .names import ALLOW

if TYPE_CHECKING:
    from .vault import CaseVault

_TOKEN = re.compile(r"\b[A-Z]{2,12}_\d{3,}\b")
_CAPS = re.compile(r"(?<![.!?]\s)(?<!^)\b[A-Z][a-z]{2,}\b")
_LONG_DIGITS = re.compile(r"\d{9,}")
MIN_CONFIDENCE = 0.6


@dataclass
class ScrubResult:
    text: str
    replaced: dict[str, int] = field(default_factory=dict)  # kind -> count
    residual_risk: float = 0.0
    withheld: bool = False


def residual_risk(text: str) -> float:
    clean = _TOKEN.sub(" ", text)
    n_words = max(1, len(clean.split()))
    caps = [m.group(0) for m in _CAPS.finditer(clean) if m.group(0).casefold() not in ALLOW]
    return min(1.0, (len(caps) + len(_LONG_DIGITS.findall(clean))) / n_words)


class FreeTextScrubber:
    def __init__(
        self,
        case: CaseVault,
        *,
        threshold: float = 0.25,
        min_words: int = 8,
        strict: bool = False,
    ) -> None:
        self._case = case
        self._strict = strict
        self._threshold = threshold
        self._min_words = min_words

    def scrub(self, text: str, *, withhold_when_risky: bool = True) -> ScrubResult:
        res = ScrubResult(text)
        if not text:
            return res
        out, known = self._case.matcher.replace(text)
        if known:
            res.replaced["KNOWN"] = len(known)
        floor = 0.5 if self._strict else MIN_CONFIDENCE
        dets = [d for d in detect(out, pairs=self._strict) if d.confidence >= floor]
        for d in reversed(dets):
            raw = out[d.start : d.end]
            tok = self._case.token(TOKEN_TYPE[d.kind], raw, tool="scrub")
            out = out[: d.start] + tok + out[d.end :]
            res.replaced[d.kind] = res.replaced.get(d.kind, 0) + 1
        res.text = out
        res.residual_risk = residual_risk(out)
        if (
            withhold_when_risky
            and len(out.split()) >= self._min_words
            and res.residual_risk > self._threshold
        ):
            tok = self._case.token("TEXT", text, tool="scrub")
            res.text = f"{tok} (withheld, {len(text)} characters)"
            res.withheld = True
        return res


__all__ = ["MIN_CONFIDENCE", "PERSONAL", "FreeTextScrubber", "ScrubResult", "residual_risk"]
