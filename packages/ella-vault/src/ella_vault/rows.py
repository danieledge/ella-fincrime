"""Field classification from the semantic layer, and the row transform that follows from it.

`FieldClassifier.from_semantic` reads the semantic model's columns (duck-typed: anything with
`datasets[entity].columns[field]` carrying `role`, `surrogate` and an optional `data_class`).
The class comes from, in order:

  1. an explicit override for (entity, field)
  2. the column's own `data_class`, when the semantic layer declares one
  3. the column's role: id -> identifier, name -> name, time -> date, measure -> amount,
     dimension -> category, text -> free text; anything else -> unknown
  4. a name hint can only raise the class, never lower it: a column called `email` or
     `date_of_birth` is not allowed to stay a plain dimension

Unknown means free text, which no cloud tier receives raw (default deny).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Protocol

from .generalise import age_band, case_shift_days, shift_date
from .policy import DEFAULT_KIND, Action, DataClass, FieldPolicy, Tier
from .vault import CaseVault

_ROLE_CLASS = {
    "id": DataClass.IDENTIFIER,
    "name": DataClass.NAME,
    "time": DataClass.DATE,
    "measure": DataClass.AMOUNT,
    "dimension": DataClass.CATEGORY,
    "text": DataClass.FREE_TEXT,
}
_HINTS: list[tuple[re.Pattern[str], DataClass]] = [
    (re.compile(r"(^|_)(dob|birth|birthdate|date_of_birth)($|_)"), DataClass.DATE_OF_BIRTH),
    (re.compile(r"(^|_)(address|street|city|town|postcode|postal|zip)($|_)"), DataClass.ADDRESS),
    (re.compile(r"(^|_)(email|phone|mobile|telephone|tel|fax)($|_)"), DataClass.CONTACT),
    (re.compile(r"(^|_)(passport|nino|ssn|national_id|tax_id|tin|licence|license)($|_)"), DataClass.DOCUMENT_ID),
    (re.compile(r"(^|_)(iban|pan|card_number|account_number)($|_)"), DataClass.IDENTIFIER),
    (re.compile(r"(^|_)(password|secret|cvv|pin|api_key|token)($|_)"), DataClass.SECRET),
    (re.compile(r"(^|_)(narrative|note|notes|comment|comments|description|reference|memo)($|_)"), DataClass.FREE_TEXT),
]  # fmt: skip
# Order of strictness for "raise only". Higher is stricter.
_STRICT = {
    DataClass.CATEGORY: 0, DataClass.DATE: 0, DataClass.AMOUNT: 0, DataClass.QUASI: 1,
    DataClass.DATE_OF_BIRTH: 2, DataClass.FREE_TEXT: 2, DataClass.UNKNOWN: 2,
    DataClass.IDENTIFIER: 3, DataClass.NAME: 3, DataClass.ADDRESS: 3, DataClass.CONTACT: 3,
    DataClass.DOCUMENT_ID: 3, DataClass.SPECIAL: 4, DataClass.SECRET: 5,
}  # fmt: skip


class _Col(Protocol):
    @property
    def role(self) -> str: ...
    @property
    def surrogate(self) -> str: ...


class _Dataset(Protocol):
    @property
    def columns(self) -> dict[str, Any]: ...


class _Semantic(Protocol):
    @property
    def datasets(self) -> dict[str, Any]: ...


@dataclass(frozen=True)
class FieldClass:
    cls: DataClass
    kind: str = ""  # token type for identifier-like classes


@dataclass
class FieldClassifier:
    classes: dict[tuple[str, str], FieldClass] = field(default_factory=dict)

    @classmethod
    def from_semantic(
        cls, model: _Semantic, overrides: dict[tuple[str, str], DataClass] | None = None
    ) -> FieldClassifier:
        out: dict[tuple[str, str], FieldClass] = {}
        for entity, ds in model.datasets.items():
            for fname, col in ds.columns.items():
                declared = getattr(col, "data_class", "") or ""
                base = (
                    DataClass(declared)
                    if declared
                    else _ROLE_CLASS.get(col.role, DataClass.UNKNOWN)
                )
                for rx, hint in _HINTS:
                    if rx.search(fname.lower()) and _STRICT[hint] > _STRICT[base]:
                        base = hint
                if overrides and (entity, fname) in overrides:
                    base = overrides[(entity, fname)]
                kind = getattr(col, "surrogate", "") or DEFAULT_KIND.get(base, "")
                out[(entity, fname)] = FieldClass(base, kind)
        return cls(out)

    def classify(self, entity: str, fname: str) -> FieldClass:
        return self.classes.get((entity, fname), FieldClass(DataClass.UNKNOWN))


@dataclass
class TransformReport:
    withheld: list[str] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)
    actions: dict[str, str] = field(default_factory=dict)


class RowTransformer:
    """Apply the tier policy to structured rows. A pure function of classification, policy,
    tier and the case's keys, so it can be unit-tested per field and replayed."""

    def __init__(
        self,
        case: CaseVault,
        classifier: FieldClassifier,
        policy: FieldPolicy | None = None,
        *,
        as_of: date | None = None,
    ) -> None:
        self._case = case
        self._cl = classifier
        self._policy = policy or FieldPolicy()
        self._as_of = as_of or date.today()

    def apply(
        self, entity: str, rows: list[dict[str, Any]], tier: Tier
    ) -> tuple[list[dict[str, Any]], TransformReport]:
        rep = TransformReport()
        out: list[dict[str, Any]] = []
        shift = case_shift_days(self._case.lookup_key(), self._policy.date_shift_days.get(tier, 0))
        for row in rows:
            new: dict[str, Any] = {}
            for fname, value in row.items():
                fc = self._cl.classify(entity, fname)
                act = self._policy.action(tier, fc.cls)
                rep.actions[fname] = act.value
                if value is None:
                    new[fname] = None
                elif act is Action.KEEP:
                    new[fname] = value
                elif act is Action.TOKENISE:
                    new[fname] = (
                        self._case.token(fc.kind or "ID", str(value), tool="transform")
                        if str(value).strip()
                        else value
                    )
                elif act is Action.BAND:
                    new[fname] = (
                        self._policy.amount_bands.band(float(value))
                        if isinstance(value, int | float) and not isinstance(value, bool)
                        else None
                    )
                elif act is Action.SHIFT:
                    new[fname] = shift_date(str(value), shift) if shift else value
                elif act is Action.AGE_BAND:
                    new[fname] = age_band(str(value), self._as_of, self._policy.age_band_years)
                elif act is Action.SCRUB:
                    new[fname] = self._case.scrub_free_text(str(value), tier)
                elif act is Action.DROP:
                    if fname not in rep.dropped:
                        rep.dropped.append(fname)
                else:  # WITHHOLD
                    if fname not in rep.withheld:
                        rep.withheld.append(fname)
            out.append(new)
        return out, rep
