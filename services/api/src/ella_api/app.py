"""FastAPI app. Read-only toward sources; writes only to the assistant's own stores.

Every route except `/healthz` requires a principal. The service does not start without an
authentication method unless ELLA_INSECURE_DEV=1 is set (see auth.py).
"""

from __future__ import annotations

import contextlib
import logging
import threading
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from ella_connector_sdk import (
    GetRequest,
    PermissionDenied,
    PrivilegeFinding,
    PrivilegeStatus,
    SearchRequest,
    WriteCapabilityDetected,
)
from ella_domain import MemoryAudit, canonical_json, sha256_hex
from ella_llm import ChatModelPort
from ella_orchestration import LeakError, TriageConfig, TriageError, run_triage
from ella_orchestration.tokens import FIELD_KINDS, TokenVault
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from .auth import (
    Authenticator,
    Principal,
    RequireRole,
    build_authenticator,
)
from .deps import Services, build_services
from .settings import Settings

log = logging.getLogger("ella.api")

AS_VIEWER = Depends(RequireRole("viewer"))
AS_INVESTIGATOR = Depends(RequireRole("investigator"))
AS_ADMIN = Depends(RequireRole("admin"))

# Fields shown only in the raw view: identifiers and the free-text narrative.
_RAW_ONLY = ("narrative",)
_ID_FIELDS = {k: v for k, v in FIELD_KINDS.items() if k in {"customer_id", "account_id"}}


class AckBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=3, max_length=500)
    privileges: list[str]  # exactly what is being acknowledged, as shown by GET /connectors
    ttl_days: int | None = Field(default=None, ge=1, le=365)


def _connector_view(cid: str, st: PrivilegeStatus, *, detail: bool) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": cid,
        "state": st.state,
        "write_access": st.write_access,
        "verified": st.verified,
        "banner": st.banner,
        "acknowledged_by": st.acknowledged_by,
        "acknowledged_at": st.acknowledged_at.isoformat() if st.acknowledged_at else None,
        "expires_at": st.expires_at.isoformat() if st.expires_at else None,
    }
    if detail:  # what exactly the account can do is for administrators
        out["privileges"] = list(st.privileges)
        out["reason"] = st.reason
    return out


