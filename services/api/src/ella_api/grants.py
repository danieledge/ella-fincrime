"""Masked display of detected write grants.

A grant arrives as the connector wrote it, usually "VERB on schema.object". The object name can
say a lot about a firm's estate, so the default view keeps the privilege word and the shape of
the name and hides most of its letters. The unmasked list is still sent to administrators,
because an acknowledgement has to name exactly what was found; the screen decides what to show.
"""

from __future__ import annotations

import re
from typing import Any


def _mask_part(part: str) -> str:
    if len(part) <= 2:
        return part[:1] + "*" * (len(part) - 1)
    keep = 2 if len(part) > 5 else 1
    return part[:keep] + "*" * (len(part) - keep)


def mask_object(name: str) -> str:
    return ".".join(_mask_part(p) for p in name.split("."))


def split_grant(grant: str) -> tuple[str, str]:
    """('INSERT', 'dbo.customers') from 'INSERT on dbo.customers'. No object gives ''."""
    parts = re.split(r"\s+on\s+", grant.strip(), maxsplit=1, flags=re.IGNORECASE)
    return (parts[0].strip(), parts[1].strip()) if len(parts) == 2 else (grant.strip(), "")


def masked_grants(grants: tuple[str, ...] | list[str]) -> list[dict[str, Any]]:
    out = []
    for g in grants:
        verb, obj = split_grant(g)
        out.append({"privilege": verb, "object": mask_object(obj) if obj else ""})
    return out
