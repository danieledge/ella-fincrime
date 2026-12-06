"""Self-discovery routes: run, review, approve, activate, drift.

Roles: an administrator starts and cancels runs, activates versions and checks drift (these
touch the source or change what is live). An investigator reviews: reads proposals, accepts,
edits or rejects, bulk-accepts and downloads reports. An approver approves a version, and
must be neither the person who started the run nor anyone who decided on it. Every action is
audited by the service with counts and keys, never a sampled value. Rules are enforced in
`ella_discovery.service`; this module maps them to HTTP.
"""

from __future__ import annotations

import logging
from typing import Any

from ella_connector_sdk import SearchRequest
from ella_discovery import (
    DiscoveryError,
    DiscoveryService,
    DiscoveryStore,
    MappedConnector,
    MappingDoc,
    SamplingLimits,
    ScopeSpec,
    semantic_from_mapping,
)
from ella_discovery.model import Transform
from ella_tools import ToolRuntime
from ella_tools.query import QUERY_TOOLS, build_query_tools, synthetic_model
from fastapi import FastAPI, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from .auth import Principal
from .csvsafe import to_csv
from .deps import ASK_BUDGET, Services, _register_tokens
from .shadow_routes import install_shadow, privilege_view

log = logging.getLogger("ella.discovery")


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RunCreate(_Body):
    connector_id: str = Field(min_length=1, max_length=120)
    datasets: list[str] = Field(min_length=1, max_length=200)
    kinds: dict[str, str] = {}
    sensitive_terms: list[str] = Field(default=[], max_length=100)
    as_of: str | None = None
    limits: SamplingLimits | None = None
    base_version: str | None = None
    use_model: bool = False
    wait: bool = False  # run inside the request, for small sources and tests


class DecisionBody(_Body):
    key: str = Field(min_length=1, max_length=300)
    action: str = Field(pattern="^(accept|edit|reject)$")
    target: str | None = None
    transform: Transform | None = None
    note: str = Field(default="", max_length=500)


class BulkBody(_Body):
    min_confidence: float = Field(default=0.9, ge=0.5, le=1.0)
    qa_size: int = Field(default=5, ge=1, le=50)


class ApproveBody(_Body):
    note: str = Field(default="", max_length=500)


def _fail(e: DiscoveryError) -> HTTPException:
    return HTTPException(e.status, str(e))


class _Binding:
    """What the ask path was bound to before a mapping took over, so it can be put back."""

    def __init__(self) -> None:
        self.original: tuple[Any, Any, Any, Any] | None = None
        self.connector_id: str | None = None


