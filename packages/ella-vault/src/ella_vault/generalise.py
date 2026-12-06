"""Generalisation options for values that are kept but made less exact.

All of it is configurable per field class and tier in `policy.py`. Nothing here is random per
call: banding is a pure function and the date shift is one fixed offset per case, so intervals
between dates in a case are preserved (a structuring pattern still looks like one).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from .crypto import hmac_tag

DEFAULT_EDGES = (
    0, 100, 500, 1_000, 2_500, 5_000, 10_000, 25_000, 50_000, 100_000, 250_000, 500_000, 1_000_000,
)  # fmt: skip


@dataclass(frozen=True)
class AmountBands:
    """Bands with fixed edges. Edges that sit just under a reporting threshold can be added
    by the deployment so that "just under 10,000" stays visible after banding."""

    edges: tuple[float, ...] = DEFAULT_EDGES

    def band(self, value: float) -> str:
        sign = "-" if value < 0 else ""
        v = abs(value)
        lo = self.edges[0]
        for e in self.edges[1:]:
            if v < e:
                return f"{sign}{lo:g}-{e:g}"
            lo = e
        return f"{sign}>={self.edges[-1]:g}"


def age_band(dob_iso: str, as_of: date, width: int = 5) -> str | None:
    try:
        d = date.fromisoformat(dob_iso[:10])
    except ValueError:
        return None
    age = as_of.year - d.year - ((as_of.month, as_of.day) < (d.month, d.day))
    if age < 0 or age > 120:
        return None
    lo = (age // width) * width
    return f"{lo}-{lo + width - 1}"


def case_shift_days(lookup_key: bytes, max_days: int) -> int:
    """One offset per case in [-max_days, +max_days], derived from the case's own key."""
    if max_days <= 0:
        return 0
    n = int.from_bytes(hmac_tag(lookup_key, "date-shift")[:4], "big")
    return n % (2 * max_days + 1) - max_days


def shift_date(iso: str, days: int) -> str | None:
    try:
        return (date.fromisoformat(iso[:10]) + timedelta(days=days)).isoformat() + iso[10:]
    except ValueError:
        return None
