"""Read-only neighbour lookup for a graph node.

The question "who else does this account or merchant deal with" is planned as an ordinary
query spec and goes through the same planner, SQL validator, tool runtime, evidence ledger and
handle store as an ask. Nothing here reaches a source by any other road.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from ella_domain import sha256_hex
from ella_orchestration.ask_nodes import derive_nodes
from ella_tools.query import PlanEnv, PlanRejected, QuerySpec, infer_schema, plan

from .deps import Services


class NodeRefused(Exception):
    """The node is not one this caller may expand. The message is safe to show."""


_KINDS = {"ACCT", "MERCHANT", "PERSON"}


def _spec(kind: str, token: str, limit: int) -> QuerySpec:
    if kind == "ACCT":
        filters: list[dict[str, Any]] = [{"kind": "field", "field": "account_id", "value": token}]
    elif kind == "MERCHANT":
        filters = [{"kind": "field", "field": "counterparty_id", "value": token}]
    else:  # a customer: everything their accounts do
        filters = [
            {
                "kind": "related",
                "entity": "accounts",
                "filters": [{"kind": "field", "field": "customer_id", "value": token}],
            }
        ]
    return QuerySpec.model_validate(
        {
            "entity": "transactions",
            "filters": filters,
            "group_by": ["account_id", "counterparty_id"],
            "aggregates": [
                {"fn": "count", "field": "*", "alias": "n"},
                {"fn": "sum", "field": "amount", "alias": "total"},
            ],
            "order_by": ["-total"],
            "limit": limit,
        }
    )


def expand_node(
    svc: Services, *, subject: str, run_id: str, edge_handle: str, token: str, limit: int
) -> dict[str, Any]:
    assert svc.vault and svc.handles and svc.semantic and svc.ask_live  # noqa: S101
    kind = token.rpartition("_")[0]
    raw = svc.vault.lookup(token)
    if kind not in _KINDS or raw is None:
        raise NodeRefused("that is not a node ELLA can expand")
    meta = svc.handles.meta(edge_handle)
    assert meta is not None  # noqa: S101 - the route checked ownership
    ids = [c["name"] for c in meta.schema if c["role"] == "id"][:2]
    seen = {r.get(c) for r in svc.handles.raw_rows(edge_handle) for c in ids}
    if raw not in seen:
        raise NodeRefused("that node is not in this graph")

    def no_handles(handle: str, column: str) -> list[Any]:
        raise PlanRejected("a neighbour lookup does not take earlier results")

    env = PlanEnv(svc.semantic, date.fromisoformat(svc.as_of), {}, svc.vault.lookup, no_handles)
    try:
        planned = plan(_spec(kind, token, limit), env)
    except PlanRejected as e:  # pragma: no cover - the spec is built here, so a rejection is a bug
        raise NodeRefused(str(e)) from e
    ir = planned.ir
    with svc.ask_live.invocation(run_id):
        res = svc.ask_live.call(run_id, "query_aggregate", ir.model_dump(mode="json"), "expand")
    if res.evidence_id is None:
        raise NodeRefused("the data source did not answer")
    rows = svc.ledger.snapshot(res.evidence_id)
    schema = infer_schema(rows, svc.semantic, "transactions", {})
    prov = {
        "run_id": run_id, "label": "expand", "tool": "query_aggregate",
        "query_spec": _spec(kind, token, limit).model_dump(mode="json"),
        "ir": ir.model_dump(mode="json"), "compiled_sql": planned.sql,
        "definition_basis": "approved", "assumption": False, "as_of": svc.as_of,
        "expanded_from": edge_handle, "truncated": res.truncated,
    }  # fmt: skip
    ordinal = 1000 + int(sha256_hex(token)[:6], 16) % 9000  # stable across processes
    edges = svc.handles.create(
        owner=subject, run_id=run_id, evidence_id=res.evidence_id, ordinal=ordinal,
        rows=rows, schema=schema, provenance=prov, assumption=False,
    )  # fmt: skip
    derived = derive_nodes(schema, rows)
    node_rows, node_schema = derived if derived else ([], [])
    nodes = svc.handles.create(
        owner=subject, run_id=run_id, evidence_id=res.evidence_id, ordinal=ordinal + 1,
        rows=node_rows, schema=node_schema, provenance={**prov, "derived_from": edges.handle_id},
        assumption=False,
    )  # fmt: skip
    return {
        "nodes": nodes.handle_id, "edges": edges.handle_id, "node_count": len(node_rows),
        "edge_count": len(rows), "evidence_id": res.evidence_id,
    }  # fmt: skip
