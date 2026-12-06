"""The triage tool set. Each tool is a read verb bound to one dataset and a typed argument model."""

from __future__ import annotations

from typing import Annotated

from ella_connector_sdk import (
    AggregateRequest,
    Filter,
    GetRequest,
    Metric,
    ReadOnlyConnector,
    SearchRequest,
)
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .runtime import ToolSpec

IsoDate = Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$")]
Ident = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,40}$")]

TRIAGE_TOOLS = (
    "get_alert",
    "get_customer",
    "search_transactions",
    "aggregate_transactions",
    "search_watchlist",
)


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GetAlertArgs(_Args):
    alert_id: Ident


class GetCustomerArgs(_Args):
    customer_id: Ident


class WindowArgs(_Args):
    account_id: Ident
    date_from: IsoDate
    date_to: IsoDate


class SearchTransactionsArgs(WindowArgs):
    limit: int = Field(default=400, ge=1, le=1000)


class WatchlistArgs(_Args):
    counterparty_ids: list[Ident] = Field(max_length=500)


def _window_filters(a: WindowArgs) -> list[Filter]:
    return [
        Filter(field="account_id", op="eq", value=a.account_id),
        Filter(field="ts", op="gte", value=a.date_from),
        Filter(field="ts", op="lte", value=a.date_to),
    ]


def build_triage_tools(sql: ReadOnlyConnector, files: ReadOnlyConnector) -> list[ToolSpec]:
    return [
        ToolSpec(
            "get_alert",
            "get",
            files,
            GetAlertArgs,
            lambda a: GetRequest(dataset="alerts", key=a.alert_id),
            "Load one alert from the TM feed.",
        ),
        ToolSpec(
            "get_customer",
            "get",
            sql,
            GetCustomerArgs,
            lambda a: GetRequest(dataset="customers", key=a.customer_id),
            "KYC profile of one customer.",
        ),
        ToolSpec(
            "search_transactions",
            "search",
            sql,
            SearchTransactionsArgs,
            lambda a: SearchRequest(
                dataset="transactions",
                filters=_window_filters(a),
                order_by=["ts", "txn_id"],
                limit=a.limit,
            ),
            "Transactions on one account between two dates.",
        ),
        ToolSpec(
            "aggregate_transactions",
            "aggregate",
            sql,
            WindowArgs,
            lambda a: AggregateRequest(
                dataset="transactions",
                group_by=["counterparty_country", "direction"],
                metrics=[
                    Metric(fn="count", alias="n"),
                    Metric(fn="sum", field="amount", alias="total"),
                ],
                filters=_window_filters(a),
                limit=200,
            ),
            "Count and total by counterparty country and direction.",
        ),
        ToolSpec(
            "search_watchlist",
            "search",
            files,
            WatchlistArgs,
            lambda a: SearchRequest(
                dataset="watchlist",
                filters=[Filter(field="id", op="in", value=list(a.counterparty_ids))],
            ),
            "Which of these counterparty ids are on the watchlist.",
        ),
    ]
