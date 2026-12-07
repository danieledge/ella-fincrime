"""Shadow mode and release routes: draft, shadow, live, retired.

Roles: an administrator creates a release from an approved mapping version, starts and ends
shadow and retires a release. An investigator reads releases, reports and comparisons. Promotion
to live needs the approver role, and the service refuses the author of the mapping and anyone
who reviewed it. Every action is audited by the service. Reports hold masked examples only.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from typing import Any

from ella_connector_sdk import ReadOnlyConnector, WriteCapabilityDetected
from ella_discovery import (
    DiscoveryService,
    Gates,
    MappedConnector,
    MappingDoc,
    Reference,
    ShadowError,
    ShadowService,
    ShadowStore,
)
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from .auth import Principal
from .deps import Services
from .grants import masked_grants


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReleaseCreate(_Body):
    connector_id: str = Field(min_length=1, max_length=120)
    version: str = Field(min_length=1, max_length=40)
    note: str = Field(default="", max_length=500)


class StartBody(_Body):
    sample_rate: float | None = Field(default=None, gt=0, le=1)
    min_compared: int | None = Field(default=None, ge=1, le=100000)
    min_agreement: float | None = Field(default=None, ge=0.5, le=1.0)
    max_shadow_error_rate: float | None = Field(default=None, ge=0, le=1)
    max_cost_ratio: float | None = Field(default=None, ge=1, le=1000)
    max_latency_ratio: float | None = Field(default=None, ge=1, le=1000)


class RateBody(_Body):
    sample_rate: float = Field(ge=0, le=1)


class PromoteBody(_Body):
    note: str = Field(default="", max_length=500)


class RetireBody(_Body):
    reason: str = Field(min_length=3, max_length=500)


def _fail(e: ShadowError) -> HTTPException:
    return HTTPException(e.status, str(e))


def privilege_view(conn: ReadOnlyConnector) -> dict[str, Any]:
    """What was true of the source's account at this moment, for the release record.

    Release records are readable by investigators, so the snapshot keeps the
    fingerprint and masked grants only. Raw grant text and the administrator's
    acknowledgement reason stay behind the admin-only privilege routes."""
    with contextlib.suppress(WriteCapabilityDetected):
        conn.recheck()
    st = conn.status
    return {
        "state": st.state,
        "write_access": st.write_access,
        "grant_count": len(st.privileges),
        "grants": masked_grants(st.privileges),
        "fingerprint": st.fingerprint,
        "acknowledged_by": st.acknowledged_by,
        "acknowledged_at": st.acknowledged_at.isoformat() if st.acknowledged_at else None,
        "expires_at": st.expires_at.isoformat() if st.expires_at else None,
        "verified": st.verified,
    }


def install_shadow(
    app: FastAPI,
    svc: Services,
    discovery: DiscoveryService,
    *,
    as_investigator: Any,
    as_admin: Any,
    as_viewer: Any,
    bind: Callable[[str], Any],
    unbind_for: Callable[[str], Callable[[], None] | None],
    ask_connector_id: Callable[[], str | None],
) -> ShadowService:
    cfg = svc.settings
    store = ShadowStore(cfg.store_dir / "shadow.sqlite")

    def reference(connector_id: str) -> Reference:
        # The path users get today. If an active mapping serves asks it is "live"; otherwise the
        # source the ask path was built on is the oracle. A mapping over that same source is still
        # a fair comparison: the mapped read goes through the reviewed mapping, the oracle read
        # asks the source for the canonical names directly.
        cur = svc.sql
        if cur is None:
            return Reference("none")
        return Reference("live" if ask_connector_id() else "oracle", cur)

    shadow = ShadowService(
        store,
        discovery,
        audit=svc.audit,
        resolve=lambda cid: svc.connectors[cid],
        privilege=lambda cid: privilege_view(svc.connectors[cid]),
        reference=reference,
        floors=Gates(min_compared=cfg.shadow_min_compared, min_agreement=cfg.shadow_min_agreement),
        default_rate=cfg.shadow_sample_rate,
        queue_size=cfg.shadow_queue,
    )
    svc.shadow = shadow
    app.state.shadow = shadow

    def connector_known(cid: str) -> None:
        if cid not in svc.connectors:
            raise HTTPException(404, "connector not found")

    @app.get("/shadow/policy", tags=["shadow"])
    def policy(who: Principal = as_viewer) -> dict[str, Any]:
        return {**shadow.policy(), "required": cfg.shadow_required}

    @app.get("/shadow/releases", tags=["shadow"])
    def releases(
        connector_id: str | None = Query(None), who: Principal = as_investigator
    ) -> list[dict[str, Any]]:
        return shadow.listing(connector_id)

    @app.post("/shadow/releases", status_code=201, tags=["shadow"])
    def create(body: ReleaseCreate, who: Principal = as_admin) -> dict[str, Any]:
        connector_known(body.connector_id)
        try:
            return shadow.create(body.connector_id, body.version, who.subject, body.note)
        except ShadowError as e:
            raise _fail(e) from e

    @app.get("/shadow/releases/{release_id}", tags=["shadow"])
    def release(release_id: str, who: Principal = as_investigator) -> dict[str, Any]:
        try:
            return shadow.view(release_id, with_report=True)
        except ShadowError as e:
            raise _fail(e) from e

    @app.post("/shadow/releases/{release_id}/start", tags=["shadow"])
    def start(release_id: str, body: StartBody, who: Principal = as_admin) -> dict[str, Any]:
        floor = shadow.floors
        g = Gates(
            min_compared=body.min_compared or floor.min_compared,
            min_agreement=body.min_agreement or floor.min_agreement,
            max_shadow_error_rate=(
                floor.max_shadow_error_rate
                if body.max_shadow_error_rate is None
                else body.max_shadow_error_rate
            ),
            max_cost_ratio=body.max_cost_ratio or floor.max_cost_ratio,
            max_latency_ratio=body.max_latency_ratio or floor.max_latency_ratio,
        )
        try:
            return shadow.start(release_id, who.subject, sample_rate=body.sample_rate, gates=g)
        except ShadowError as e:
            raise _fail(e) from e

    @app.post("/shadow/releases/{release_id}/rate", tags=["shadow"])
    def rate(release_id: str, body: RateBody, who: Principal = as_admin) -> dict[str, Any]:
        try:
            return shadow.set_rate(release_id, body.sample_rate, who.subject)
        except ShadowError as e:
            raise _fail(e) from e

    @app.get("/shadow/releases/{release_id}/report", tags=["shadow"])
    def report(release_id: str, who: Principal = as_investigator) -> dict[str, Any]:
        try:
            shadow.get(release_id)
            shadow.wait_idle(2.0)  # let comparisons already queued land first
            return shadow.report(release_id)
        except ShadowError as e:
            raise _fail(e) from e

    @app.get("/shadow/releases/{release_id}/comparisons", tags=["shadow"])
    def comparisons(
        release_id: str,
        outcome: str | None = Query(None, pattern="^(agree|disagree|reference_error)$"),
        limit: int = Query(50, ge=1, le=200),
        offset: int = Query(0, ge=0),
        who: Principal = as_investigator,
    ) -> list[dict[str, Any]]:
        try:
            shadow.get(release_id)
        except ShadowError as e:
            raise _fail(e) from e
        return store.comparisons(release_id, outcome=outcome, limit=limit, offset=offset)

    @app.get("/shadow/releases/{release_id}/reports", tags=["shadow"])
    def stored_reports(release_id: str, who: Principal = as_investigator) -> list[dict[str, Any]]:
        try:
            shadow.get(release_id)
        except ShadowError as e:
            raise _fail(e) from e
        return [
            {"report_id": r["report_id"], "at": r["at"], "by": r["by"], "sha256": r["sha256"],
             "passing": r["body"]["passing"], "compared": r["body"]["queries"]["compared"],
             "agreement": r["body"]["agreement"]["rate"]}
            for r in store.reports(release_id)
        ]  # fmt: skip

    @app.post("/shadow/releases/{release_id}/promote", tags=["shadow"])
    def promote(
        release_id: str, body: PromoteBody, who: Principal = as_investigator
    ) -> dict[str, Any]:
        rel = store.release(release_id)
        if rel is None:
            raise HTTPException(404, "no such release")
        shadow.wait_idle(5.0)  # the report is read after the comparisons already queued are done
        bind_fn: Callable[[MappedConnector, MappingDoc], dict[str, Any]] = bind(rel["connector_id"])
        try:
            return shadow.promote(
                release_id, who.subject, is_approver=who.is_approver, note=body.note, bind=bind_fn
            )
        except ShadowError as e:
            if e.status == 403:
                svc.audit.record(
                    "auth.forbidden",
                    {"subject": who.subject, "needs": "approver, not the author",
                     "path": "shadow.promote"},
                )  # fmt: skip
            raise _fail(e) from e

    @app.post("/shadow/releases/{release_id}/retire", tags=["shadow"])
    def retire(release_id: str, body: RetireBody, who: Principal = as_admin) -> dict[str, Any]:
        rel = store.release(release_id)
        if rel is None:
            raise HTTPException(404, "no such release")
        try:
            return shadow.retire(
                release_id, who.subject, body.reason, unbind_for(rel["connector_id"])
            )
        except ShadowError as e:
            raise _fail(e) from e

    return shadow
