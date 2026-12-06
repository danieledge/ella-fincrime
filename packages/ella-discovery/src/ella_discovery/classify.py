"""Field-class detection: which sampled fields hold personal or sensitive data.

Order: name hints, then the vault's pattern and checksum detectors over the sampled values,
then value shape. A field nobody could classify stays `unknown`, and unknown is treated as
sensitive: no values are shown for it and no raw sample leaves the perimeter. A person
confirms or raises the class in review (it can be raised, never lowered).
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from ella_vault import detect

from .model import ColumnProfile, PiiFinding
from .profile import ColumnData
from .text import has_token

# Strictness order, loosest first. A canonical attribute's class can only raise a detected one.
STRICTNESS = {
    "category": 0, "date": 0, "amount": 0, "quasi": 1, "date_of_birth": 2, "free_text": 2,
    "unknown": 2, "identifier": 3, "name": 3, "address": 3, "contact": 3, "document_id": 3,
    "special": 4, "secret": 5,
}  # fmt: skip
SENSITIVE_UNTIL_CONFIRMED = frozenset({"unknown", "free_text"})
SHOW_VALUES = frozenset({"category"})  # classes whose top values may be shown to a model

_NAME_HINTS: list[tuple[str, tuple[str, ...]]] = [
    ("secret", ("password", "secret", "cvv", "pin", "token", "api key")),
    ("date_of_birth", ("birth", "dob", "date of birth")),
    ("document_id", ("passport", "nino", "ssn", "national id", "tax id", "tin", "licence", "license")),
    ("contact", ("email", "phone", "mobile", "telephone", "fax")),
    ("address", ("address", "street", "city", "town", "postcode", "postal", "zip")),
    ("identifier", ("iban", "card number", "pan", "account number")),
    ("free_text", ("narrative", "note", "notes", "comment", "comments", "memo", "remittance")),
    ("name", ("name", "holder", "surname", "forename", "fullname")),
]  # fmt: skip
_KIND_CLASS = {
    "EMAIL": "contact", "PHONE": "contact", "IBAN": "identifier", "CARD": "secret",
    "CRYPTO": "identifier", "NATIONAL_ID": "document_id", "POSTCODE": "address",
    "ADDRESS": "address", "NAME": "name", "DOB": "date_of_birth", "IP": "quasi",
}  # fmt: skip
_SAMPLE_VALUES = 120
_DETECTOR_MIN_RATE = 0.4


def stricter(a: str, b: str) -> str:
    return a if STRICTNESS.get(a, 2) >= STRICTNESS.get(b, 2) else b


def detector_rates(values: list[Any]) -> dict[str, float]:
    strs = [v for v in values if isinstance(v, str) and v.strip()][:_SAMPLE_VALUES]
    if not strs:
        return {}
    hits: Counter[str] = Counter()
    for s in strs:
        kinds = {d.kind for d in detect(s, pairs=True) if d.confidence >= 0.55}
        hits.update(kinds)
    return {k: round(n / len(strs), 3) for k, n in hits.items()}


def classify_column(
    path: str, prof: ColumnProfile, data: ColumnData, *, table_hint: str = ""
) -> PiiFinding:
    # 1. a name that says what it is
    for cls, words in _NAME_HINTS:
        if has_token(path, words):
            return PiiFinding(path=path, data_class=cls, source="name_hint")
    # 2. the vault's detectors over the values
    rates = detector_rates(data.values) if prof.inferred == "string" else {}
    best_cls: str = ""
    best_rate = 0.0
    for kind, rate in rates.items():
        kind_cls = _KIND_CLASS.get(kind)
        if (
            kind_cls
            and rate >= _DETECTOR_MIN_RATE
            and (
                STRICTNESS[kind_cls] > STRICTNESS.get(best_cls, -1)
                or (kind_cls == best_cls and rate > best_rate)
            )
        ):
            best_cls, best_rate = kind_cls, rate
    if best_cls:
        return PiiFinding(
            path=path, data_class=best_cls, source="detector", detector_rate=best_rate,
            detector_kinds=rates,
        )  # fmt: skip
    if prof.iban_valid_rate and prof.iban_valid_rate >= 0.5:
        return PiiFinding(path=path, data_class="identifier", source="value_shape")
    # 3. shape of the values
    if prof.inferred in {"date", "datetime", "epoch_s", "epoch_ms"}:
        return PiiFinding(path=path, data_class="date", source="value_shape")
    if prof.inferred in {"int", "float", "numeric_string"} and (prof.uniqueness or 0) < 0.9:
        return PiiFinding(path=path, data_class="amount", source="value_shape")
    if prof.inferred == "string":
        if (prof.length_max or 0) >= 40 and (prof.uniqueness or 0) > 0.5:
            return PiiFinding(path=path, data_class="free_text", source="value_shape")
        low_card = prof.distinct <= 50 and (prof.length_max or 0) <= 24 and prof.n >= 10
        if low_card and (prof.uniqueness or 0) <= 0.5:
            return PiiFinding(path=path, data_class="category", source="value_shape")
        if (
            (prof.uniqueness or 0) >= 0.9
            and (prof.length_max or 0) <= 40
            and has_token(path, ("id", "number", "reference", "key", "code"))
        ):
            return PiiFinding(path=path, data_class="identifier", source="value_shape")
    if prof.inferred in {"int"} and (prof.uniqueness or 0) >= 0.9:
        return PiiFinding(path=path, data_class="identifier", source="value_shape")
    return PiiFinding(path=path, data_class="unknown", source="default")
