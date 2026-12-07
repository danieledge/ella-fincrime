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
from datetime import date
from typing import Any

from ella_concepts import (
    AssumptionRefused,
    ConceptDef,
    ConceptError,
    ConceptVersion,
    GovernanceError,
    concept_from_yaml,
    refuse_assumptions,
)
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
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from .asksvc import AskConflict, AskNotFound, AskService, AskUnavailable, actor_of
from .auth import (
    Authenticator,
    Principal,
    RequireRole,
    build_authenticator,
)
from .csvsafe import to_csv
from .deps import Services, build_services
from .discovery_routes import install_discovery
from .explore_routes import install_exploration
from .exploresvc import ExploreService, ModelFactory
from .freetext import FREE_TEXT_CHANGED, notice_view, policy_changed
from .governance import install_governance
from .grants import masked_grants
from .inv_routes import install_investigations
from .invstore import InvestigationStore
from .knowledge_routes import install as install_knowledge
from .schemas import (
    STREAM_EVENT_ADAPTER,
    AlertRow,
    AskResult,
    ConnectorView,
    HandleMetaView,
    HandleRowsPage,
    WhoAmI,
)
from .scrub import VaultScrubber, may_see_raw
from .settings import Settings
from .triage_routes import install_triage_extras
from .workbench import install, model_tier

log = logging.getLogger("ella.api")

AS_VIEWER = Depends(RequireRole("viewer"))
AS_INVESTIGATOR = Depends(RequireRole("investigator"))
AS_ADMIN = Depends(RequireRole("admin"))

# Fields shown only in the raw view: identifiers and the free-text narrative.
_RAW_ONLY = ("narrative",)
_ID_FIELDS = {k: v for k, v in FIELD_KINDS.items() if k in {"customer_id", "account_id"}}


class RevokeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=3, max_length=500)


class AckBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=3, max_length=500)
    privileges: list[str]  # exactly what is being acknowledged, as shown by GET /connectors
    ttl_days: int | None = Field(default=None, ge=1, le=365)


class AskBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=3, max_length=1000)
    previous_run_id: str | None = Field(default=None, max_length=64)
    allow_assumptions: bool = False
    stream: bool = False


class RespondBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    interrupt_id: str = Field(max_length=40)
    choice: str | bool = ""
    definition: dict[str, Any] | None = None
    stream: bool = False


class ConceptBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope: str = Field(default="personal", pattern="^(personal|shared)$")
    yaml: str | None = Field(default=None, max_length=20000)
    definition: dict[str, Any] | None = None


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
        "fingerprint": st.fingerprint,
        "grant_count": len(st.privileges),
    }
    if detail:  # what exactly the account can do is for administrators
        out["privileges"] = list(st.privileges)
        out["grants"] = masked_grants(st.privileges)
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
    ask_model: ChatModelPort | None = None,
    explore_model_factory: ModelFactory | None = None,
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
        jwks_max_stale_s=cfg.jwt_jwks_max_stale_s,
    )
    svc: Services = build_services(cfg, model, ask_model)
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
    scrubber = VaultScrubber(svc.vault)
    app.state.scrubber = scrubber
    explore = ExploreService(svc, explore_model_factory) if cfg.explore_enabled else None
    app.state.explore = explore

    def audit_raw(kind: str, who: Principal, **detail: Any) -> None:
        svc.audit.record(kind, {"subject": who.subject, "roles": sorted(who.roles), **detail})

    def raw_or_masked(view: str, who: Principal, denied_kind: str, **detail: Any) -> bool:
        """True when this call may see raw values. Asking for raw without the role is a 403."""
        if view != "raw":
            return False
        if not may_see_raw(who):
            audit_raw(denied_kind, who, **detail)
            raise HTTPException(403, "raw values need the investigator role")
        return True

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

    @app.get("/alerts", response_model=list[AlertRow], tags=["alerts"])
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

    def do_triage(alert_id: str, who: Principal, from_handle: list[str]) -> dict[str, Any]:
        sources = [own_handle(h, who) for h in from_handle]
        try:
            refuse_assumptions(sources, use="a triage recommendation")
        except AssumptionRefused as e:
            svc.audit.record(
                "triage.refused_assumption",
                {"alert_id": alert_id, "by": who.subject, "handles": from_handle},
            )
            raise HTTPException(409, str(e)) from e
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
        vault = svc.new_triage_vault()
        try:
            out = run_triage(
                alert_id,
                run_id,
                tools=svc.live_tools,
                model=svc.model,
                audit=svc.audit,
                config=tcfg,
                inputs_from=sources,
                vault=vault,
            )
        except TriageError as e:
            raise HTTPException(422, str(e)) from e
        except LeakError as e:
            svc.audit.record("leak.blocked", {"run_id": run_id})
            raise HTTPException(500, "outbound payload blocked by the leak scanner") from e
        svc.runs.add(run_id, alert_id, inputs, out, who.subject)
        assert svc.work is not None  # noqa: S101
        svc.work.put_tokens(run_id, vault.export())  # so the evidence view uses the claims' tokens
        svc.audit.record(
            "triage.finished",
            {
                "run_id": run_id,
                "status": out["status"],
                "disposition": out["recommendation"]["disposition"],
            },
        )
        return out

    @app.post("/triage/{alert_id}", tags=["triage"])
    def triage(
        alert_id: str,
        from_handle: list[str] = Query(default=[], max_length=10),  # noqa: B008
        who: Principal = AS_INVESTIGATOR,
    ) -> dict[str, Any]:
        """The full triage record, recommendation included. The web app uses `/run` instead."""
        out = do_triage(alert_id, who, from_handle)
        return {**out, "free_text_notice": notice_view(out.get("free_text"))}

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
        rec["free_text_notice"] = notice_view(rec["output"].get("free_text"))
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
                vault=svc.new_triage_vault(),  # today's gate, so a changed policy shows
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
            detail: dict[str, Any] = {
                "run_id": run_id, "match": False, "stored": rec["output_sha256"],
                "replayed": sha256_hex(text),
            }  # fmt: skip
            if svc.free_text and policy_changed(rec["output"].get("free_text"), svc.free_text.gate):
                detail["code"] = "free_text_policy_changed"
                detail["why"] = FREE_TEXT_CHANGED
            raise HTTPException(409, detail)
        return {
            "run_id": run_id, "match": True, "output_sha256": rec["output_sha256"],
            "free_text_notice": notice_view(rec["output"].get("free_text")),
        }  # fmt: skip

    @app.get(
        "/connectors",
        response_model=list[ConnectorView],
        response_model_exclude_unset=True,
        tags=["sources"],
    )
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

    @app.post("/connectors/{connector_id}/privilege-acknowledgement/revoke")
    def revoke_acknowledgement(
        connector_id: str, body: RevokeBody, who: Principal = AS_ADMIN
    ) -> dict[str, Any]:
        """Withdraw an acknowledgement. The connector is blocked again straight away."""
        conn = svc.connectors.get(connector_id)
        if conn is None:
            raise HTTPException(404, "connector not found")
        try:
            svc.gate.revoke(connector_id, actor=who.subject, roles=who.roles, reason=body.reason)
        except PermissionDenied as e:
            raise HTTPException(403, str(e)) from e
        except LookupError as e:
            raise HTTPException(409, str(e)) from e
        with contextlib.suppress(WriteCapabilityDetected):
            conn.recheck()  # blocked from here on; every verb fails closed
        return _connector_view(connector_id, conn.status, detail=True)

    @app.get("/whoami", response_model=WhoAmI, tags=["sources"])
    def whoami(who: Principal = AS_VIEWER) -> dict[str, Any]:
        """Who the token belongs to and what that person may do. The screens use it to show an
        action as unavailable; the server still refuses it."""
        return {
            "subject": who.subject,
            "roles": sorted(who.roles),
            "is_admin": who.is_admin,
            "is_approver": who.is_approver,
            "ack_default_days": cfg.privilege_ttl_days,
            "ack_max_days": 365,
        }

    # ---- ask, handles, concepts ----------------------------------------------------------
    def ask_service() -> AskService:
        try:
            return AskService(svc)
        except AskUnavailable as e:
            raise HTTPException(503, str(e)) from e

    def find_handle(handle_id: str, who: Principal) -> tuple[Any, Any]:
        """The caller's own handle and the store holding it. Exploration keeps its own."""
        stores = [s for s in (svc.handles, explore.handles if explore else None) if s is not None]
        if not stores:
            raise HTTPException(503, "the ask path is not available")
        for store in stores:
            meta = store.meta(handle_id)
            if meta is not None and (who.is_admin or meta.owner == who.subject):
                return store, meta
        raise HTTPException(404, "handle not found or expired")

    def own_handle(handle_id: str, who: Principal) -> Any:
        return find_handle(handle_id, who)[1]

    def handle_scrubber(store: Any) -> Any:
        return explore.vault if explore and store is explore.handles else scrubber

    def wants_stream(request: Request, flag: bool) -> bool:
        return flag or "text/event-stream" in request.headers.get("accept", "")

    @app.post("/ask", response_model=AskResult, tags=["ask"])
    def ask(body: AskBody, request: Request, who: Principal = AS_VIEWER) -> Any:
        """Ask a question. Compiled queries and typed values in the reply are masked for everyone;
        the raw form is `GET /ask/{run_id}?view=raw`, for investigators, and is audited."""
        a = ask_service()
        if wants_stream(request, body.stream):
            if body.previous_run_id:
                try:
                    a.own(body.previous_run_id, who)
                except AskNotFound:
                    raise HTTPException(404, "previous run not found") from None
            return StreamingResponse(
                a.stream(
                    who,
                    question=body.question,
                    previous_run_id=body.previous_run_id,
                    allow_assumptions=body.allow_assumptions,
                ),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-store"},
            )
        try:
            return scrubber.scrub(
                a.start(
                    who,
                    body.question,
                    previous_run_id=body.previous_run_id,
                    allow_assumptions=body.allow_assumptions,
                )
            )
        except AskNotFound:
            raise HTTPException(404, "previous run not found") from None
        except LeakError as e:  # pragma: no cover - the ask path raises TokenLeak instead
            raise HTTPException(500, str(e)) from e
        except Exception as e:
            if type(e).__name__ == "TokenLeak":
                raise HTTPException(500, "outbound payload blocked by the leak scanner") from e
            raise

    @app.get("/ask/{run_id}", tags=["ask"])
    def get_ask(
        run_id: str,
        view: str = Query("masked", pattern="^(masked|raw)$"),
        who: Principal = AS_VIEWER,
    ) -> dict[str, Any]:
        """The stored run. Masked unless an investigator asks for `view=raw`, which is audited."""
        try:
            rec = ask_service().own(run_id, who)
        except AskNotFound:
            raise HTTPException(404, "run not found") from None
        raw = raw_or_masked(view, who, "ask.raw_denied", run_id=run_id)
        body = {
            "run_id": run_id, "status": rec["status"], "segments": rec["seq"] + 1,
            "inputs": {k: v for k, v in rec["inputs"].items() if k != "previous"},
            "output": rec["output"], "output_sha256": rec["output_sha256"],
            "events": rec["events"], "view": "raw" if raw else "masked",
            "free_text_notice": notice_view(rec["output"].get("free_text")),
        }  # fmt: skip
        if not raw:
            return dict(scrubber.scrub(body))
        audit_raw("ask.raw_read", who, run_id=run_id, rows=0)
        return body

    @app.post("/ask/{run_id}/respond")
    def respond(
        run_id: str, body: RespondBody, request: Request, who: Principal = AS_VIEWER
    ) -> Any:
        a = ask_service()
        payload = body.model_dump(exclude={"stream"}, exclude_none=True)
        if wants_stream(request, body.stream):
            try:
                a.own(run_id, who)
            except AskNotFound:
                raise HTTPException(404, "run not found") from None
            return StreamingResponse(
                a.stream(who, run_id=run_id, body=payload),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-store"},
            )
        try:
            return scrubber.scrub(a.respond(who, run_id, payload))
        except AskNotFound:
            raise HTTPException(404, "run not found") from None
        except AskConflict as e:
            raise HTTPException(409, str(e)) from e

    @app.get("/ask/{run_id}/replay")
    def replay_ask(run_id: str, who: Principal = AS_VIEWER) -> dict[str, Any]:
        try:
            res = ask_service().replay(who, run_id)
        except AskNotFound:
            raise HTTPException(404, "run not found") from None
        except AskConflict as e:
            raise HTTPException(409, str(e)) from e
        if not res["match"]:
            raise HTTPException(409, res)
        return res

    @app.get("/handles/{handle_id}", response_model=HandleMetaView, tags=["handles"])
    def get_handle(
        handle_id: str,
        view: str = Query("masked", pattern="^(masked|raw)$"),
        who: Principal = AS_VIEWER,
    ) -> dict[str, Any]:
        """Handle summary and provenance. Compiled SQL and the query spec can hold raw values, so
        they are masked unless an investigator asks for `view=raw`, which is audited."""
        store, meta = find_handle(handle_id, who)
        raw = raw_or_masked(view, who, "handles.raw_denied", handle=handle_id)
        d: dict[str, Any] = meta.to_dict()
        d["view"] = "raw" if raw else "masked"
        if raw:
            audit_raw(
                "handles.raw_read", who, handle=handle_id, rows=0, run_id=meta.run_id,
                part="provenance",
            )  # fmt: skip
            return d
        d["provenance"] = handle_scrubber(store).scrub(d["provenance"])
        d["summary"] = handle_scrubber(store).scrub(d["summary"])
        return d

    @app.get("/handles/{handle_id}/rows", response_model=HandleRowsPage, tags=["handles"])
    def handle_rows(
        handle_id: str,
        offset: int = Query(0, ge=0),
        limit: int = Query(50, ge=1, le=200),
        sort: str | None = Query(None, max_length=70),
        view: str = Query("masked", pattern="^(masked|raw)$"),
        who: Principal = AS_VIEWER,
    ) -> dict[str, Any]:
        store, meta = find_handle(handle_id, who)
        raw = view == "raw"
        if raw and not who.at_least("investigator"):
            svc.audit.record("handles.raw_denied", {"subject": who.subject, "handle": handle_id})
            raise HTTPException(403, "raw values need the investigator role")
        try:
            page: dict[str, Any] = store.page(meta, offset=offset, limit=limit, sort=sort, raw=raw)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if raw:
            svc.audit.record(
                "handles.raw_read",
                {"subject": who.subject, "roles": sorted(who.roles), "handle": handle_id,
                 "rows": len(page["rows"]), "run_id": meta.run_id},
            )  # fmt: skip
        return page

    @app.get("/handles/{handle_id}/export")
    def export_handle(
        handle_id: str,
        format: str = Query("json", pattern="^(json|csv)$"),
        who: Principal = AS_INVESTIGATOR,
    ) -> Response:
        store, meta = find_handle(handle_id, who)
        try:
            refuse_assumptions([meta], use="an export")
        except AssumptionRefused as e:
            svc.audit.record(
                "export.refused_assumption", {"subject": who.subject, "handle": handle_id}
            )
            raise HTTPException(409, str(e)) from e
        rows = store.raw_rows(handle_id)
        svc.audit.record(
            "handles.export",
            {"subject": who.subject, "handle": handle_id, "rows": len(rows), "format": format},
        )
        if format == "json":
            return JSONResponse(rows)
        cols = [c["name"] for c in meta.schema]
        # Every field quoted; a cell a spreadsheet would run as a formula is neutralised.
        text = to_csv(cols, rows)
        return Response(text, media_type="text/csv")

    # concepts

    def definition_of(body: ConceptBody) -> ConceptDef:
        try:
            if body.yaml:
                return concept_from_yaml(body.yaml)
            if body.definition is not None:
                return ConceptDef.model_validate(body.definition)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        raise HTTPException(422, "give either yaml or definition")

    def registry() -> Any:
        if svc.registry is None:
            raise HTTPException(503, "the concept registry is not available")
        return svc.registry

    def concept_view(c: ConceptVersion, raw: bool = False) -> dict[str, Any]:
        """A concept as the API shows it. Definitions can name real values (a customer, a counterparty),
        so the masked form is the default, as for handles."""
        d = c.definition
        view = {
            "id": d.id, "version": c.version, "scope": c.scope, "status": c.status,
            "basis": c.basis, "label": d.label, "synonyms": d.synonyms, "entity": d.entity,
            "description": d.description, "parameters": [p.model_dump() for p in d.parameters],
            "expr": d.expr, "owner": d.owner, "author": c.author, "approved_by": c.approved_by,
            "approved_at": c.approved_at, "created_at": c.created_at,
            "effective_from": d.effective_from.isoformat() if d.effective_from else None,
            "effective_to": d.effective_to.isoformat() if d.effective_to else None,
            "citations": [x.model_dump() for x in d.citations],
            "tests": [t.model_dump() for t in d.tests], "examples": d.examples,
            "promoted_from": c.promoted_from,
        }  # fmt: skip
        return view if raw else dict(scrubber.scrub(view))

    def governed(fn: Any) -> Any:
        try:
            return fn()
        except GovernanceError as e:
            raise HTTPException(403, str(e)) from e
        except ConceptError as e:
            raise HTTPException(422, str(e)) from e

    @app.get("/concepts")
    def list_concepts(
        view: str = Query("masked", pattern="^(masked|raw)$"), who: Principal = AS_VIEWER
    ) -> list[dict[str, Any]]:
        raw = raw_or_masked(view, who, "concepts.raw_denied")
        out = [concept_view(c, raw) for c in registry().list_visible(actor_of(who))]
        if raw:
            audit_raw("concepts.raw_read", who, rows=len(out))
        return out

    @app.get("/concepts/{cid}")
    def get_concept(
        cid: str,
        scope: str = Query("shared", pattern="^(personal|shared)$"),
        version: int | None = Query(None, ge=1),
        view: str = Query("masked", pattern="^(masked|raw)$"),
        who: Principal = AS_VIEWER,
    ) -> dict[str, Any]:
        raw = raw_or_masked(view, who, "concepts.raw_denied", concept=cid)
        if raw:
            audit_raw("concepts.raw_read", who, concept=cid, rows=1)
        r = registry()
        a = actor_of(who)
        if version is None:
            vs = [c for c in r.list_visible(a) if c.definition.id == cid and c.scope == scope]
            if not vs:
                raise HTTPException(404, "concept not found")
            return concept_view(max(vs, key=lambda c: c.version), raw)
        cv = r.get(a, scope, cid, version)
        if cv is None:
            raise HTTPException(404, "concept not found")
        return concept_view(cv, raw)

    @app.post("/concepts", status_code=201)
    def create_concept(body: ConceptBody, who: Principal = AS_INVESTIGATOR) -> dict[str, Any]:
        d = definition_of(body)
        return concept_view(governed(lambda: registry().create_draft(actor_of(who), d, body.scope)))

    @app.post("/concepts/preview")
    def preview_concept(body: ConceptBody, who: Principal = AS_INVESTIGATOR) -> dict[str, Any]:
        d = definition_of(body)
        pv = governed(lambda: registry().preview(d, as_of=date.fromisoformat(svc.as_of)))
        return dict(scrubber.scrub({"count": pv.count, "text": pv.text, "params": pv.params,
                                    "tests": [t.__dict__ for t in pv.tests]}))  # fmt: skip

    @app.post("/concepts/{cid}/versions/{version}/submit")
    def submit_concept(cid: str, version: int, who: Principal = AS_INVESTIGATOR) -> dict[str, Any]:
        return concept_view(governed(lambda: registry().submit(actor_of(who), cid, version)))

    @app.post("/concepts/{cid}/versions/{version}/approve")
    def approve_concept(cid: str, version: int, who: Principal = AS_VIEWER) -> dict[str, Any]:
        return concept_view(governed(lambda: registry().approve(actor_of(who), cid, version)))

    @app.post("/concepts/{cid}/versions/{version}/request-changes")
    def return_concept(cid: str, version: int, who: Principal = AS_VIEWER) -> dict[str, Any]:
        return concept_view(
            governed(lambda: registry().request_changes(actor_of(who), cid, version))
        )

    @app.post("/concepts/{cid}/promote")
    def promote_concept(
        cid: str,
        version: int | None = Query(None, ge=1),
        owner: str = Query("", max_length=120),
        who: Principal = AS_INVESTIGATOR,
    ) -> dict[str, Any]:
        return concept_view(
            governed(lambda: registry().promote(actor_of(who), cid, version, owner))
        )

    @app.post("/concepts/{cid}/retire")
    def retire_concept(cid: str, who: Principal = AS_VIEWER) -> list[dict[str, Any]]:
        return [concept_view(c) for c in governed(lambda: registry().retire(actor_of(who), cid))]

    workspace, alert_row = install(
            app, svc, scrubber, as_viewer=AS_VIEWER, as_investigator=AS_INVESTIGATOR,
            connector_view=_connector_view, own_run=own_run, own_handle=own_handle,
            triage_run=do_triage,
    )  # fmt: skip
    invs = install_investigations(
        app,
        svc,
        scrubber,
        InvestigationStore(cfg.store_dir / "investigations.sqlite"),
        as_investigator=AS_INVESTIGATOR,
    )
    install_triage_extras(
        app,
        svc,
        scrubber,
        invs,
        as_investigator=AS_INVESTIGATOR,
        own_run=own_run,
        workspace=workspace,
        alert_row=alert_row,
        model_tier=model_tier,
    )
    install_knowledge(app, svc, scrubber, as_viewer=AS_VIEWER, as_investigator=AS_INVESTIGATOR)
    install_governance(app, svc, as_investigator=AS_INVESTIGATOR, model_tier=model_tier)
    install_discovery(
        app, svc, as_investigator=AS_INVESTIGATOR, as_admin=AS_ADMIN, as_viewer=AS_VIEWER
    )

    install_exploration(app, explore, as_viewer=AS_VIEWER, as_investigator=AS_INVESTIGATOR)

    def openapi() -> dict[str, Any]:
        """The generated schema, plus the stream events, which no route returns as JSON."""
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(
            title=app.title, version=app.version, routes=app.routes,
            description="Read-only toward sources. See docs/adr/0021 to 0026.",
        )  # fmt: skip
        ev = STREAM_EVENT_ADAPTER.json_schema(ref_template="#/components/schemas/{model}")
        defs = ev.pop("$defs", {})
        comps = schema.setdefault("components", {}).setdefault("schemas", {})
        comps.update(defs)
        comps["StreamEvent"] = ev
        app.openapi_schema = schema
        return schema

    app.openapi = openapi  # type: ignore[method-assign]
    return app


def app_factory() -> FastAPI:
    return create_app()
