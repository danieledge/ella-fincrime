"""Code-list discovery and matching of source codes to canonical values.

A field with few distinct values is a code list. Its values come with frequencies, but only
for fields classed non-personal, and a value is shown only if it occurs at least
`top_k_min_freq` times (rare values can single out a client). Values are matched, in order,
to a standard list (ISO 3166, ISO 4217) and to the canonical enumeration of the attribute the
field was mapped to. What does not match is listed as unmapped, with its share of rows, and
stays an open item: nothing guesses a code.
"""

from __future__ import annotations

import re
from collections import Counter

from ella_vault import Tokeniser

from .canonical import ISO_COUNTRIES, ISO_CURRENCIES, Attr
from .classify import SHOW_VALUES
from .model import CodeList, CodeValue, ColumnProfile, PiiFinding, SamplingLimits
from .text import has_token

_IDENTIFYING = ("branch", "officer", "manager", "agent", "user", "operator", "analyst", "owner")
_NORM = re.compile(r"[\s_\-]+")


def norm(v: str) -> str:
    return _NORM.sub(" ", v.strip().lower())


def is_code_like(prof: ColumnProfile, limits: SamplingLimits) -> bool:
    if prof.inferred not in {"string", "int", "bool"} or prof.distinct < 1:
        return False
    live = prof.n * (1 - prof.null_rate)
    if prof.distinct > limits.code_list_max_distinct or live < 8:
        return False
    return prof.distinct <= 50 or prof.distinct <= 0.05 * live


def enum_match(attr: Attr, counts: Counter[str]) -> tuple[dict[str, str], list[str], float]:
    """(source value -> canonical value, unmapped values, share of rows matched).

    ISO lists and enumerations only. A one-letter or numeric code is matched only when the
    attribute's vocabulary spells it out, so a bare 1 or 2 stays unmapped.
    """
    total = sum(counts.values()) or 1
    mapping: dict[str, str] = {}
    unmapped: list[str] = []
    matched = 0
    lookup = {norm(s): canon for canon, syns in attr.enum.items() for s in syns}
    for value, n in counts.most_common():
        v = value.strip()
        if (attr.value_kind == "iso_country" and v.upper() in ISO_COUNTRIES) or (
            attr.value_kind == "iso_currency" and v.upper() in ISO_CURRENCIES
        ):
            mapping[value] = v.upper()
        elif attr.enum and norm(value) in lookup:
            mapping[value] = lookup[norm(value)]
        else:
            unmapped.append(value)
            continue
        matched += n
    return mapping, unmapped, matched / total


def build_code_list(
    obj: str,
    path: str,
    prof: ColumnProfile,
    counts: Counter[str],
    pii: PiiFinding,
    attr: Attr | None,
    limits: SamplingLimits,
    tokeniser: Tokeniser | None,
) -> CodeList:
    total = sum(counts.values()) or 1
    standard = attr.value_kind if attr else ""
    unmapped: list[str] = []
    mapping: dict[str, str] = {}
    unmapped_share = 0.0
    if attr is not None and (attr.enum or attr.value_kind.startswith("iso_")):
        mapping, unmapped, matched = enum_match(attr, counts)
        unmapped_share = round(1 - matched, 4)
    may_show = pii.data_class in SHOW_VALUES
    identifying = has_token(path, _IDENTIFYING)
    values: list[CodeValue] = []
    hidden = 0
    if may_show:
        for v, n in counts.most_common():
            if n < limits.top_k_min_freq:
                hidden += 1
                continue
            shown = tokeniser.token("CODE", v) if (identifying and tokeniser) else v
            values.append(
                CodeValue(
                    value=shown, count=n, share=round(n / total, 4), canonical=mapping.get(v),
                    basis=("iso" if standard.startswith("iso_") else "enum") if v in mapping else "none",
                )
            )  # fmt: skip
    note = ""
    if not may_show:
        note = f"values withheld: field class is {pii.data_class}"
    elif identifying and tokeniser is None:
        note = "values withheld: the field name suggests staff or branch codes"
        values = []
    elif hidden:
        note = f"{hidden} rare values hidden (fewer than {limits.top_k_min_freq} rows each)"
    shown_unmapped = (
        [u for u in unmapped if counts[u] >= limits.top_k_min_freq]
        if may_show and not identifying
        else []
    )
    return CodeList(
        object=obj, field=path, distinct=prof.distinct, values=values, standard=standard,
        unmapped=shown_unmapped, unmapped_share=unmapped_share, shown=bool(values), note=note,
    )  # fmt: skip


def code_map_for(attr: Attr, counts: Counter[str]) -> tuple[dict[str, str], list[str], float]:
    """The transform's code map: every matched value, or nothing when all already agree.

    Unmapped values are not in the map; they pass through unchanged and stay an open item.
    """
    mapping, unmapped, share = enum_match(attr, counts)
    differs = any(k != v for k, v in mapping.items())
    return (mapping if differs else {}), unmapped, share
