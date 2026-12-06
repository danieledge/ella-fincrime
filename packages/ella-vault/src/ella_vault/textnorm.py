"""Text folding that keeps a map back to the original offsets.

Matching has to survive case, accents, zero-width characters, odd spacing and a few
look-alike letters, and replacement has to land on the original string. `fold` returns the
folded text and, for each folded character, the index of the original character it came from.
"""

from __future__ import annotations

import re
import unicodedata

# Common Cyrillic and Greek look-alikes of Latin letters. Not complete; it covers the cheap
# substitutions an attacker or a messy OCR layer produces.
_HOMOGLYPH = {
    ord(chr(int(k, 16))): v
    for k, v in (
        p.split(":")
        for p in [
            "0430:a",
            "0435:e",
            "043e:o",
            "0440:p",
            "0441:c",
            "0445:x",
            "0443:y",
            "0456:i",
            "0458:j",
            "0455:s",
            "0501:d",
            "04bb:h",
            "0578:n",
            "03bd:v",
            "03bf:o",
            "03c1:p",
            "03b1:a",
            "03b5:e",
            "03b9:i",
            "03ba:k",
            "03c4:t",
            "03c5:u",
            "03c7:x",
            "00df:ss",
        ]
    )
}
_WORD = re.compile(r"[a-z0-9]+")


def _is_invisible(ch: str) -> bool:
    cat = unicodedata.category(ch)
    return cat in ("Cf", "Mn", "Me") or ch in "­​‌‍⁠﻿"


def fold(text: str) -> tuple[str, list[int]]:
    """Lower-case, strip accents and invisible characters, map look-alikes to Latin letters.

    Every character that is not a letter or digit becomes one space, runs of spaces collapse.
    Returns (folded, origin) where origin[i] is the index in `text` of folded character i.
    """
    out: list[str] = []
    origin: list[int] = []
    for i, ch in enumerate(text):
        decomposed = unicodedata.normalize("NFKD", ch)
        for d in decomposed:
            if _is_invisible(d):
                continue
            d = d.translate(_HOMOGLYPH).casefold()
            for c in d:
                if c.isalnum():
                    out.append(c)
                    origin.append(i)
                elif not out or out[-1] != " ":
                    out.append(" ")
                    origin.append(i)
    return "".join(out), origin


def words(folded: str) -> list[tuple[str, int, int]]:
    """(word, start, end) over folded text."""
    return [(m.group(0), m.start(), m.end()) for m in _WORD.finditer(folded)]


def compact(text: str) -> tuple[str, list[int]]:
    """Letters and digits only, folded, with a map to original offsets."""
    f, origin = fold(text)
    out: list[str] = []
    o2: list[int] = []
    for c, o in zip(f, origin, strict=True):
        if c != " ":
            out.append(c)
            o2.append(o)
    return "".join(out), o2


def fold_value(value: str) -> str:
    """Canonical form used for lookup tags: folded, single-spaced, trimmed."""
    return fold(value)[0].strip()


def strip_invisible(text: str) -> tuple[str, list[int]]:
    """Remove zero-width and format characters only, keeping case. Map back to the original."""
    out: list[str] = []
    origin: list[int] = []
    for i, ch in enumerate(text):
        if unicodedata.category(ch) == "Cf" or ch == "­":
            continue
        out.append(ch)
        origin.append(i)
    return "".join(out), origin
