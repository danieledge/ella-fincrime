"""Citation-style check for narrative text: every number must trace to a handle summary.

Numbers that are part of a token (PERSON_12), a handle id, a date, a version marker or a segment
code are not figures. Anything else numeric must equal, to the precision written, a value in
some handle's summary, a share computed from one, or a number the user typed.
"""

from __future__ import annotations

import re
from typing import Any

_STRIP = re.compile(
    r"\b(?:PERSON|ACCT|MERCHANT|NAME|CUST|CPTY|ORG)_\d+\b"
    r"|\bh_[0-9a-z]{4,32}\b|\bvs_[0-9A-Za-z]+\b|\bEV-[0-9A-Za-z]+\b"
    r"|\b\d{4}-\d{2}(?:-\d{2})?\b|\bv\d+\b|\b[A-Z]{1,3}\d+\b|\b[A-Z]+-\d+\b"
)
_NUM = re.compile(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)(%?)")


def _numbers(text: str) -> list[tuple[float, int, bool]]:
    out = []
    for m in _NUM.finditer(_STRIP.sub(" ", text)):
        raw = m.group(1).replace(",", "")
        dec = len(raw.split(".")[1]) if "." in raw else 0
        out.append((float(raw), dec, bool(m.group(2))))
    return out


def allowed_numbers(summaries: list[dict[str, Any]], extra_text: str = "") -> dict[float, str]:
    """value -> handle that supports it ('' for a number from the question)."""
    allowed: dict[float, str] = {}

    def add(v: Any, handle: str) -> None:
        if isinstance(v, bool) or not isinstance(v, int | float):
            return
        allowed.setdefault(float(v), handle)

    for s in summaries:
        h = s["handle"]
        sm = s["summary"]
        total = sm.get("row_count", 0)
        add(total, h)
        for st in sm.get("stats", {}).values():
            for k in ("min", "max", "sum", "n"):
                add(st.get(k), h)
            if isinstance(st.get("sum"), int | float) and isinstance(st.get("n"), int) and st["n"]:
                add(round(st["sum"] / st["n"], 2), h)
        for tally in sm.get("categories", {}).values():
            for v in tally.values():
                add(v, h)
                if total and isinstance(v, int):
                    add(round(100 * v / total, 1), h)
                    add(round(100 * v / total, 0), h)
        for row in sm.get("sample", []):
            for v in row.values():
                add(v, h)
        for v in s.get("extra_numbers", []):
            add(v, h)
    for v, _, _ in _numbers(extra_text):
        allowed.setdefault(v, "")
    return allowed


def check_numbers(text: str, allowed: dict[float, str]) -> tuple[list[str], list[dict[str, Any]]]:
    """Return (problems, figures). Figures list each number with the handle that backs it."""
    problems: list[str] = []
    figures: list[dict[str, Any]] = []
    for value, dec, pct in _numbers(text):
        tol = 0.5 * 10 ** (-dec) + 1e-9
        hit = next((a for a in allowed if abs(a - value) <= tol), None)
        shown = f"{value:g}{'%' if pct else ''}"
        if hit is None:
            problems.append(f"the figure {shown} does not appear in any result summary")
        else:
            figures.append({"value": value, "handle": allowed[hit]})
    return problems, figures
