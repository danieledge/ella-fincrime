"""Candidate generation and scoring: which canonical attribute is a source field?

For one source field and one canonical attribute the score combines independent evidence:
name similarity (with abbreviation expansion and synonyms), value patterns (ISO lists, code
vocabulary, uniqueness, parse rates), structure (keys, join containment) and siblings (an
amount next to a currency). Evidence is combined as a noisy-or, so one strong signal is not
enough for a high score and two weak ones add up. A type mismatch caps the score, and a
look-alike name ("load time", "base amount") cuts it.

The raw score is not what the reviewer sees. `calibration.py` maps it to a confidence that was
fitted on held-out synthetic schemas.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from .canonical import CATALOGUE, ISO_CURRENCIES, Attr
from .codes import enum_match, is_code_like
from .model import (
    ColumnProfile,
    Evidence,
    JoinCandidate,
    PiiFinding,
    SamplingLimits,
    Transform,
)
from .profile import ColumnData
from .text import has_token, name_similarity, tokens

W_NAME, W_VALUE, W_STRUCT, W_SIB = 0.85, 0.80, 0.50, 0.30
MIN_CANDIDATE = 0.30  # below this a column is left unmapped
MINOR_WORDS = ("minor", "cents", "cent", "pence", "penny", "subunit")
# When the only support for a mapping is that the name resembles the attribute, the confidence
# is capped below the bulk-accept floor: a name is the cheapest evidence to fake by accident.
NAME_ONLY_CEILING = 0.84
VALUE_CORROBORATES = 0.6  # a value fit at or above this counts as evidence beyond the name


@dataclass
class Col:
    obj: str
    path: str
    prof: ColumnProfile
    data: ColumnData
    pii: PiiFinding
    foreign: str = ""  # entity whose copy the field's group looks like (scope.py), else ""


@dataclass
class ObjCtx:
    name: str
    cols: dict[str, Col]
    declared_key: str | None = None
    key_fields: list[str] = field(default_factory=list)  # unique candidates, best first
    joins: list[JoinCandidate] = field(default_factory=list)  # joins where this object is child
    entity_of: Callable[[str], str | None] = lambda _: None  # object name -> entity guess
    key_of: Callable[[str], str | None] = lambda _: None  # object name -> its best key field
    limits: SamplingLimits = field(default_factory=SamplingLimits)

    @property
    def currency_cols(self) -> list[str]:
        return [
            p for p, c in self.cols.items()
            if (c.prof.iso_currency_rate or 0) >= 0.8 and c.prof.distinct <= 40
        ]  # fmt: skip


@dataclass
class Scored:
    attr: Attr
    raw: float
    parts: dict[str, float]
    evidence: list[Evidence] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)


def _type_fit(col: Col, attr: Attr) -> tuple[float, str]:
    p = col.prof
    inf = p.inferred
    if inf == "empty":
        return 0.0, "no values in the sample"
    epoch = any(f in p.flags for f in ("epoch_s_like", "epoch_ms_like"))
    numeric = inf in {"int", "float", "numeric_string"}
    t = attr.type
    if t == "id":
        fit = 1.0 if inf in {"string", "int", "numeric_string"} else 0.15
    elif t == "string":
        fit = 1.0 if inf == "string" else 0.1
    elif t == "code":
        fit = {"string": 1.0, "int": 0.8, "bool": 0.7, "numeric_string": 0.6}.get(inf, 0.12)
    elif t in {"number", "amount"}:
        fit = 1.0 if numeric else 0.15
    elif t in {"date", "datetime"}:
        fit = 1.0 if inf in {"date", "datetime"} else (0.85 if epoch else 0.08)
    elif t == "text":
        fit = (
            1.0
            if inf == "string" and (p.length_max or 0) >= 20
            else (0.5 if inf == "string" else 0.1)
        )
    else:
        fit = 0.5
    return fit, f"{inf} values against a {t} attribute"


def _value_fit(col: Col, attr: Attr, obj: ObjCtx) -> tuple[float | None, str, list[str]]:
    """(0..1 or None when values say nothing about this attribute, text, flags)."""
    p = col.prof
    flags: list[str] = []
    if attr.value_kind == "iso_country":
        if p.distinct > 250 or p.inferred != "string":
            return 0.0, "not a short code list", flags
        v = max(p.iso_country_rate or 0.0, 0.8 * (p.alpha2_rate or 0.0))
        return v, f"{(p.iso_country_rate or 0) * 100:.0f}% of values are ISO 3166 codes", flags
    if attr.value_kind == "iso_currency":
        if p.distinct > 60 or p.inferred != "string":
            return 0.0, "not a short code list", flags
        v = max(p.iso_currency_rate or 0.0, 0.7 * (p.alpha3_rate or 0.0))
        return v, f"{(p.iso_currency_rate or 0) * 100:.0f}% of values are ISO 4217 codes", flags
    if attr.value_kind == "enum":
        if not is_code_like(p, obj.limits):
            return 0.0, "not a short code list", flags
        _, unmapped, share = enum_match(attr, col.data.counts)
        if share >= 0.99:
            return 1.0, "every value is a known spelling of the expected codes", flags
        if share >= 0.5:
            flags.append(f"unmapped codes: {len(unmapped)}")
            return 0.5 + 0.4 * share, f"{share * 100:.0f}% of rows hold expected codes", flags
        return 0.0, "values do not match the expected codes", flags
    if attr.type == "id":
        if attr.key:
            uniq = p.uniqueness if p.null_rate == 0 else p.uniqueness * 0.7
            if uniq >= 0.999:
                return 1.0, "unique, never null: a key", flags
            return uniq * 0.4, f"{uniq * 100:.0f}% unique, so not a key", flags
        if attr.ref:
            ent, _, _ = attr.ref.partition(".")
            for j in obj.joins:
                if j.child_field == col.path and obj.entity_of(j.parent_object) == ent:
                    return (
                        min(1.0, j.containment),
                        (
                            f"{j.containment * 100:.0f}% of values exist in {j.parent_object}.{j.parent_field}"
                        ),
                        flags,
                    )
            if p.uniqueness >= 0.999:
                return 0.1, "unique: more likely a key than a reference", flags
            return 0.35, "repeating identifier, no parent found", flags
        # a repeating identifier of another party (counterparty)
        if p.uniqueness >= 0.999:
            return 0.1, "unique: more likely a key", flags
        if p.inferred in {"string", "int", "numeric_string"} and p.uniqueness < 0.7:
            return 0.45, "repeating identifier", flags
        return 0.2, "identifier-like", flags
    if attr.type == "string" and attr.data_class == "name":
        if col.pii.data_class == "name":
            return 1.0 if col.pii.source == "detector" else 0.75, "values look like names", flags
        return 0.15, "values do not look like names", flags
    if attr.type in {"date", "datetime"}:
        if p.inferred in {"date", "datetime"}:
            return (
                (p.date_parse_rate or 0.0),
                f"{(p.date_parse_rate or 0) * 100:.0f}% parse as dates",
                flags,
            )
        if any(f in p.flags for f in ("epoch_s_like", "epoch_ms_like")):
            return 0.7, "integers in the epoch range", flags
        return 0.0, "not date-shaped", flags
    if attr.type in {"amount", "number"}:
        if p.inferred in {"int", "float", "numeric_string"}:
            v = 0.55
            if (p.negative_rate or 0) > 0.5:
                v -= 0.2
            if p.uniqueness >= 0.999 and p.n >= 20:
                v -= 0.3  # a unique number is an identifier, not an amount
            return max(0.0, v), "numeric values", flags
        return 0.0, "not numeric", flags
    if attr.type == "text":
        if p.inferred == "string" and (p.length_max or 0) >= 30 and p.uniqueness > 0.3:
            return 0.9, "long, varied text", flags
        if p.inferred == "string" and (p.length_max or 0) >= 15:
            return 0.45, "text of moderate length", flags
        return 0.0, "short values: not free text", flags
    if attr.type == "code":
        return (
            (0.4 if is_code_like(p, obj.limits) else 0.05),
            "short code list" if is_code_like(p, obj.limits) else "not a code list",
            flags,
        )
    if attr.type == "string":
        return (0.35 if p.inferred == "string" and p.distinct > 3 else 0.1), "text values", flags
    return None, "", flags


def _name_fit(col: Col, attr: Attr) -> tuple[float, str]:
    leaf = col.path.rsplit(".", 1)[-1].replace("[]", "")
    if col.foreign and attr.entity != col.foreign:
        # the field sits in a group that looks like a copy of another entity: its name, read
        # with that group, describes the other entity's attribute, not this one
        return 0.25 * max(
            name_similarity(leaf, attr.synonyms), 0.0
        ), f"name sits in a copy of {col.foreign}"
    s = max(
        name_similarity(col.path.replace("[]", ""), attr.synonyms),
        name_similarity(leaf, attr.synonyms),
    )
    if attr.avoid and has_token(leaf, attr.avoid):
        return s * 0.25, f"name contains a look-alike marker ({', '.join(attr.avoid[:3])})"
    # a field named for another attribute of the same entity should not claim this one
    if s > 0:
        for other in CATALOGUE:
            if other.entity != attr.entity or other is attr:
                continue
            so = max(
                name_similarity(col.path.replace("[]", ""), other.synonyms),
                name_similarity(leaf, other.synonyms),
            )
            if so >= s + 0.25 and so >= 0.7:
                return s * 0.5, f"name fits {other.name} better ({other.entity})"
    return s, f"name resembles {attr.name.replace('_', ' ')}" if s else "name says nothing about it"


def score_pair(col: Col, attr: Attr, obj: ObjCtx) -> Scored:
    ev: list[Evidence] = []
    flags: list[str] = []
    base = f"PF-{col.obj}.{col.path}->{attr.id}"
    name_s, name_txt = _name_fit(col, attr)
    fit, fit_txt = _type_fit(col, attr)
    val_s, val_txt, vflags = _value_fit(col, attr, obj)
    flags += vflags
    ev.append(
        Evidence(id=f"{base}#name", kind="name", text=f"{name_txt} ({name_s:.2f})", weight=name_s)
    )
    ev.append(Evidence(
        id=f"{base}#type", kind="type", text=fit_txt, weight=fit,
        polarity="for" if fit >= 0.8 else "against",
    ))  # fmt: skip
    if val_s is not None:
        ev.append(Evidence(
            id=f"{base}#value", kind="value", text=val_txt, weight=val_s,
            polarity="for" if val_s >= 0.5 else "against",
        ))  # fmt: skip
    struct_s: float | None = None
    if attr.key:
        struct_s = (
            1.0
            if col.path == obj.declared_key
            else (0.7 if col.path in obj.key_fields[:1] else 0.0)
        )
        ev.append(Evidence(
            id=f"{base}#structure", kind="structure",
            text="declared key" if col.path == obj.declared_key else (
                "best unique candidate" if struct_s else "not a unique key"
            ), weight=struct_s, polarity="for" if struct_s else "against",
        ))  # fmt: skip
    sib_s: float | None = None
    if attr.type == "amount" and obj.currency_cols:
        sib_s = 0.8
        ev.append(Evidence(
            id=f"{base}#sibling", kind="sibling",
            text=f"currency field {obj.currency_cols[0]} sits beside it", weight=sib_s,
        ))  # fmt: skip
    if attr.type == "amount" and has_token(col.path, MINOR_WORDS):
        flags.append("minor_units")
    # noisy-or over the available evidence
    miss = (1 - W_NAME * name_s) * (1 - W_VALUE * (val_s or 0.0))
    if struct_s is not None:
        miss *= 1 - W_STRUCT * struct_s
    if sib_s is not None:
        miss *= 1 - W_SIB * sib_s
    raw = 1 - miss
    if fit < 0.8:
        raw *= max(fit, 0.05) ** 0.7
    if (
        val_s is not None
        and val_s == 0.0
        and (attr.value_kind or attr.type in {"date", "datetime", "amount", "number"})
    ):
        raw *= 0.55  # the values say it is not this
    if attr.key and (struct_s or 0) == 0:
        raw *= 0.5
    if name_txt.startswith("name contains a look-alike"):
        raw *= 0.5  # load time, update time, base amount: a different thing with a similar shape
        flags.append("look-alike name")
    if attr.type in {"date", "datetime"} and col.prof.constant:
        raw *= 0.4  # one value on every row is a batch stamp, not a business date
        flags.append("constant value")
    # signals that disagree: a person should look at these, whatever the score came to
    if name_txt.startswith("name fits"):
        flags.append(f"signals disagree: {name_txt}")
    if name_txt.startswith("name sits in a copy"):
        flags.append(f"signals disagree: {name_txt}")
    if name_s >= 0.6 and val_s is not None and val_s <= 0.3:
        flags.append("signals disagree: the name fits but the values do not")
    if name_s >= 0.6 and fit < 0.5:
        flags.append("signals disagree: the name fits but the values are of another type")
    corroborated = (
        (val_s is not None and val_s >= VALUE_CORROBORATES)
        or (struct_s is not None and struct_s >= 0.7)
        or sib_s is not None
    )
    if name_s >= 0.5 and not corroborated:
        flags.append("evidence is the name only")
    if col.pii.data_class == "secret":
        raw = 0.0
    return Scored(
        attr,
        round(min(raw, 0.995), 4),
        {"name": name_s, "type": fit, "value": val_s or 0.0},
        ev,
        flags,
    )


def propose_transform(
    col: Col, attr: Attr, obj: ObjCtx, flags: list[str]
) -> tuple[Transform, list[Evidence], list[str]]:
    """The transform that turns the source value into the canonical one, with its evidence."""
    p = col.prof
    base = f"PF-{col.obj}.{col.path}->{attr.id}"
    ev: list[Evidence] = []
    nfl: list[str] = []
    if attr.type == "amount":
        minor = "minor_units" in flags
        if minor and attr.type == "amount":
            ccols = obj.currency_cols
            exps: set[int] = set()
            if ccols:
                from .canonical import currency_exponent

                exps = {currency_exponent(str(v)) for v in obj.cols[ccols[0]].data.counts}
            if ccols and len(exps) > 1:
                ev.append(Evidence(id=f"{base}#unit", kind="value", weight=0.8,
                    text=f"minor units, mixed currency exponents {sorted(exps)}: divide by 10^exponent of {ccols[0]}"))  # fmt: skip
                return (
                    Transform(
                        kind="scale_by_currency", currency_field=ccols[0], note="minor units"
                    ),
                    ev,
                    nfl,
                )
            div = 10 ** (next(iter(exps)) if exps else 2)
            ev.append(Evidence(id=f"{base}#unit", kind="value", weight=0.8,
                text=f"name says minor units; divide by {div}" + (f" ({ccols[0]} shows one exponent)" if ccols else " (no currency field: exponent 2 assumed)")))  # fmt: skip
            if not ccols:
                nfl.append("minor units without a currency field: exponent assumed")
            return Transform(kind="scale", divisor=div, note="minor units"), ev, nfl
        if p.integer_only and attr.type == "amount" and p.inferred in {"int", "numeric_string"}:
            nfl.append("integer-only amounts: could be minor units")
            ev.append(Evidence(id=f"{base}#unit", kind="value", weight=0.3, polarity="against",
                text="all values are whole numbers and the name does not say minor units: ask the data owner"))  # fmt: skip
    if attr.type in {"date", "datetime"}:
        if p.inferred == "datetime":
            sep = p.datetime_separator or "T"
            ev.append(Evidence(id=f"{base}#time", kind="value", weight=0.5,
                text="timestamp; the date part is used" + ("; offset present, local date of the record kept" if (p.has_offset_rate or 0) > 0.5 else "; no offset stored, time zone unknown")))  # fmt: skip
            if (p.has_offset_rate or 0) < 0.5:
                nfl.append("timestamps carry no offset: time zone assumed")
            return Transform(kind="date_prefix", separator=sep), ev, nfl
        if "epoch_s_like" in p.flags:
            nfl.append("epoch seconds: read as UTC")
            return Transform(kind="epoch_s", note="UTC"), ev, nfl
        if "epoch_ms_like" in p.flags:
            nfl.append("epoch milliseconds: read as UTC")
            return Transform(kind="epoch_ms", note="UTC"), ev, nfl
    if attr.value_kind in {"enum", "iso_country", "iso_currency"} and col.data.counts:
        from .codes import code_map_for

        mapping, unmapped, share = code_map_for(attr, col.data.counts)
        if mapping:
            ev.append(Evidence(id=f"{base}#codes", kind="code_list", weight=share,
                text=f"{share * 100:.0f}% of rows matched to canonical codes"))  # fmt: skip
            return Transform(kind="code_map", mapping=mapping), ev, nfl
        if unmapped and attr.value_kind == "enum":
            nfl.append(f"unmapped codes: {len(unmapped)}")
    return Transform(), ev, nfl


def rank_attrs(col: Col, attrs: tuple[Attr, ...], obj: ObjCtx) -> list[Scored]:
    out = [score_pair(col, a, obj) for a in attrs]
    out.sort(key=lambda s: -s.raw)
    return out


def tokens_of(path: str) -> list[str]:
    return tokens(path)


def currency_codes(col: Col) -> set[str]:
    return {str(v).upper() for v in col.data.counts} & ISO_CURRENCIES
