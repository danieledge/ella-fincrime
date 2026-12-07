"""Exploration routes: runs and their event stream, promotion, approval and the governed hunt.

A run belongs to the person who started it, like an ask run: anyone else gets 404. Everything an
event or a view carries has been through the exploration vault, so identifiers are tokens for
every caller here. Raw rows are read from the handle routes, by an investigator, and audited.
The routes are always present and answer 503 when exploration is not configured, so the API
description does not depend on settings.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ella_concepts import ConceptDef, ConceptError, GovernanceError
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from .auth import Principal
from .exploresvc import (
    ExploreConflict,
    ExploreNotFound,
    ExploreService,
    ExploreUnavailable,
)


class ExploreSourceView(BaseModel):
    name: str
    kind: str
    modelled: bool
    state: str
    detail: str
    objects: int | None


class ExploreUseCaseView(BaseModel):
    id: str
    title: str
    question: str
    tools: list[str]


class ExploreRunView(BaseModel):
    run_id: str
    owner: str
    source: str
    use_case: str
    question: str
    model_id: str
    status: str
    created_at: str
    finished_at: str | None
    basis: str
    label: str


class ExploreReplay(BaseModel):
    run: ExploreRunView
    events: list[dict[str, Any]]


class ExploreConceptView(BaseModel):
    id: str
    version: int
    scope: str
    status: str
    basis: str
    label: str
    description: str
    entity: str
    expr: dict[str, Any]
    text: str
    preview_rows: int
    author: str
    approved_by: str | None
    approved_at: str | None
    promoted_from: str | None
    origin: str | None
    subject_field: str
    min_count: int
    subject_candidates: list[str]
    notes: list[str] = []


class HuntPopulation(BaseModel):
    table: str
    rows: int
    subjects: int
    subjects_capped: bool


class HuntResult(BaseModel):
    hunt_id: str
    basis: str
    concept: ExploreConceptView
    handle: str
    evidence_id: str
    subject_field: str
    min_count: int
    population: HuntPopulation
    lead_count: int
    leads_capped: bool
    leads: list[dict[str, Any]]
    query: str
    ranking: str
    note: str


class ExploreStartBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str = Field(max_length=64)
    use_case: str = Field(default="explore", max_length=64)
    question: str | None = Field(default=None, max_length=1000)


class PromoteFindingBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope: str = Field(default="shared", pattern="^(personal|shared)$")
    definition: dict[str, Any] | None = None


class HuntBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    concept_id: str = Field(max_length=64)
    version: int | None = Field(default=None, ge=1)
    scope: str = Field(default="shared", pattern="^(personal|shared)$")
    subject_field: str | None = Field(default=None, max_length=64)
    min_count: int | None = Field(default=None, ge=1, le=10_000)


def install_exploration(
    app: FastAPI,
    service: ExploreService | None,
    *,
    as_viewer: Any,
    as_investigator: Any,
) -> None:
    def svc() -> ExploreService:
        if service is None:
            raise HTTPException(503, "exploration is not configured")
        return service

    def call(fn: Callable[[], Any]) -> Any:
        try:
            return fn()
        except ExploreNotFound as e:
            raise HTTPException(404, str(e)) from e
        except ExploreConflict as e:
            raise HTTPException(409, str(e)) from e
        except ExploreUnavailable as e:
            raise HTTPException(503, str(e)) from e
        except GovernanceError as e:
            raise HTTPException(403, str(e)) from e
        except (ConceptError, ValueError) as e:
            raise HTTPException(422, str(e)[:500]) from e

    def stream(s: ExploreService, run_id: str, after: int) -> StreamingResponse:
        return StreamingResponse(
            s.stream(run_id, after),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Run-Id": run_id},
        )

    tags: list[str | Any] = ["exploration"]

    @app.get("/explore/sources", response_model=list[ExploreSourceView], tags=tags)
    def sources(who: Principal = as_investigator) -> Any:
        return call(lambda: svc().sources())

    @app.get("/explore/use-cases", response_model=list[ExploreUseCaseView], tags=tags)
    def cases(who: Principal = as_investigator) -> Any:
        from ella_explore.usecases import use_cases

        svc()
        return [
            {"id": u.id, "title": u.title, "question": u.question, "tools": sorted(u.tools)}
            for u in use_cases().values()
        ]

    @app.post("/explore/runs", response_model=ExploreRunView, status_code=201, tags=tags)
    def start(body: ExploreStartBody, request: Request, who: Principal = as_investigator) -> Any:
        """Start a run. With `Accept: text/event-stream` the reply is the run's event stream,
        and `X-Run-Id` names it. The run carries on if the connection is lost."""
        s = svc()
        run = call(
            lambda: s.start(who, source=body.source, use_case=body.use_case, question=body.question)
        )
        if "text/event-stream" in request.headers.get("accept", ""):
            return stream(s, run["run_id"], -1)
        return run

    @app.get("/explore/runs", response_model=list[ExploreRunView], tags=tags)
    def runs(who: Principal = as_investigator) -> Any:
        s = svc()
        return [s.view(r["run_id"]) for r in s.store.runs(None if who.is_admin else who.subject)]

    @app.get("/explore/runs/{run_id}", response_model=ExploreReplay, tags=tags)
    def replay(run_id: str, who: Principal = as_investigator) -> Any:
        """The run and every event it emitted, from the store. No model or source is called."""
        return call(lambda: svc().record_view(who, run_id))

    @app.get("/explore/runs/{run_id}/stream", tags=tags)
    def follow(run_id: str, after: int = Query(-1, ge=-1), who: Principal = as_investigator) -> Any:
        s = svc()
        call(lambda: s.own(run_id, who))
        return stream(s, run_id, after)

    @app.post(
        "/explore/runs/{run_id}/findings/{finding_id}/promote",
        response_model=ExploreConceptView,
        status_code=201,
        tags=tags,
    )
    def promote(
        run_id: str,
        finding_id: str,
        body: PromoteFindingBody,
        who: Principal = as_investigator,
    ) -> Any:
        """Make a draft concept from a finding. A draft is used by nothing until another person
        has approved it."""

        def go() -> Any:
            d = ConceptDef.model_validate(body.definition) if body.definition else None
            return svc().promote(who, run_id, finding_id, scope=body.scope, definition=d)

        return call(go)

    @app.get("/explore/concepts", response_model=list[ExploreConceptView], tags=tags)
    def concepts(who: Principal = as_viewer) -> Any:
        return call(lambda: svc().concepts(who))

    @app.post(
        "/explore/concepts/{cid}/versions/{version}/submit",
        response_model=ExploreConceptView,
        tags=tags,
    )
    def submit(cid: str, version: int, who: Principal = as_investigator) -> Any:
        return call(lambda: svc().decide(who, "submit", cid, version))

    @app.post(
        "/explore/concepts/{cid}/versions/{version}/approve",
        response_model=ExploreConceptView,
        tags=tags,
    )
    def approve(cid: str, version: int, who: Principal = as_viewer) -> Any:
        return call(lambda: svc().decide(who, "approve", cid, version))

    @app.post(
        "/explore/concepts/{cid}/versions/{version}/request-changes",
        response_model=ExploreConceptView,
        tags=tags,
    )
    def send_back(cid: str, version: int, who: Principal = as_viewer) -> Any:
        return call(lambda: svc().decide(who, "request-changes", cid, version))

    @app.post("/explore/hunts", response_model=HuntResult, tags=tags)
    def hunt(body: HuntBody, who: Principal = as_investigator) -> Any:
        """Run an approved concept over the whole table and rank the subjects it matches."""
        return call(lambda: svc().hunt(who, **body.model_dump()))
