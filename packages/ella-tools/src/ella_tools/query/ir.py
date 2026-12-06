"""The query IR, in two layers.

`QuerySpec` is what a model may write: concept ids, token literals and field names, never a
predicate for a defined term and never SQL. The planner turns it into `QueryIR`: a resolved
predicate over real values, with a hard row cap. Nothing outside these types reaches a
connector.
"""

from __future__ import annotations

import re
from typing import Annotated, Literal

from ella_connector_sdk import Predicate
from pydantic import BaseModel, ConfigDict, Field, field_validator

HARD_CAP = 500
DEFAULT_LIMIT = 50
_NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_ALIAS = re.compile(r"^[a-z][a-z0-9_]{0,30}$")
_GROUP = re.compile(r"^[a-z][a-z0-9_]{0,63}(@(day|month|year))?$")
Scalar = str | int | float


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---- what a model may write ----------------------------------------------------------------
class FieldFilter(_Strict):
    kind: Literal["field"] = "field"
    field: str
    op: Literal["eq", "ne", "gt", "gte", "lt", "lte", "in", "between"] = "eq"
    value: Scalar | list[Scalar]


class ConceptFilter(_Strict):
    kind: Literal["concept"] = "concept"
    concept_id: str
    params: dict[str, int] = Field(default_factory=dict)


class WindowFilter(_Strict):
    kind: Literal["window"] = "window"
    field: str
    period: Literal["last_month", "this_month", "last_n_days"]
    n: int = Field(default=30, ge=1, le=3660)


class RelatedFilter(_Strict):
    """Rows of the query's entity that have related rows of another entity matching `filters`."""

    kind: Literal["related"] = "related"
    entity: str
    filters: list[SpecFilter] = Field(min_length=1, max_length=8)


class InHandleFilter(_Strict):
    """Restrict to the values one column of an earlier result holds (a follow-up)."""

    kind: Literal["in_handle"] = "in_handle"
    handle: str = Field(pattern=r"^h_[0-9a-z]{4,32}$")
    column: str
    field: str


class AnyFilter(_Strict):
    kind: Literal["any"] = "any"
    filters: list[SpecFilter] = Field(min_length=1, max_length=8)


class NotFilter(_Strict):
    kind: Literal["not"] = "not"
    filter: SpecFilter


SpecFilter = Annotated[
    FieldFilter
    | ConceptFilter
    | WindowFilter
    | RelatedFilter
    | InHandleFilter
    | AnyFilter
    | NotFilter,
    Field(discriminator="kind"),
]
for _m in (RelatedFilter, AnyFilter, NotFilter):
    _m.model_rebuild()


class Agg(_Strict):
    fn: Literal["count", "sum", "avg", "min", "max"]
    field: str = "*"
    alias: str

    @field_validator("alias")
    @classmethod
    def _alias(cls, v: str) -> str:
        if not _ALIAS.match(v):
            raise ValueError("alias is lowercase letters, digits and underscore")
        return v


class QuerySpec(_Strict):
    entity: str
    filters: list[SpecFilter] = Field(default_factory=list, max_length=12)
    group_by: list[str] = Field(default_factory=list, max_length=3)
    aggregates: list[Agg] = Field(default_factory=list, max_length=6)
    order_by: list[str] = Field(default_factory=list, max_length=3)
    limit: int = Field(default=DEFAULT_LIMIT, ge=1)  # above HARD_CAP is refused, not clipped
    fields: list[str] | None = Field(default=None, max_length=30)

    @field_validator("entity")
    @classmethod
    def _entity(cls, v: str) -> str:
        if not _NAME.match(v):
            raise ValueError("bad entity name")
        return v

    @field_validator("group_by")
    @classmethod
    def _group(cls, v: list[str]) -> list[str]:
        if any(not _GROUP.match(g) for g in v):
            raise ValueError("group_by entries are a field, or field@day|month|year")
        return v


class PlannedQuery(_Strict):
    label: str = Field(default="", max_length=120)
    spec: QuerySpec


# ---- what the planner produces and the tools accept -----------------------------------------
class QueryIR(_Strict):
    entity: str
    where: Predicate | None = None
    group_by: list[str] = Field(default_factory=list, max_length=3)
    aggregates: list[Agg] = Field(default_factory=list, max_length=6)
    order_by: list[str] = Field(default_factory=list, max_length=3)
    limit: int = Field(default=DEFAULT_LIMIT, ge=1, le=HARD_CAP)
    fields: list[str] | None = Field(default=None, max_length=30)

    @property
    def is_aggregate(self) -> bool:
        return bool(self.aggregates)
