"""Spreadsheet formula neutralising for CSV exports.

A cell that a spreadsheet would read as a formula can run code or leak data on the analyst's
machine. A cell is dangerous when its first visible character is one of = + - @, or when it
starts with a tab or carriage return. "Visible" skips white space of every kind, including the
look-alikes (no-break space, em space, ideographic space) and zero-width and byte-order-mark
characters, because spreadsheets and some importers skip them too. A full-width look-alike of
the four characters counts as the character itself.
"""

from __future__ import annotations

import csv
import io
import unicodedata
from collections.abc import Iterable, Sequence
from typing import Any

_TRIGGERS = frozenset("=+-@")


def _skippable(ch: str) -> bool:
    return ch.isspace() or unicodedata.category(ch) in {"Zs", "Zl", "Zp", "Cf"}


def neutralise(value: Any) -> str:
    """The cell text for `value`, with a single quote in front when it could be a formula."""
    if value is None:
        return ""
    if isinstance(value, bool | int | float):
        return str(value)  # a number cannot carry a payload
    text = str(value)
    if text.startswith(("\t", "\r")):
        return "'" + text
    for ch in text:
        if _skippable(ch):
            continue
        if unicodedata.normalize("NFKC", ch) in _TRIGGERS:
            return "'" + text
        break
    return text


def to_csv(columns: Sequence[str], rows: Iterable[dict[str, Any]]) -> str:
    """Every field quoted, headers and cells both neutralised."""
    buf = io.StringIO()
    w = csv.writer(buf, quoting=csv.QUOTE_ALL)
    w.writerow([neutralise(c) for c in columns])
    for r in rows:
        w.writerow([neutralise(r.get(c)) for c in columns])
    return buf.getvalue()
