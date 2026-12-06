"""Deterministic column profiler over a bounded sample.

The profile holds statistics, format masks and a salted hash sketch of the values. It does not
hold the values. Value lists for code columns are added later, only for fields that were
classed as non-personal (`apply_code_display`).
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

from .canonical import ISO_COUNTRIES, ISO_CURRENCIES
from .model import ColumnProfile
from .sampling import Row
from .text import mask

SKETCH_K = 128
_SENTINELS = frozenset(
    {"n/a", "na", "null", "none", "nil", "-", "--", "unknown", "?", "0000-00-00", "9999-12-31",
     "1900-01-01", "1970-01-01", "00000000", "xxx"}
)  # fmt: skip
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATETIME = re.compile(
    r"^\d{4}-\d{2}-\d{2}([T ])\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?$"
)
_NUMERIC = re.compile(r"^[+-]?\d+(\.\d+)?$")
_HEXISH = re.compile(r"^[0-9a-fA-F]{24,128}$")
_MASKCHARS = re.compile(r"^[*xX#.\-]{3,}$")
EPOCH_S = (946_684_800, 4_102_444_800)  # 2000-01-01 to 2100-01-01
EPOCH_MS = (EPOCH_S[0] * 1000, EPOCH_S[1] * 1000)


def round_sig(x: float, digits: int = 3) -> float:
    if x == 0 or not math.isfinite(x):
        return float(x)
    return round(x, digits - 1 - math.floor(math.log10(abs(x))))


def iban_ok(s: str) -> bool:
    c = re.sub(r"[ \-]", "", s).upper()
    if not 15 <= len(c) <= 34 or not c[:2].isalpha() or not c[2:4].isdigit():
        return False
    try:
        n = int("".join(str(int(ch, 36)) for ch in c[4:] + c[:4]))
    except ValueError:
        return False
    return n % 97 == 1


def luhn_ok(s: str) -> bool:
    d = re.sub(r"[ \-]", "", s)
    if not d.isdigit() or not 13 <= len(d) <= 19:
        return False
    total = 0
    for i, ch in enumerate(reversed(d)):
        v = int(ch)
        if i % 2:
            v = v * 2 - 9 if v * 2 > 9 else v * 2
        total += v
    return total % 10 == 0


def value_hash(value: Any, salt: bytes) -> int:
    h = hashlib.blake2b(str(value).encode("utf-8"), digest_size=8, key=salt[:64] or b"ella")
    return int.from_bytes(h.digest(), "big")


@dataclass
class ColumnData:
    """In-memory working data for one column. Never stored."""

    values: list[Any] = field(default_factory=list)  # non-null scalars
    counts: Counter[str] = field(default_factory=Counter)
    numbers: list[float] = field(default_factory=list)


def explode(rows: list[Row], path: str) -> tuple[list[Any], int, int]:
    """(scalar values incl. None, array length max, row count). Lists are exploded."""
    vals: list[Any] = []
    amax = 0
    for r in rows:
        v = r.get(path)
        if isinstance(v, list):
            amax = max(amax, len(v))
            vals.extend(v if v else [None])
        else:
            vals.append(v)
    return vals, amax, len(rows)


def _is_num(v: Any) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool)


def _parse_dt(s: str) -> datetime | None:
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def profile_column(
    path: str,
    declared_type: str,
    rows: list[Row],
    *,
    salt: bytes = b"ella",
    as_of: date | None = None,
) -> tuple[ColumnProfile, ColumnData]:
    raw, array_max, n = explode(rows, path)
    total = len(raw)
    nulls = sum(1 for v in raw if v is None)
    present = [v for v in raw if v is not None]
    strs = [v for v in present if isinstance(v, str)]
    empties = sum(1 for v in strs if not v.strip())
    sentinels = sum(1 for v in strs if v.strip().lower() in _SENTINELS)
    data = ColumnData()
    data.values = [v for v in present if not (isinstance(v, str) and not v.strip())]
    flags: list[str] = []
    live = data.values
    prof: dict[str, Any] = {
        "path": path, "declared_type": declared_type, "n": n,
        "null_rate": round(nulls / total, 4) if total else 1.0,
        "empty_rate": round(empties / total, 4) if total else 0.0,
        "sentinel_rate": round(sentinels / total, 4) if total else 0.0,
    }  # fmt: skip
    if array_max:
        prof["array_len_max"] = array_max
    if not live:
        prof.update(inferred="empty", distinct=0, uniqueness=0.0)
        if nulls == total and total:
            flags.append("all null: unpopulated, or hidden from this credential")
            prof["possibly_masked"] = True
        return ColumnProfile(**prof, flags=flags), data

    data.counts = Counter(str(v) for v in live)
    distinct = len(data.counts)
    prof["distinct"] = distinct
    prof["uniqueness"] = round(distinct / len(live), 4)
    prof["constant"] = distinct == 1 and len(live) > 1
    prof["sketch"] = sorted({value_hash(v, salt) for v in data.counts})[:SKETCH_K]

    if all(isinstance(v, bool) for v in live):
        prof["inferred"] = "bool"
    elif all(_is_num(v) for v in live):
        _numeric(prof, live, data, flags)
    elif all(isinstance(v, str) for v in live):
        _stringy(prof, [str(v) for v in live], data, flags, as_of)
    else:
        prof["inferred"] = "string"
        flags.append("mixed value types in the sample")
    if prof.get("inferred") == "string":
        _string_stats(prof, [str(v) for v in live])
    if total and (nulls / total) < 0.5:
        _masked(prof, [str(v) for v in live], flags)
    return ColumnProfile(**prof, flags=flags), data


def _numeric(prof: dict[str, Any], live: list[Any], data: ColumnData, flags: list[str]) -> None:
    nums = [float(v) for v in live]
    data.numbers = nums
    srt = sorted(nums)
    ints = all(float(v).is_integer() for v in nums)
    prof["inferred"] = "int" if all(isinstance(v, int) for v in live) else "float"
    prof["min"], prof["max"] = round_sig(srt[0]), round_sig(srt[-1])

    def q(p: float) -> float:
        return float(srt[min(len(srt) - 1, int(p * (len(srt) - 1) + 0.5))])

    prof["quantiles"] = {
        "p25": round_sig(q(0.25)),
        "p50": round_sig(q(0.5)),
        "p75": round_sig(q(0.75)),
    }
    prof["integer_only"] = ints
    dec = 0
    for v in live[:200]:
        s = repr(float(v))
        if "." in s and not s.endswith(".0"):
            dec = max(dec, min(6, len(s.split(".")[1].rstrip("0"))))
    prof["decimals"] = dec
    prof["negative_rate"] = round(sum(1 for v in nums if v < 0) / len(nums), 4)
    prof["round_rate"] = round(
        sum(1 for v in nums if v == int(v) and int(v) % 100 == 0) / len(nums), 4
    )
    if ints and all(EPOCH_S[0] <= v < EPOCH_S[1] for v in nums):
        flags.append("epoch_s_like")
    elif ints and all(EPOCH_MS[0] <= v < EPOCH_MS[1] for v in nums):
        flags.append("epoch_ms_like")


def _stringy(
    prof: dict[str, Any], strs: list[str], data: ColumnData, flags: list[str], as_of: date | None
) -> None:
    n = len(strs)
    if sum(1 for s in strs if _DATE.match(s)) / n >= 0.95:
        prof["inferred"] = "date"
        _dates(prof, strs, as_of, date_only=True)
    elif sum(1 for s in strs if _DATETIME.match(s)) / n >= 0.95:
        prof["inferred"] = "datetime"
        _dates(prof, strs, as_of, date_only=False)
    elif sum(1 for s in strs if _NUMERIC.match(s.strip())) / n >= 0.95:
        prof["inferred"] = "numeric_string"
        nums = [float(s) for s in strs if _NUMERIC.match(s.strip())]
        data.numbers = nums
        srt = sorted(nums)
        prof["min"], prof["max"] = round_sig(srt[0]), round_sig(srt[-1])
        prof["integer_only"] = all(x.is_integer() for x in nums)
        flags.append("numbers stored as text")
    elif sum(1 for s in strs if s.lstrip().startswith(("{", "["))) / n >= 0.95:
        prof["inferred"] = "json"
    else:
        prof["inferred"] = "string"


def _dates(prof: dict[str, Any], strs: list[str], as_of: date | None, *, date_only: bool) -> None:
    parsed = [(s, _parse_dt(s) if not date_only else _parse_dt(s + "T00:00:00")) for s in strs]
    ok = [(s, d) for s, d in parsed if d is not None]
    prof["date_parse_rate"] = round(len(ok) / len(strs), 4)
    if not ok:
        return
    iso = sorted(s[:10] for s, _ in ok)
    prof["min"], prof["max"] = iso[0], iso[-1]
    if not date_only:
        prof["has_offset_rate"] = round(
            sum(1 for s in strs if re.search(r"(Z|[+-]\d{2}:?\d{2})$", s)) / len(strs), 4
        )
        prof["midnight_rate"] = round(
            sum(1 for s, _ in ok if re.search(r"[T ]00:00(:00(\.0+)?)?(Z|[+-]\d{2}:?\d{2})?$", s))
            / len(ok),
            4,
        )
        sep = Counter(s[10] for s in strs if len(s) > 10)
        prof["datetime_separator"] = sep.most_common(1)[0][0] if sep else None
    ref = as_of or datetime.now(UTC).date()
    prof["future_rate"] = round(sum(1 for s, _ in ok if s[:10] > ref.isoformat()) / len(ok), 4)


def _string_stats(prof: dict[str, Any], strs: list[str]) -> None:
    lens = [len(s) for s in strs]
    prof["length_min"], prof["length_max"] = min(lens), max(lens)
    prof["masks"] = Counter(mask(s) for s in strs).most_common(5)
    n = len(strs)
    stripped = [s.strip() for s in strs]
    up = [s.upper() for s in stripped]
    prof["alpha2_rate"] = round(sum(1 for s in stripped if len(s) == 2 and s.isalpha()) / n, 4)
    prof["alpha3_rate"] = round(sum(1 for s in stripped if len(s) == 3 and s.isalpha()) / n, 4)
    prof["iso_country_rate"] = round(sum(1 for s in up if s in ISO_COUNTRIES) / n, 4)
    prof["iso_currency_rate"] = round(sum(1 for s in up if s in ISO_CURRENCIES) / n, 4)
    prof["iban_valid_rate"] = round(sum(1 for s in stripped if iban_ok(s)) / n, 4)
    prof["luhn_valid_rate"] = round(sum(1 for s in stripped if luhn_ok(s)) / n, 4)


def _masked(prof: dict[str, Any], strs: list[str], flags: list[str]) -> None:
    n = len(strs)
    if sum(1 for s in strs if _MASKCHARS.match(s)) / n >= 0.9:
        prof["possibly_masked"] = True
        flags.append("values look masked (only mask characters)")
    elif (
        prof.get("uniqueness", 0) > 0.98
        and sum(1 for s in strs if _HEXISH.match(s)) / n >= 0.95
        and not any(c in "".join(strs[:5]) for c in "-_ ")
    ):
        prof["possibly_masked"] = True
        flags.append("uniform hex strings: a hash, or a field-masked value")


def apply_personal_bucketing(prof: ColumnProfile, data_class: str) -> ColumnProfile:
    """Date of birth and other personal dates are reported by year only."""
    if data_class in {"date_of_birth"} and isinstance(prof.min, str):
        return prof.model_copy(
            update={"min": str(prof.min)[:4], "max": str(prof.max)[:4], "quantiles": {}}
        )
    return prof


def hour_histogram(strs: list[str]) -> dict[int, int]:
    out: Counter[int] = Counter()
    for s in strs:
        m = re.search(r"[T ](\d{2}):", s)
        if m:
            out[int(m.group(1))] += 1
    return dict(out)
