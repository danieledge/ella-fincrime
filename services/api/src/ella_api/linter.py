"""Checks on a narrative draft before it is copied or downloaded.

THIS IS A STUB. The design (docs/ui-ux.md 7.13) calls for a tipping-off linter that scans for
wording that could alert a subject that a report is being considered. That linter does not
exist in the backend yet. What is here is a short fixed phrase list and a citation count, so
the screen has a place to show checks. It will miss wording that is not on the list. It never
blocks an export, and its result says it is a stub so nobody reads a clean pass as clearance.
"""

from __future__ import annotations

import re
from typing import Any

# Phrases that talk about the reporting process in a way that must not reach a customer.
# Not a policy. A firm's compliance team owns the real list.
PHRASES = (
    "suspicious activity report",
    "sar filed",
    "sar will be filed",
    "we have reported",
    "has been reported to",
    "reported to the authorities",
    "reported to the nca",
    "law enforcement is investigating",
    "under investigation by",
    "do not tell",
    "tipping off",
    "your account is being monitored",
)
_PHRASE_RE = re.compile("|".join(re.escape(p) for p in PHRASES), re.IGNORECASE)


def lint(human_text: str, *, cited: int, total: int) -> list[dict[str, Any]]:
    """`human_text` is what people typed. `cited` of `total` items carry an evidence reference."""
    checks: list[dict[str, Any]] = []
    found = sorted({m.group(0).lower() for m in _PHRASE_RE.finditer(human_text)})
    if found:
        checks.append({
            "id": "tipping-off-phrases", "status": "warn",
            "text": "Wording to check before this goes anywhere near a customer: "
            + ", ".join(f'"{f}"' for f in found) + ". This draft is internal.",
        })  # fmt: skip
    else:
        checks.append({
            "id": "tipping-off-phrases", "status": "ok",
            "text": "None of the phrases on the short stub list were found. This is not a "
            "tipping-off review.",
        })  # fmt: skip
    checks.append(
        {
            "id": "citations",
            "status": "ok" if cited == total else "warn",
            "text": f"{cited} of {total} items carry an evidence reference.",
        }
    )
    return checks