def minimise_alerts(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pseudonymise identifiers and drop the narrative. Pseudonyms hold within one response."""
    vault = TokenVault()
    vault.register_rows(rows, _ID_FIELDS)
    out = []
    for r in rows:
        m = {k: v for k, v in r.items() if k not in _RAW_ONLY}
        for f in _ID_FIELDS:
            if isinstance(m.get(f), str):
                m[f] = vault.token(_ID_FIELDS[f], m[f])
        out.append(m)
    return out


def create_app(
    settings: Settings | None = None,
    model: ChatModelPort | None = None,
    authenticator: Authenticator | None = None,
) -> FastAPI:
    cfg = settings or Settings.from_env()
    # Fail closed before anything else is built.
    auth = authenticator or build_authenticator(
        tokens=cfg.auth_tokens,
        jwt_issuer=cfg.jwt_issuer,
        jwt_audience=cfg.jwt_audience,
        jwt_jwks_url=cfg.jwt_jwks_url,
        jwt_role_claim=cfg.jwt_role_claim,
        insecure_dev=cfg.insecure_dev,
    )
    svc: Services = build_services(cfg, model)
    stop = threading.Event()

    def recheck_loop() -> None:
        while not stop.wait(cfg.privilege_recheck_s):
            for cid, c in svc.connectors.items():
                try:
                    c.recheck()
                except WriteCapabilityDetected:
                    log.warning("%s: recheck found unacknowledged write access", cid)
                except Exception:
                    log.exception("%s: recheck failed", cid)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if cfg.privilege_recheck_s > 0:
            threading.Thread(target=recheck_loop, name="privilege-recheck", daemon=True).start()
        try:
            yield
        finally:
            stop.set()

    insecure = cfg.insecure_dev and authenticator is None
    app = FastAPI(
        title="ELLA triage (Phase 0 slice)",
        version="0.0.1",
        lifespan=lifespan,
        # The schema pages would be unauthenticated routes.
        docs_url="/docs" if insecure else None,
        redoc_url=None,
        openapi_url="/openapi.json" if insecure else None,
    )
    app.state.services = svc

    @app.exception_handler(WriteCapabilityDetected)
    def _blocked(_: Request, __: WriteCapabilityDetected) -> JSONResponse:
        return JSONResponse(
            {"detail": "a data source has write access that no administrator has acknowledged"},
            status_code=503,
        )

    app.state.authenticator = auth

    @app.get("/healthz")
    def healthz() -> dict[str, str]:  # liveness only: no data, no credentials needed
        return {"status": "ok"}

    @app.get("/alerts")
    def alerts(
        view: str = Query("minimised", pattern="^(minimised|raw)$"),
        who: Principal = AS_VIEWER,
    ) -> list[dict[str, Any]]:
        """Read-only mirror of the TM feed. Minimised by default; raw needs the investigator role."""
        rows = svc.files.search(SearchRequest(dataset="alerts", limit=1000)).rows
        if view == "minimised":
            return minimise_alerts(rows)
        if not who.at_least("investigator"):
            svc.audit.record("alerts.raw_denied", {"subject": who.subject})
            raise HTTPException(403, "raw alert fields need the investigator role")
        svc.audit.record(
            "alerts.raw_read",
            {"subject": who.subject, "roles": sorted(who.roles), "rows": len(rows)},
        )
        return rows

    @app.post("/triage/{alert_id}")
    def triage(alert_id: str, who: Principal = AS_INVESTIGATOR) -> dict[str, Any]:
        if not svc.files.get(GetRequest(dataset="alerts", key=alert_id)).rows:
            raise HTTPException(404, "alert not found")
        run_id = uuid.uuid4().hex
        tcfg = TriageConfig(max_repair_rounds=svc.settings.max_repair_rounds)
        inputs = {
            "alert_id": alert_id,
            "max_repair_rounds": tcfg.max_repair_rounds,
            "model_id": svc.model.model_id,
            "prompt_version": tcfg.prompt_version,
        }
        svc.audit.record("triage.started", {"run_id": run_id, "by": who.subject, **inputs})
        try:
            out = run_triage(
                alert_id,
                run_id,
                tools=svc.live_tools,
                model=svc.model,
                audit=svc.audit,
                config=tcfg,
            )
        except TriageError as e:
            raise HTTPException(422, str(e)) from e
        except LeakError as e:
            svc.audit.record("leak.blocked", {"run_id": run_id})
            raise HTTPException(500, "outbound payload blocked by the leak scanner") from e
        svc.runs.add(run_id, alert_id, inputs, out, who.subject)
        svc.audit.record(
            "triage.finished",
            {
                "run_id": run_id,
                "status": out["status"],
                "disposition": out["recommendation"]["disposition"],
            },
        )
        return out

    def own_run(run_id: str, who: Principal) -> dict[str, Any]:
        rec = svc.runs.get(run_id)
        # Someone else's run looks the same as a missing one, so ids cannot be probed.
        if rec is None or not (who.is_admin or rec["created_by"] == who.subject):
            if rec is not None:
                svc.audit.record(
                    "auth.forbidden", {"subject": who.subject, "path": "runs", "run_id": run_id}
                )
            raise HTTPException(404, "run not found")
        return rec

    @app.get("/runs/{run_id}")
    def get_run(run_id: str, who: Principal = AS_INVESTIGATOR) -> dict[str, Any]:
        rec = own_run(run_id, who)
        rec.pop("output_text")
        return rec

    @app.get("/runs/{run_id}/replay")
    def replay(run_id: str, who: Principal = AS_INVESTIGATOR) -> dict[str, Any]:
        """Re-run from the stored snapshots with the pinned model and prompt, and compare bytes."""
        rec = own_run(run_id, who)
        inputs = rec["inputs"]
        if (
            inputs["model_id"] != svc.model.model_id
            or inputs["prompt_version"] != TriageConfig().prompt_version
        ):
            raise HTTPException(409, "pinned model or prompt version is not available for replay")
        try:
            again = run_triage(
                inputs["alert_id"],
                run_id,
                tools=svc.replay_tools,
                model=svc.model,
                audit=MemoryAudit(),
                config=TriageConfig(
                    max_repair_rounds=inputs["max_repair_rounds"],
                    prompt_version=inputs["prompt_version"],
                ),
            )
        except TriageError as e:
            svc.audit.record("run.replay_failed", {"run_id": run_id, "error": str(e)})
            raise HTTPException(422, f"replay failed: {e}") from e
        text = canonical_json(again)
        match = text == rec["output_text"]
        svc.audit.record(
            "run.replayed",
            {
                "run_id": run_id,
                "by": who.subject,
                "match": match,
                "output_sha256": sha256_hex(text),
            },
        )
        if not match:
            raise HTTPException(
                409,
                {
                    "run_id": run_id,
                    "match": False,
                    "stored": rec["output_sha256"],
                    "replayed": sha256_hex(text),
                },
            )
        return {"run_id": run_id, "match": True, "output_sha256": rec["output_sha256"]}

    @app.get("/connectors")
    def connectors(who: Principal = AS_VIEWER) -> list[dict[str, Any]]:
        """Connector health. The write-access warning stays here for as long as it is true."""
        return [
            _connector_view(cid, c.status, detail=who.is_admin)
            for cid, c in sorted(svc.connectors.items())
        ]

    @app.post("/connectors/{connector_id}/privilege-acknowledgement")
    def acknowledge(connector_id: str, body: AckBody, who: Principal = AS_ADMIN) -> dict[str, Any]:
        conn = svc.connectors.get(connector_id)
        if conn is None:
            raise HTTPException(404, "connector not found")
        with contextlib.suppress(WriteCapabilityDetected):
            conn.recheck()  # look again now; acknowledge what is true, not what was cached
        st = conn.status
        if not st.write_access:
            raise HTTPException(409, "the account has no write access; nothing to acknowledge")
        if sorted(body.privileges) != sorted(st.privileges):
            raise HTTPException(
                409,
                {"detail": "privileges differ from the current finding", "current": st.privileges},
            )
        try:
            svc.gate.acknowledge(
                PrivilegeFinding(
                    connector_id=connector_id, privileges=tuple(sorted(st.privileges))
                ),
                actor=who.subject,
                roles=who.roles,
                reason=body.reason,
                ttl_days=body.ttl_days,
            )
        except PermissionDenied as e:
            raise HTTPException(403, str(e)) from e
        try:
            conn.recheck()
        except WriteCapabilityDetected as e:
            raise HTTPException(409, "the finding changed while acknowledging") from e
        return _connector_view(connector_id, conn.status, detail=True)

    return app


def app_factory() -> FastAPI:
    return create_app()
