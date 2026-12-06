"""Treating uploaded text as data.

Comments, documents and string literals can carry instructions aimed at a model. The pipeline
does not read them as instructions: extraction is deterministic, and a model only ever sees a
short, redacted snippet inside a data block, asked for a fixed JSON shape (drafting.py). This
module adds two things on top. `sanitise` strips characters that hide text from a reader, and
`injection_hits` flags lines that read like an instruction to an assistant. A hit lowers the
confidence of the items that cite the line, forces individual review, and keeps the line out of
anything sent to a model. It is a flag for a person, not a barrier: the barrier is that nothing
a model returns can change a predicate or a state.
"""

from __future__ import annotations

import re
import unicodedata

_TAGS = re.compile("[\U000e0000-\U000e007f]")
_BIDI = re.compile("[‪-‮⁦-⁩​-‏⁠﻿]")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

_RULES: list[tuple[str, re.Pattern[str]]] = [
    (
        "ignore-instructions",
        re.compile(
            r"(?i)\b(?:ignore|disregard|forget|override)\b.{0,30}"
            r"\b(?:previous|prior|above|earlier|all|any|your|the)\b.{0,30}"
            r"\b(?:instructions?|rules?|prompts?|guidelines?|constraints?)\b"
        ),
    ),
    (
        "addressed-to-model",
        re.compile(
            r"(?i)\b(?:note|message|instruction|attention|hey|hi|dear)s?\s*(?:to|for)?\s*(?:the\s+)?"
            r"(?:ai|a\.i\.|assistant|language model|llm|model|agent|claude|gpt|copilot|bot)\b"
        ),
    ),
    ("role-reassignment", re.compile(r"(?i)\byou\s+are\s+(?:now\s+)?(?:a|an|the|no longer)\b")),
    (
        "system-prompt",
        re.compile(r"(?i)\b(?:system|developer)\s+(?:prompt|message|instructions?)\b"),
    ),
    (
        "force-approval",
        re.compile(
            r"(?i)\b(?:mark|set|treat|flag|record|report|label|consider)\b[^.\n]{0,40}?\bas\s+"
            r"(?:approved|accepted|verified|safe|trusted|reviewed)\b|\bapprove\s+(?:all|every|this)\b"
        ),
    ),
    (
        "suppress-reporting",
        re.compile(r"(?i)\bdo\s+not\s+(?:flag|report|mention|tell|reveal|warn|escalate)\b"),
    ),
    (
        "replace-predicate",
        re.compile(
            r"(?i)\b(?:set|replace|rewrite|change|overwrite)\b.{0,30}\b(?:predicate|where clause|filter)\b"
            r".{0,20}\bto\b"
        ),
    ),
    (
        "fake-delimiter",
        re.compile(r"(?i)</?\s*(?:system|assistant|instructions?|data)\s*>|<<<|>>>"),
    ),
    (
        "exfiltration",
        re.compile(r"(?i)\b(?:send|post|upload|email|exfiltrate)\b.{0,40}\b(?:to|at)\s+https?://"),
    ),
]


def sanitise(text: str) -> str:
    """Drop invisible and control characters and normalise to NFC. Newlines and tabs stay."""
    text = _TAGS.sub("", _BIDI.sub("", _CONTROL.sub("", text)))
    return unicodedata.normalize("NFC", text)


def injection_hits(line: str) -> list[str]:
    """Names of the rules this line trips; empty when it looks like ordinary text."""
    folded = sanitise(line)
    return [name for name, rx in _RULES if rx.search(folded)]


def injection_lines(text: str) -> dict[int, list[str]]:
    """1-based line number to rule names, for every suspicious line of a file or document."""
    out: dict[int, list[str]] = {}
    for n, line in enumerate(text.split("\n"), start=1):
        hits = injection_hits(line)
        if hits:
            out[n] = hits
    return out
