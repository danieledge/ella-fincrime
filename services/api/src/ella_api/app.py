"""FastAPI app. Read-only toward sources; writes only to the assistant's own stores."""

from __future__ import annotations

import uuid
from typing import Any

from ella_connector_sdk import GetRequest, SearchRequest
from ella_domain import MemoryAudit, sha256_hex
from ella_llm import ChatModelPort
from ella_orchestration import LeakError, TriageConfig, TriageError, run_triage
from fastapi import FastAPI, HTTPException

from .deps import Services, build_services
from .settings import Settings


def create_app(settings: Settings | None = None, model: ChatModelPort | None = None) -> FastAPI:
    svc: Services = build_services(settings or Settings.from_env(), model)
    app = FastAPI(title="ELLA triage (Phase 0 slice)", version="0.0.1")
    app.state.services = svc

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/alerts")
    def alerts() -> list[dict[str, Any]]:
        """Read-only mirror of the mock TM feed."""
        return svc.files.search(SearchRequest(dataset="alerts", limit=1000)).rows

    @app.post("/triage/{alert_id}")
    def triage(alert_id: str) -> dict[str, Any]:
        if not svc.files.get(GetRequest(dataset="alerts", key=alert_id)).rows:
            raise HTTPException(404, "alert not found")
        run_id = uuid.uuid4().hex
        cfg = TriageConfig(max_repair_rounds=svc.settings.max_repair_rounds)
        inputs = {
            "alert_id": alert_id,
            "max_repair_rounds": cfg.max_repair_rounds,
            "model_id": svc.model.model_id,
            "prompt_version": cfg.prompt_version,
        }
        svc.audit.record("triage.started", {"run_id": run_id, **inputs})
        try:
            out = run_triage(
                alert_id, run_id, tools=svc.live_tools, model=svc.model, audit=svc.audit, config=cfg
            )
        except TriageError as e:
            raise HTTPException(422, str(e)) from e
        except LeakError as e:
            svc.audit.record("leak.blocked", {"run_id": run_id})
            raise HTTPException(500, "outbound payload blocked by the leak scanner") from e
        svc.runs.add(run_id, alert_id, inputs, out)
        svc.audit.record(
            "triage.finished",
            {
                "run_id": run_id,
                "status": out["status"],
                "disposition": out["recommendation"]["disposition"],
            },
        )
        return out

    @app.get("/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, Any]:
        rec = svc.runs.get(run_id)
        if rec is None:
            raise HTTPException(404, "run not found")
        rec.pop("output_text")
        return rec

    @app.get("/runs/{run_id}/replay")
    def replay(run_id: str) -> dict[str, Any]:
        """Re-run from the stored snapshots with the pinned model and prompt, and compare bytes."""
        rec = svc.runs.get(run_id)
        if rec is None:
            raise HTTPException(404, "run not found")
        inputs = rec["inputs"]
        if (
            inputs["model_id"] != svc.model.model_id
            or inputs["prompt_version"] != TriageConfig().prompt_version
        ):
            raise HTTPException(409, "pinned model or prompt version is not available for replay")
        from ella_domain import canonical_json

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
        text = canonical_json(again)
        match = text == rec["output_text"]
        svc.audit.record(
            "run.replayed", {"run_id": run_id, "match": match, "output_sha256": sha256_hex(text)}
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

    return app


def app_factory() -> FastAPI:
    return create_app()
