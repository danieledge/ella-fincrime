"""The connector protocol.

Four read verbs and nothing else. There is no message, method or class here that can
express create, update, delete, assign, comment, close, escalate or attach. Adding one
would be a protocol change that needs an ADR (see docs/adr/0001).
"""

from __future__ import annotations

from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

VERBS: tuple[str, ...] = ("describe", "search", "get", "aggregate")
LIFECYCLE: tuple[str, ...] = ("manifest", "status", "recheck", "dispose")

Scalar = str | int | float


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Filter(_Strict):
    field: str
    op: Literal["eq", "ne", "gt", "gte", "lt", "lte", "in"] = "eq"
    value: Scalar | list[Scalar]


class SearchRequest(_Strict):
    dataset: str
    filters: list[Filter] = []
    fields: list[str] | None = None
    order_by: list[str] = []  # "col" ascending, "-col" descending
    limit: int = Field(default=100, ge=1)


class GetRequest(_Strict):
    dataset: str
    key: Scalar


class Metric(_Strict):
    fn: Literal["count", "sum", "avg", "min", "max"]
    field: str = "*"
    alias: str


class AggregateRequest(_Strict):
    dataset: str
    group_by: list[str] = []
    metrics: list[Metric] = Field(min_length=1)
    filters: list[Filter] = []
    limit: int = Field(default=100, ge=1)


class Column(_Strict):
    name: str
    type: str


class DatasetDescription(_Strict):
    dataset: str
    columns: list[Column]
    key: str | None = None


class ConnectorResult(_Strict):
    rows: list[dict[str, Any]]
    truncated: bool = False
    fingerprint: str = ""  # hash of the compiled query, not the data


@runtime_checkable
class ReadOnlyConnector(Protocol):
    @property
    def manifest(self) -> Any: ...
    def describe(self, dataset: str) -> DatasetDescription: ...
    def search(self, request: SearchRequest) -> ConnectorResult: ...
    def get(self, request: GetRequest) -> ConnectorResult: ...
    def aggregate(self, request: AggregateRequest) -> ConnectorResult: ...
    @property
    def status(self) -> Any: ...
    def recheck(self) -> Any: ...
    def dispose(self) -> None: ...