def install_discovery(
    app: FastAPI, svc: Services, *, as_investigator: Any, as_admin: Any, as_viewer: Any
) -> DiscoveryService:
    store = DiscoveryStore(svc.settings.store_dir / "discovery.sqlite")

    def resolve(cid: str) -> Any:
        return svc.connectors[cid]

    service = DiscoveryService(store, resolve=resolve, audit=svc.audit, model=svc.model)
    app.state.discovery = service
    binding = _Binding()

    # ---- binding an active mapping to the ask path ------------------------------------------
    def bind(connector_id: str) -> Any:
        def do(mc: MappedConnector, doc: MappingDoc) -> dict[str, Any]:
            sem = semantic_from_mapping(doc)
            need = {
                "customers": {"customer_id", "name"},
                "accounts": {"account_id"},
                "transactions": {"counterparty_id", "counterparty_name"},
            }
            canon = synthetic_model()
            missing = [
                f"{e}.{c}"
                for e, cols in need.items()
                for c in sorted(cols)
                if e not in sem.datasets or c not in sem.datasets[e].columns
            ]
            if set(canon.datasets) - set(sem.datasets) or missing or svc.vault is None:
                return {
                    "ask_bound": False,
                    "ask_reason": "the ask path needs customers, accounts and transactions, with "
                    + ", ".join(missing[:6] or sorted(set(canon.datasets) - set(sem.datasets))),
                }
            if binding.original is None:
                binding.original = (svc.sql, svc.semantic, svc.ask_live, svc.ask_replay)
            before = (svc.sql, svc.semantic, svc.ask_live, svc.ask_replay)
            try:
                from ella_domain import MemoryAudit

                specs = build_query_tools(mc)
                allow = set(QUERY_TOOLS)
                _register_tokens(mc, svc.vault)
                svc.sql, svc.semantic = mc, sem
                svc.ask_live = ToolRuntime(
                    specs, allow=allow, ledger=svc.ledger, audit=svc.audit, budget=ASK_BUDGET
                )
                svc.ask_replay = ToolRuntime(
                    specs,
                    allow=allow,
                    ledger=svc.ledger,
                    audit=MemoryAudit(),
                    replay=True,
                    budget=ASK_BUDGET,
                )
                mc.search(SearchRequest(dataset="customers", limit=1))
            except Exception as e:
                svc.sql, svc.semantic, svc.ask_live, svc.ask_replay = before
                return {"ask_bound": False, "ask_reason": f"binding failed: {type(e).__name__}"}
            binding.connector_id = connector_id
            return {"ask_bound": True}

        return do

    def unbind() -> None:
        if binding.original is not None:
            svc.sql, svc.semantic, svc.ask_live, svc.ask_replay = binding.original
            binding.original = None
            binding.connector_id = None

    for row in store.all_active():  # an approved, active mapping survives a restart
        try:
            got = service.mapped(row["connector_id"])
            if got is not None:
                bind(row["connector_id"])(*got)
        except Exception as e:
            log.warning(
                "discovery: could not rebind %s (%s)", row["connector_id"], type(e).__name__
            )

    shadow = install_shadow(
        app, svc, service, as_investigator=as_investigator, as_admin=as_admin, as_viewer=as_viewer,
        bind=bind, unbind_for=lambda cid: unbind if binding.connector_id == cid else None,
        ask_connector_id=lambda: binding.connector_id,
    )  # fmt: skip

    # ---- runs --------------------------------------------------------------------------------
    @app.post("/discovery/runs", status_code=202)
    def create_run(body: RunCreate, who: Principal = as_admin) -> dict[str, Any]:
        scope = ScopeSpec(
            datasets=body.datasets,
            kinds=body.kinds,
            sensitive_terms=body.sensitive_terms,
            as_of=body.as_of,
        )
        try:
            return service.create_run(
                body.connector_id,
                scope,
                who.subject,
                body.limits,
                base_version=body.base_version,
                background=not body.wait,
                use_model=body.use_model,
            )
        except DiscoveryError as e:
            raise _fail(e) from e

    @app.get("/discovery/runs")
    def list_runs(
        connector_id: str | None = Query(None), who: Principal = as_investigator
    ) -> list[dict[str, Any]]:
        return [
            {
                k: r[k]
                for k in (
                    "run_id",
                    "connector_id",
                    "created_by",
                    "created_at",
                    "status",
                    "finished_at",
                )
            }
            for r in store.list_runs(connector_id)
        ]

    @app.get("/discovery/runs/{run_id}")
    def get_run(run_id: str, who: Principal = as_investigator) -> dict[str, Any]:
        try:
            out = service.status(run_id)
            if out["status"] == "done":
                res = service.result(run_id)
                out["stats"] = res.stats
                out["privilege"] = res.privilege
                out["qa"] = service.run(run_id).get("qa")
            return out
        except DiscoveryError as e:
            raise _fail(e) from e

    @app.post("/discovery/runs/{run_id}/cancel")
    def cancel_run(run_id: str, who: Principal = as_admin) -> dict[str, Any]:
        try:
            service.run(run_id)
        except DiscoveryError as e:
            raise _fail(e) from e
        service.cancel(run_id, who.subject)
        return {"run_id": run_id, "cancel_requested": True}

    @app.get("/discovery/runs/{run_id}/overview")
    def overview(run_id: str, who: Principal = as_investigator) -> dict[str, Any]:
        try:
            r = service.result(run_id)
        except DiscoveryError as e:
            raise _fail(e) from e
        return {
            "objects": [o.model_dump(mode="json") for o in r.objects],
            "entities": [e.model_dump(mode="json") for e in r.entities],
            "volume": r.volume.model_dump(mode="json"),
            "profiles": {
                n: {
                    **p.model_dump(mode="json", exclude={"columns"}),
                    "columns": {
                        c: cp.model_dump(mode="json", exclude={"sketch"})
                        for c, cp in p.columns.items()
                    },
                }
                for n, p in r.profiles.items()
            },
            "keys": [k.model_dump(mode="json") for k in r.keys],
            "joins": [j.model_dump(mode="json") for j in r.joins],
            "links": [lk.model_dump(mode="json") for lk in r.links],
            "codes": [c.model_dump(mode="json") for c in r.codes],
            "assumptions": r.assumptions,
            "open_items": r.open_items,
            "gaps": r.gaps,
            "llm": r.llm,
            "privilege": r.privilege,
            "stats": r.stats,
            "query_log": [q.model_dump(mode="json") for q in r.query_log],
        }

    # ---- review ------------------------------------------------------------------------------
    @app.get("/discovery/runs/{run_id}/proposals")
    def proposals(
        run_id: str,
        needs_you: bool | None = Query(None),
        status: str | None = Query(None),
        object: str | None = Query(None),
        who: Principal = as_investigator,
    ) -> list[dict[str, Any]]:
        try:
            return service.proposals(run_id, needs_you=needs_you, status=status, obj=object)
        except DiscoveryError as e:
            raise _fail(e) from e

    @app.post("/discovery/runs/{run_id}/decisions")
    def decide(run_id: str, body: DecisionBody, who: Principal = as_investigator) -> dict[str, Any]:
        try:
            return service.decide(
                run_id,
                body.key,
                body.action,
                who.subject,
                target=body.target,
                transform=body.transform,
                note=body.note,
            )
        except DiscoveryError as e:
            raise _fail(e) from e

    @app.post("/discovery/runs/{run_id}/bulk-accept")
    def bulk(run_id: str, body: BulkBody, who: Principal = as_investigator) -> dict[str, Any]:
        try:
            return service.bulk_accept(
                run_id, who.subject, min_confidence=body.min_confidence, qa_size=body.qa_size
            )
        except DiscoveryError as e:
            raise _fail(e) from e

    @app.post("/discovery/runs/{run_id}/qa/confirm")
    def qa_confirm(run_id: str, who: Principal = as_investigator) -> dict[str, Any]:
        try:
            return service.confirm_qa(run_id, who.subject)
        except DiscoveryError as e:
            raise _fail(e) from e

    @app.get("/discovery/runs/{run_id}/draft")
    def draft(run_id: str, who: Principal = as_investigator) -> Response:
        from ella_discovery import to_yaml

        try:
            return Response(to_yaml(service.draft(run_id)), media_type="application/yaml")
        except DiscoveryError as e:
            raise _fail(e) from e

    @app.get("/discovery/runs/{run_id}/diff")
    def diff(
        run_id: str,
        against: str | None = Query(None, max_length=40),
        who: Principal = as_investigator,
    ) -> dict[str, Any]:
        try:
            return service.diff(run_id, against)
        except DiscoveryError as e:
            raise _fail(e) from e

    @app.post("/discovery/runs/{run_id}/approve")
    def approve(run_id: str, body: ApproveBody, who: Principal = as_investigator) -> dict[str, Any]:
        if not who.is_approver:
            svc.audit.record(
                "auth.forbidden",
                {"subject": who.subject, "needs": "approver", "path": "discovery.approve"},
            )
            raise HTTPException(403, "approver role required")
        try:
            return service.approve(run_id, who.subject, body.note)
        except DiscoveryError as e:
            if e.status == 403:
                svc.audit.record(
                    "discovery.approval_refused",
                    {"run_id": run_id, "by": who.subject, "reason": "four eyes"},
                )
            raise _fail(e) from e

    # ---- reports -----------------------------------------------------------------------------
    @app.get("/discovery/runs/{run_id}/coverage")
    def coverage(
        run_id: str, basis: str = Query("draft"), who: Principal = as_investigator
    ) -> dict[str, Any]:
        try:
            return service.coverage(run_id, basis)
        except DiscoveryError as e:
            raise _fail(e) from e

    @app.get("/discovery/runs/{run_id}/dictionary")
    def dictionary(
        run_id: str,
        format: str = Query("json", pattern="^(json|csv)$"),
        who: Principal = as_investigator,
    ) -> Response:
        from ella_discovery.reports import DICT_COLUMNS

        try:
            rows = service.dictionary_rows(run_id)
        except DiscoveryError as e:
            raise _fail(e) from e
        svc.audit.record(
            "discovery.export",
            {"run_id": run_id, "kind": "dictionary", "rows": len(rows), "by": who.subject},
        )
        if format == "csv":
            return Response(
                to_csv(DICT_COLUMNS, rows),
                media_type="text/csv",
                headers={"Content-Disposition": f'attachment; filename="{run_id}-dictionary.csv"'},
            )
        import json

        return Response(json.dumps({"run_id": run_id, "rows": rows}), media_type="application/json")

    @app.get("/discovery/runs/{run_id}/dq")
    def dq(
        run_id: str,
        format: str = Query("json", pattern="^(json|csv)$"),
        who: Principal = as_investigator,
    ) -> Response:
        from ella_discovery.reports import DQ_COLUMNS

        try:
            rep = service.dq(run_id)
        except DiscoveryError as e:
            raise _fail(e) from e
        svc.audit.record(
            "discovery.export",
            {"run_id": run_id, "kind": "dq", "rows": len(rep["rows"]), "by": who.subject},
        )
        if format == "csv":
            return Response(
                to_csv(DQ_COLUMNS, rep["rows"]),
                media_type="text/csv",
                headers={"Content-Disposition": f'attachment; filename="{run_id}-dq.csv"'},
            )
        import json

        return Response(json.dumps(rep), media_type="application/json")

    # ---- versions, activation, drift ----------------------------------------------------------
    @app.get("/discovery/connectors/{connector_id}/versions")
    def versions(connector_id: str, who: Principal = as_investigator) -> list[dict[str, Any]]:
        return service.versions(connector_id)

    @app.get("/discovery/connectors/{connector_id}/versions/{version}")
    def version_yaml(connector_id: str, version: str, who: Principal = as_investigator) -> Response:
        try:
            return Response(
                service.version_yaml(connector_id, version), media_type="application/yaml"
            )
        except DiscoveryError as e:
            raise _fail(e) from e

    @app.post("/discovery/connectors/{connector_id}/versions/{version}/activate")
    def activate(connector_id: str, version: str, who: Principal = as_admin) -> dict[str, Any]:
        """Bind a version straight to the ask path, with no shadow period. Refused when the
        deployment requires shadow (ELLA_SHADOW_REQUIRED); the release routes are the way in."""
        if svc.settings.shadow_required:
            raise HTTPException(
                409,
                "this deployment requires a shadow period: create a release for this version, "
                "start shadow, and promote it once its report passes",
            )
        try:
            out = service.activate(connector_id, version, who.subject, bind(connector_id))
        except DiscoveryError as e:
            raise _fail(e) from e
        shadow.record_direct_activation(
            connector_id, version, who.subject, privilege_view(svc.connectors[connector_id])
        )
        return out

    @app.post("/discovery/connectors/{connector_id}/deactivate")
    def deactivate(connector_id: str, who: Principal = as_admin) -> dict[str, Any]:
        try:
            out = service.deactivate(
                connector_id, who.subject, unbind if binding.connector_id == connector_id else None
            )
        except DiscoveryError as e:
            raise _fail(e) from e
        shadow.record_direct_deactivation(connector_id, who.subject)
        return out

    @app.post("/discovery/connectors/{connector_id}/drift")
    def drift(connector_id: str, who: Principal = as_admin) -> dict[str, Any]:
        try:
            return service.check_drift(connector_id, who.subject).model_dump(mode="json")
        except DiscoveryError as e:
            raise _fail(e) from e

    @app.get("/discovery/connectors/{connector_id}/drift")
    def drift_reports(connector_id: str, who: Principal = as_investigator) -> list[dict[str, Any]]:
        return store.drift_reports(connector_id)

    @app.get("/discovery/links")
    def links(a: str, b: str, who: Principal = as_investigator) -> list[dict[str, Any]]:
        try:
            return service.cross_links(a, b)
        except DiscoveryError as e:
            raise _fail(e) from e

    return service
