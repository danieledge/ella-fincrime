"""Field classes, tiers and what is done to a value of each class before a model sees it.

The classes follow docs/privacy-llm-boundary.md section 3.6, split finely enough to say how
a value is transformed. Defaults are strict and deny by default: a field nobody classified is
`UNKNOWN` and is treated as free text, which no cloud tier receives raw.

Tiers: T0 is a model inside the perimeter and may see raw values except secrets. T1 is a
cloud model under enterprise terms and sees tokens and exact behavioural values. T2 is any
other cloud endpoint and sees tokens and generalised values only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal

from .generalise import AmountBands

Tier = Literal["T0", "T1", "T2"]
TIERS: tuple[Tier, ...] = ("T0", "T1", "T2")


class DataClass(StrEnum):
    IDENTIFIER = "identifier"  # account, customer and counterparty ids
    NAME = "name"
    ADDRESS = "address"
    CONTACT = "contact"  # email, phone
    DOCUMENT_ID = "document_id"  # passport, national id, tax id
    DATE_OF_BIRTH = "date_of_birth"
    FREE_TEXT = "free_text"
    AMOUNT = "amount"
    DATE = "date"
    CATEGORY = "category"  # country, currency, channel, status
    QUASI = "quasi"  # identifying in combination: occupation, employer, nationality
    SPECIAL = "special"  # special-category or SAR-status data
    SECRET = "secret"  # noqa: S105  credentials, card numbers: never to any model
    UNKNOWN = "unknown"


class Action(StrEnum):
    KEEP = "keep"
    TOKENISE = "tokenise"
    BAND = "band"  # amount to a band
    SHIFT = "shift"  # date moved by the case's fixed offset
    AGE_BAND = "age_band"
    SCRUB = "scrub"  # free text through the redaction pipeline
    WITHHOLD = "withhold"  # field omitted
    DROP = "drop"  # field omitted and counted as a policy event


_T = Action.TOKENISE
DEFAULT_TABLE: dict[Tier, dict[DataClass, Action]] = {
    "T0": {
        **dict.fromkeys(DataClass, Action.KEEP),
        DataClass.SECRET: Action.DROP,
        DataClass.UNKNOWN: Action.KEEP,
    },
    "T1": {
        DataClass.IDENTIFIER: _T, DataClass.NAME: _T, DataClass.ADDRESS: _T,
        DataClass.CONTACT: _T, DataClass.DOCUMENT_ID: _T,
        DataClass.DATE_OF_BIRTH: Action.AGE_BAND,
        DataClass.FREE_TEXT: Action.SCRUB, DataClass.AMOUNT: Action.KEEP,
        DataClass.DATE: Action.KEEP, DataClass.CATEGORY: Action.KEEP,
        DataClass.QUASI: Action.WITHHOLD, DataClass.SPECIAL: Action.WITHHOLD,
        DataClass.SECRET: Action.DROP, DataClass.UNKNOWN: Action.SCRUB,
    },
    "T2": {
        DataClass.IDENTIFIER: _T, DataClass.NAME: _T, DataClass.ADDRESS: _T,
        DataClass.CONTACT: _T, DataClass.DOCUMENT_ID: _T,
        DataClass.DATE_OF_BIRTH: Action.AGE_BAND,
        DataClass.FREE_TEXT: Action.WITHHOLD, DataClass.AMOUNT: Action.BAND,
        DataClass.DATE: Action.SHIFT, DataClass.CATEGORY: Action.KEEP,
        DataClass.QUASI: Action.WITHHOLD, DataClass.SPECIAL: Action.WITHHOLD,
        DataClass.SECRET: Action.DROP, DataClass.UNKNOWN: Action.WITHHOLD,
    },
}  # fmt: skip

# Token type used for each class when the action is TOKENISE and the field names no family.
DEFAULT_KIND = {
    DataClass.IDENTIFIER: "ID",
    DataClass.NAME: "NAME",
    DataClass.ADDRESS: "ADDR",
    DataClass.CONTACT: "CONTACT",
    DataClass.DOCUMENT_ID: "DOC",
}


@dataclass(frozen=True)
class FieldPolicy:
    """The table plus the per-class options. Override per deployment; never edited in place."""

    table: dict[Tier, dict[DataClass, Action]] = field(
        default_factory=lambda: {t: dict(v) for t, v in DEFAULT_TABLE.items()}
    )
    amount_bands: AmountBands = field(default_factory=AmountBands)
    # Largest date shift in days per tier. 0 means SHIFT leaves dates unchanged.
    date_shift_days: dict[Tier, int] = field(default_factory=lambda: {"T0": 0, "T1": 0, "T2": 30})
    age_band_years: int = 5

    def action(self, tier: Tier, cls: DataClass) -> Action:
        row = self.table.get(tier)
        if row is None:
            row = self.table["T2"]  # an unknown tier is treated as the strictest
        return row.get(cls, Action.WITHHOLD)

    def with_overrides(
        self,
        overrides: dict[tuple[Tier, DataClass], Action] | None = None,
        *,
        amount_bands: AmountBands | None = None,
        date_shift_days: dict[Tier, int] | None = None,
        age_band_years: int | None = None,
    ) -> FieldPolicy:
        table = {t: dict(v) for t, v in self.table.items()}
        for (t, c), a in (overrides or {}).items():
            if c is DataClass.SECRET and a is not Action.DROP:
                raise ValueError("secrets can only be dropped")
            if t != "T0" and c in _NEVER_RAW and a is Action.KEEP:
                raise ValueError(f"{c.value} cannot be kept raw outside the perimeter")
            table[t][c] = a
        return FieldPolicy(
            table,
            amount_bands or self.amount_bands,
            {**self.date_shift_days, **(date_shift_days or {})},
            age_band_years or self.age_band_years,
        )


_NEVER_RAW = frozenset(
    {
        DataClass.IDENTIFIER, DataClass.NAME, DataClass.ADDRESS, DataClass.CONTACT,
        DataClass.DOCUMENT_ID, DataClass.FREE_TEXT, DataClass.UNKNOWN,
    }
)  # fmt: skip
