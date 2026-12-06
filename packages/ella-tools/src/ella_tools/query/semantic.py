"""A small semantic model: datasets, columns with a role, and the joins between datasets.

The planner only knows what is declared here. A field that is not declared cannot be filtered,
grouped or returned. Real deployments build this from the connector's `describe` plus the
canonical-model mapping; the slice declares the synthetic warehouse by hand.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Role = Literal["id", "name", "dimension", "measure", "time", "text"]


@dataclass(frozen=True)
class Col:
    role: Role
    type: str = "text"  # text | integer | number | date
    surrogate: str = ""  # identifying columns: which surrogate family their values belong to


@dataclass(frozen=True)
class Dataset:
    key: str
    columns: dict[str, Col]
    time_field: str | None = None


@dataclass(frozen=True)
class Relation:
    left: str
    left_field: str
    right: str
    right_field: str


@dataclass(frozen=True)
class SemanticModel:
    datasets: dict[str, Dataset]
    relations: list[Relation] = field(default_factory=list)

    def fields(self, entity: str) -> set[str] | None:
        ds = self.datasets.get(entity)
        return set(ds.columns) if ds else None

    def path(self, src: str, dst: str) -> list[Relation] | None:
        """Shortest join path from src to dst, as relations oriented src-side first."""
        if src == dst:
            return []
        seen = {src}
        queue: list[tuple[str, list[Relation]]] = [(src, [])]
        while queue:
            at, trail = queue.pop(0)
            for r in self.relations:
                for a, af, b, bf in (
                    (r.left, r.left_field, r.right, r.right_field),
                    (r.right, r.right_field, r.left, r.left_field),
                ):
                    if a == at and b not in seen:
                        step = Relation(a, af, b, bf)
                        if b == dst:
                            return [*trail, step]
                        seen.add(b)
                        queue.append((b, [*trail, step]))
        return None


def synthetic_model() -> SemanticModel:
    c = Col
    return SemanticModel(
        datasets={
            "customers": Dataset(
                "customer_id",
                {
                    "customer_id": c("id", surrogate="PERSON"),
                    "name": c("name", surrogate="NAME"),
                    "customer_type": c("dimension"),
                    "country": c("dimension"),
                    "risk_rating": c("dimension"),
                    "occupation": c("dimension"),
                    "expected_monthly_turnover": c("measure", "number"),
                    "onboarded": c("time", "date"),
                    "segment_code": c("dimension"),
                    "status": c("dimension"),
                },
                time_field="onboarded",
            ),
            "accounts": Dataset(
                "account_id",
                {
                    "account_id": c("id", surrogate="ACCT"),
                    "customer_id": c("id", surrogate="PERSON"),
                    "account_type": c("dimension"),
                    "currency": c("dimension"),
                    "opened": c("time", "date"),
                },
                time_field="opened",
            ),
            "transactions": Dataset(
                "txn_id",
                {
                    "txn_id": c("id"),
                    "account_id": c("id", surrogate="ACCT"),
                    "ts": c("time", "date"),
                    "amount": c("measure", "number"),
                    "direction": c("dimension"),
                    "channel": c("dimension"),
                    "counterparty_id": c("id", surrogate="MERCHANT"),
                    "counterparty_name": c("name", surrogate="NAME"),
                    "counterparty_country": c("dimension"),
                    "description": c("text"),
                },
                time_field="ts",
            ),
        },
        relations=[
            Relation("customers", "customer_id", "accounts", "customer_id"),
            Relation("accounts", "account_id", "transactions", "account_id"),
        ],
    )
