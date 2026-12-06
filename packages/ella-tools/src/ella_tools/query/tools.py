"""Query tools for the shared tool runtime: the same allow-list, budget and evidence ledger."""

from __future__ import annotations

from ella_connector_sdk import AggregateRequest, Metric, ReadOnlyConnector, SearchRequest
from pydantic import BaseModel

from ..runtime import ToolSpec
from .ir import QueryIR

QUERY_TOOLS = ("query_rows", "query_aggregate")


def _rows(ir: QueryIR) -> SearchRequest:
    return SearchRequest(
        dataset=ir.entity, where=ir.where, fields=ir.fields, order_by=ir.order_by, limit=ir.limit
    )


def _agg(ir: QueryIR) -> AggregateRequest:
    return AggregateRequest(
        dataset=ir.entity,
        group_by=ir.group_by,
        metrics=[Metric(fn=a.fn, field=a.field, alias=a.alias) for a in ir.aggregates],
        where=ir.where,
        order_by=ir.order_by,
        limit=ir.limit,
    )


def build_query_tools(source: ReadOnlyConnector) -> list[ToolSpec]:
    args: type[BaseModel] = QueryIR
    return [
        ToolSpec(
            "query_rows",
            "search",
            source,
            args,
            _rows,
            "Rows of one dataset matching a planned IR.",
        ),
        ToolSpec(
            "query_aggregate", "aggregate", source, args, _agg, "Grouped totals for a planned IR."
        ),
    ]
