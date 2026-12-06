"""Redactors: things that point at spans of free text that should not leave the perimeter.

A redactor returns spans and nothing else. It does not replace anything; the pipeline merges
the spans of every redactor (a union: if any one of them flags a span, it is tokenised) and the
caller tokenises the merged spans. This keeps each detector small and lets the release gate
(`freetext.py`) measure a pipeline as one unit.

Implementations in this module use only the standard library and the vault's own detectors:

  PatternRedactor   the pattern, checksum and name-dictionary detectors of `detectors.py`
  ScriptRedactor    runs of letters in a non-Latin script, taken as names
  CapsWordRedactor  any capitalised word that is not a common word, not at a sentence start
  RedactionPipeline the union

The local NER redactor is in `redact_ner.py` (optional dependency) and the local-LLM redactor in
`redact_llm.py`. Both are inside the perimeter only.

Nothing here is the last gate. The outbound scanner (`scanner.py`) still runs over the final
request, and a hit there blocks the call.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Callable, Sequence
from typing import Protocol, runtime_checkable

from .detectors import _PRIORITY, TOKEN_TYPE, Detection, detect
from .errors import VaultError
from .names import ALLOW
from .textnorm import strip_invisible

_TOKEN = re.compile(r"\b[A-Z]{2,12}_\d+\b")


class RedactorError(VaultError):
    """A redactor could not run. The caller must treat the text as unredacted and withhold it."""


@runtime_checkable
class Redactor(Protocol):
    """A detector of spans. `local` is True when it runs inside the perimeter."""

    name: str
    local: bool

    def spans(self, text: str) -> list[Detection]: ...

    def fingerprint(self) -> dict[str, str]:
        """What identifies this redactor's behaviour: name, version, model, settings."""
        ...


class PatternRedactor:
    """The vault's own detectors. `strict` adds the capitalised-pair heuristic for names."""

    local = True

    def __init__(self, *, strict: bool = False) -> None:
        self.strict = strict
        self.name = "patterns-strict" if strict else "patterns"

    def spans(self, text: str) -> list[Detection]:
        floor = 0.5 if self.strict else 0.6
        return [d for d in detect(text, pairs=self.strict) if d.confidence >= floor]

    def fingerprint(self) -> dict[str, str]:
        return {"name": self.name, "kind": "patterns", "version": "1", "strict": str(self.strict)}


_NON_LATIN = (
    "CYRILLIC", "GREEK", "ARABIC", "HEBREW", "CJK", "HIRAGANA", "KATAKANA", "HANGUL",
    "DEVANAGARI", "THAI", "ARMENIAN", "GEORGIAN", "BENGALI", "TAMIL", "SYRIAC", "ETHIOPIC",
)  # fmt: skip


def _script(ch: str) -> str:
    # Letters, and the combining vowel signs and marks that Indic and Arabic scripts use inside
    # a word (category M): without them a Devanagari name is cut into pieces.
    if not (ch.isalpha() or unicodedata.category(ch) in ("Mn", "Mc")):
        return ""
    try:
        first = unicodedata.name(ch).split()[0]
    except ValueError:
        return ""
    return first if first in _NON_LATIN else ""


class ScriptRedactor:
    """Runs of letters in a script other than Latin, which the English-trained detectors cannot
    read. Every such run is taken as a name. This over-redacts genuine foreign-language text,
    and that is the intended direction of the error. Letters of one script joined by spaces,
    hyphens and apostrophes are one run, so a given name and a surname go together."""

    local = True
    name = "script"

    def __init__(self, min_chars: int = 2) -> None:
        self._min = min_chars

    def spans(self, text: str) -> list[Detection]:
        out: list[Detection] = []
        i, n = 0, len(text)
        while i < n:
            sc = _script(text[i])
            if not sc:
                i += 1
                continue
            j = i + 1
            end = j
            while j < n:
                c = text[j]
                if _script(c) == sc:
                    j += 1
                    end = j
                elif c in " -'\u2019·・" and j + 1 < n and _script(text[j + 1]) == sc:
                    j += 1
                else:
                    break
            if end - i >= self._min:
                out.append(Detection("NAME", i, end, 0.6, "script"))
            i = max(end, i + 1)
        return out

    def fingerprint(self) -> dict[str, str]:
        return {"name": self.name, "kind": "script", "version": "1", "min_chars": str(self._min)}


_WORD = re.compile(r"[A-Z][a-zÀ-ɏ'\u2019\-]{2,24}|(?<![A-Za-z0-9_\-])[A-Z]{5,24}(?![A-Za-z0-9_\-])")
# Initials written next to a surname: "J. R. Okonkwo", "Okonkwo, A.".
_INITIALS_BEFORE = re.compile(r"(?:\b[A-Z]\.?\s){1,3}$")
_AFTER_INITIAL = re.compile(r"(?:^|\s)[A-Z]\.$")
_INITIALS_AFTER = re.compile(r"^,?\s?(?:[A-Z]\.\s?){1,3}")


