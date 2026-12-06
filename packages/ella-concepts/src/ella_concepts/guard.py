"""The assumption guard: results that rest on an unapproved definition cannot leave exploration."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol


class AssumptionRefused(Exception):
    """An input rests on an assumption, a personal concept or a draft. It cannot support this use."""


class HasBasis(Protocol):
    @property
    def assumption(self) -> bool: ...


def refuse_assumptions(items: Iterable[HasBasis], *, use: str) -> None:
    bad = [i for i in items if i.assumption]
    if bad:
        raise AssumptionRefused(
            f"this result rests on an unapproved definition and cannot be used for {use}; "
            "request approval of the concept or use the approved one"
        )