class CapsWordRedactor:
    """Any capitalised word that is not in the common-word list and does not start a sentence.

    Blunt on purpose: it is the detector that catches a lone surname or an odd spelling, and it
    also removes place names, products and capitalised terms. Measured over-redaction is in the
    evaluation report."""

    local = True
    name = "caps-words"

    def spans(self, text: str) -> list[Detection]:
        out: list[Detection] = []
        for m in _WORD.finditer(text):
            w = m.group(0)
            if w.casefold() in ALLOW:
                continue
            before = text[: m.start()].rstrip()
            sentence_start = (
                not before or before[-1] in ".!?:\n" or text[max(0, m.start() - 1)] == "\n"
            ) and not _AFTER_INITIAL.search(before)
            if sentence_start and not w.isupper():
                continue
            if _TOKEN.fullmatch(w):
                continue
            start, end = m.start(), m.end()
            pre = _INITIALS_BEFORE.search(text[max(0, start - 12) : start])
            if pre:
                start -= len(pre.group(0))
            post = _INITIALS_AFTER.match(text[end : end + 12])
            if post:
                end += len(post.group(0).rstrip())
            out.append(Detection("NAME", start, end, 0.4, "caps"))
        return out

    def fingerprint(self) -> dict[str, str]:
        return {"name": self.name, "kind": "caps-words", "version": "1"}


def _merge(found: list[Detection], text: str) -> list[Detection]:
    """Union of intervals. Overlaps merge to the widest; the stronger kind wins. Two NAME spans
    with only spaces, dots or hyphens between them are one name."""
    ordered = sorted(found, key=lambda d: (d.start, -d.end))
    out: list[Detection] = []
    for d in ordered:
        if out:
            last = out[-1]
            gap = text[last.end : d.start] if d.start >= last.end else ""
            joinable = d.start < last.end or (
                last.kind == "NAME" and d.kind == "NAME" and re.fullmatch(r"[ .\-]{0,2}", gap)
            )
            if joinable:
                kind = max((last.kind, d.kind), key=lambda k: _PRIORITY.get(k, 0))
                out[-1] = Detection(
                    kind,
                    last.start,
                    max(last.end, d.end),
                    max(last.confidence, d.confidence),
                    last.source if last.source == d.source else f"{last.source}+{d.source}",
                )
                continue
        out.append(d)
    return out


class RedactionPipeline:
    """Union of redactors. Spans are found on text with zero-width characters removed and mapped
    back to the original offsets, spans inside existing tokens are dropped, and a redactor that
    raises makes the whole call fail: a pipeline that could not run is not a pipeline that found
    nothing."""

    def __init__(self, redactors: Sequence[Redactor], *, name: str = "") -> None:
        if not redactors:
            raise ValueError("a pipeline needs at least one redactor")
        self.redactors = tuple(redactors)
        self.name = name or "+".join(r.name for r in redactors)

    @property
    def local_only(self) -> bool:
        return all(r.local for r in self.redactors)

    def spans(self, raw: str) -> list[Detection]:
        text, origin = strip_invisible(raw)
        found: list[Detection] = []
        for r in self.redactors:
            try:
                found.extend(x for x in r.spans(text) if x.kind in TOKEN_TYPE)
            except RedactorError:
                raise
            except Exception as e:
                raise RedactorError(f"redactor {r.name} failed: {type(e).__name__}") from e
        tokens = [(m.start(), m.end()) for m in _TOKEN.finditer(text)]
        found = [d for d in found if not any(d.start < b and a < d.end for a, b in tokens)]
        merged = _merge(found, text)
        return [
            Detection(d.kind, origin[d.start], origin[d.end - 1] + 1, d.confidence, d.source)
            for d in merged
            if d.end > d.start
        ]

    def apply(self, raw: str, tokenise: Callable[[str, str], str]) -> tuple[str, dict[str, int]]:
        """Replace every span with `tokenise(token_type, raw_value)`. Returns text and counts."""
        out = raw
        counts: dict[str, int] = {}
        for d in reversed(self.spans(raw)):
            tok = tokenise(TOKEN_TYPE[d.kind], raw[d.start : d.end])
            out = out[: d.start] + tok + out[d.end :]
            counts[d.kind] = counts.get(d.kind, 0) + 1
        return out, counts

    def describe(self) -> list[dict[str, str]]:
        return [r.fingerprint() for r in self.redactors]

    def fingerprint(self) -> str:
        blob = json.dumps(self.describe(), sort_keys=True).encode()
        return hashlib.sha256(blob).hexdigest()[:16]


__all__ = [
    "CapsWordRedactor",
    "PatternRedactor",
    "RedactionPipeline",
    "Redactor",
    "RedactorError",
    "ScriptRedactor",
]
