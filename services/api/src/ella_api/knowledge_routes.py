"""Knowledge bootstrap routes: upload, run status, review queue, accept, bulk accept, coverage, diff.

Behind the same authentication and roles as the rest of the API, and audited: every write is an
audit event (written by the service), a refused action is one too, and reading raw values is
audited like everywhere else. Sample rows are tokenised by the service and again by the scrubber; there is no raw view. The service never writes to a source: it reads through the connector the API
already holds, with a query budget.

Who may do what: starting a run, accepting, editing, rejecting and QA review need the
investigator role. Recording a decision on a conflict needs the approver or admin role. Approving
a concept is not done here at all by default: accepting creates a draft (or, when the concept
has a test and no open conflict, puts it in review) through the registry, and approval stays with
`POST /concepts/{id}/versions/{n}/approve`, where the registry's own rules apply.
"""

from __future__ import annotations

import base64
import binascii
from typing import Any

from ella_knowledge import (
    Config,
    KnowledgeConflict,
    KnowledgeForbidden,
    KnowledgeInvalid,
    KnowledgeNotFound,
    KnowledgeService,
    KnowledgeStore,
)
from ella_knowledge.model import Batch, Item, Run
from fastapi import FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from .asksvc import actor_of
from .auth import Principal
from .deps import Services
from .scrub import Scrubber

MAX_BODY = 40_000_000
CONTEXT_LINES = 2


class UploadFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=300)
    text: str | None = None
    base64: str | None = None


class RunBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str = Field(default="default", max_length=64)
    commit: str | None = Field(default=None, max_length=64)
    owner: str = Field(default="group:unassigned-owners", max_length=120)
    dialect: str | None = Field(default=None, max_length=20)
    confirm_secrets: bool = False
    vendor_restricted: bool = False
    files: list[UploadFile] = Field(default_factory=list, max_length=1000)
    archive_base64: str | None = None


class AcceptBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    edits: dict[str, Any] | None = None
    approve: bool = False


class EditBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    edits: dict[str, Any]


class RejectBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=300)


class QaReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_id: str = Field(max_length=40)
    verdict: str = Field(pattern="^(ok|error)$")
    note: str = Field(default="", max_length=300)


class QaBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reviews: list[QaReview] = Field(min_length=1, max_length=200)


class ResolveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: str = Field(pattern="^(code|document|other)$")
    note: str = Field(min_length=1, max_length=500)


def build_service(svc: Services) -> KnowledgeService | None:
    if svc.registry is None or svc.semantic is None:
        return None
    store = KnowledgeStore(svc.settings.store_dir / "knowledge.sqlite")
    from datetime import date

    cfg = Config(as_of=date.fromisoformat(svc.as_of or "2026-06-30"))
    return KnowledgeService(
        store, svc.registry, svc.sql, svc.semantic, svc.audit, config=cfg, vault=svc.vault
    )


def install(
    app: FastAPI,
    svc: Services,
    scrubber: Scrubber,
    *,
    as_viewer: Any,
    as_investigator: Any,
    service: KnowledgeService | None = None,
) -> None:
    ks = service or build_service(svc)
    app.state.knowledge = ks

    def need() -> KnowledgeService:
        if ks is None:
            raise HTTPException(
                503, "the knowledge bootstrap needs the connected source to hold customer data"
            )
        return ks

    def mapped(fn: Any) -> Any:
        try:
            return fn()
        except KnowledgeNotFound as e:
            raise HTTPException(404, str(e)) from e
        except KnowledgeForbidden as e:
            raise HTTPException(403, str(e)) from e
        except KnowledgeInvalid as e:
            raise HTTPException(422, str(e)) from e
        except KnowledgeConflict as e:
            raise HTTPException(409, str(e)) from e

    def own_run(run_id: str, who: Principal) -> Run:
        k = need()
        try:
            run = k.get_run(run_id)
        except KnowledgeNotFound:
            raise HTTPException(404, "run not found") from None
        if not (who.is_admin or who.is_approver or run.created_by == who.subject):
            svc.audit.record(
                "auth.forbidden", {"subject": who.subject, "path": "knowledge", "run_id": run_id}
            )
            raise HTTPException(404, "run not found")  # same as missing, so ids cannot be probed
        return run

    def run_of_item(item_id: str, who: Principal) -> tuple[Item, Run]:
        k = need()
        try:
            item = k.get_item(item_id)
        except KnowledgeNotFound:
            raise HTTPException(404, "item not found") from None
        return item, own_run(item.run_id, who)

    def run_of_batch(batch_id: str, who: Principal) -> tuple[Batch, Run]:
        k = need()
        try:
            b = k.get_batch(batch_id)
        except KnowledgeNotFound:
            raise HTTPException(404, "batch not found") from None
        return b, own_run(b.run_id, who)

    # ---- views ------------------------------------------------------------------------------
    def run_view(run: Run) -> dict[str, Any]:
        k = need()
        d = run.model_dump()
        d["secret_findings_by_rule"] = _by_rule(k.store.findings(run.id))
        d["secret_findings_detail"] = [
            {"path": f["path"], "line": f["line"], "rule": f["rule"], "digest": f["digest"]}
            for f in k.store.findings(run.id)
        ]
        d.pop("creator_roles", None)
        return d

    def summary(i: Item) -> dict[str, Any]:
        return {
            "id": i.id, "type": i.type, "key": i.key, "title": i.title, "tier": i.tier,
            "band": i.band, "confidence": i.confidence, "state": i.state, "origin": i.origin,
            "flags": i.flags, "impact": i.impact, "conflicts": len(i.conflict_ids),
            "machine_drafted": i.machine_drafted, "batch_id": i.batch_id,
            "needs_revalidation": i.needs_revalidation,
            "validation": (i.validation or {}).get("status"),
        }  # fmt: skip

    def excerpt(run_id: str, c: Any) -> dict[str, Any]:
        if c.kind == "structured" or c.start_line is None:
            return {"path": c.path, "pointer": c.pointer, "lines": [], "quote": c.quote}
        text = need().source_text(run_id, c.path) or ""
        lines = text.split("\n")
        a = max(1, c.start_line - CONTEXT_LINES)
        b = min(len(lines), (c.end_line or c.start_line) + CONTEXT_LINES)
        return {
            "path": c.path, "start_line": c.start_line, "end_line": c.end_line, "page": c.page,
            "sha256": c.sha256, "commit": c.commit,
            "lines": [{"n": n, "text": lines[n - 1]} for n in range(a, b + 1)],
        }  # fmt: skip

    def item_view(i: Item, *, detail: bool) -> dict[str, Any]:
        k = need()
        d = i.model_dump()
        d["machine_drafted"] = i.machine_drafted
        if detail:
            d["sources"] = [excerpt(i.run_id, c) for c in i.citations]
            d["conflicts"] = [
                c.model_dump()
                for c in (k.store.conflict(x) for x in i.conflict_ids)
                if c is not None
            ]
            d["sample_rows"] = k.sample_rows(i)
            d["review_actions"] = _actions(i)
        return dict(scrubber.scrub(d))

    # ---- runs ---------------------------------------------------------------------------------
    @app.post("/knowledge/runs", status_code=201, tags=["knowledge"])
    async def create_run(request: Request, who: Principal = as_investigator) -> dict[str, Any]:
        """Start a bootstrap run from an upload: JSON with `files` and/or `archive_base64`, or the
        raw bytes of a zip or tar with the options as query parameters."""
        k = need()
        cl = request.headers.get("content-length")
        if cl is not None and cl.isdigit() and int(cl) > MAX_BODY:
            raise HTTPException(413, "the upload is too large")
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_BODY:
                raise HTTPException(413, "the upload is too large")
        files: list[tuple[str, bytes]] = []
        archive: bytes | None = None
        if "application/json" in request.headers.get("content-type", ""):
            try:
                rb = RunBody.model_validate_json(bytes(body))
            except ValueError as e:
                raise HTTPException(422, "the body is not a valid run request") from e
            try:
                for f in rb.files:
                    if (f.text is None) == (f.base64 is None):
                        raise HTTPException(422, f"{f.path}: give text or base64, not both")
                    files.append(
                        (
                            f.path,
                            f.text.encode()
                            if f.text is not None
                            else base64.b64decode(f.base64 or "", validate=True),
                        )
                    )
                if rb.archive_base64:
                    archive = base64.b64decode(rb.archive_base64, validate=True)
            except (binascii.Error, ValueError) as e:
                raise HTTPException(422, "a file or the archive is not valid base64") from e
        else:
            q = request.query_params
            rb = RunBody(
                source=q.get("source", "default"), commit=q.get("commit"),
                owner=q.get("owner", "group:unassigned-owners"), dialect=q.get("dialect"),
                confirm_secrets=q.get("confirm_secrets") == "1",
                vendor_restricted=q.get("vendor_restricted") == "1",
            )  # fmt: skip
            archive = bytes(body)
        run = await run_in_threadpool(
            lambda: mapped(
                lambda: k.create_run(
                    actor_of(who),
                    files=files,
                    archive=archive,
                    source=rb.source,
                    commit=rb.commit,
                    owner=rb.owner,
                    dialect=rb.dialect,
                    confirm_secrets=rb.confirm_secrets,
                    vendor_restricted=rb.vendor_restricted,
                )
            )
        )
        return run_view(run)

    @app.get("/knowledge/runs", tags=["knowledge"])
    def list_runs(who: Principal = as_viewer) -> list[dict[str, Any]]:
        k = need()
        runs = k.store.runs(created_by=None if (who.is_admin or who.is_approver) else who.subject)
        return [
            {"id": r.id, "source": r.source, "status": r.status, "created_at": r.created_at,
             "created_by": r.created_by, "counts": r.counts}
            for r in runs
        ]  # fmt: skip

    @app.get("/knowledge/runs/{run_id}", tags=["knowledge"])
    def get_run(run_id: str, who: Principal = as_viewer) -> dict[str, Any]:
        return run_view(own_run(run_id, who))

    @app.get("/knowledge/runs/{run_id}/queue", tags=["knowledge"])
    def queue(
        run_id: str,
        tier: str | None = Query(None, pattern="^[ABC]$"),
        type: str | None = Query(None, pattern="^(concept|code_list|field_def|lineage|term)$"),
        state: str | None = Query("pending", pattern="^(pending|accepted|rejected|unchanged|all)$"),
        conflicts_only: bool = False,
        who: Principal = as_viewer,
    ) -> dict[str, Any]:
        """The review queue, impact first, then lowest confidence first within a tier. Tier A items
        are grouped into batches for bulk acceptance (see /batches)."""
        own_run(run_id, who)
        k = need()
        items = mapped(
            lambda: k.queue(
                run_id,
                type=type,
                tier=tier,
                state=None if state == "all" else state,
                conflicts_only=conflicts_only,
            )
        )
        groups: dict[str, dict[str, int]] = {}
        for i in items:
            g = groups.setdefault(i.tier, {})
            g[i.band] = g.get(i.band, 0) + 1
        return {"run_id": run_id, "groups": groups, "items": [summary(i) for i in items]}

    @app.get("/knowledge/runs/{run_id}/batches", tags=["knowledge"])
    def batches(run_id: str, who: Principal = as_viewer) -> list[dict[str, Any]]:
        own_run(run_id, who)
        return [_batch_view(b) for b in mapped(lambda: need().batches(run_id))]

    @app.get("/knowledge/runs/{run_id}/conflicts", tags=["knowledge"])
    def conflicts(run_id: str, who: Principal = as_viewer) -> list[dict[str, Any]]:
        own_run(run_id, who)
        return [dict(scrubber.scrub(c.model_dump())) for c in need().store.conflicts(run_id)]

    @app.get("/knowledge/runs/{run_id}/coverage", tags=["knowledge"])
    def coverage(run_id: str, who: Principal = as_viewer) -> dict[str, Any]:
        own_run(run_id, who)
        return dict(scrubber.scrub(mapped(lambda: need().coverage(run_id))))

    @app.get("/knowledge/runs/{run_id}/diff", tags=["knowledge"])
    def diff(run_id: str, who: Principal = as_viewer) -> dict[str, Any]:
        run = own_run(run_id, who)
        if run.diff is None:
            return {"baseline_run": None, "note": "no earlier run of this source to compare with"}
        return dict(scrubber.scrub(run.diff))

    @app.get("/knowledge/runs/{run_id}/export", tags=["knowledge"])
    def export(run_id: str, who: Principal = as_investigator) -> dict[str, Any]:
        """YAML of the concept versions accepted from this run, one document per version."""
        own_run(run_id, who)
        files = need().export_yaml(run_id)
        svc.audit.record(
            "knowledge.export", {"run": run_id, "by": who.subject, "concepts": len(files)}
        )
        return {"run_id": run_id, "files": dict(scrubber.scrub(files))}

    # ---- items -------------------------------------------------------------------------------
    @app.get("/knowledge/items/{item_id}", tags=["knowledge"])
    def get_item(item_id: str, who: Principal = as_viewer) -> dict[str, Any]:
        """One item with its source excerpts (the redacted copy), the check against data, the
        conflicts, and a few sample rows. Sample rows are always tokenised: there is no raw view
        of a source row on this route."""
        item, _ = run_of_item(item_id, who)
        return item_view(item, detail=True)

    @app.post("/knowledge/items/{item_id}/accept", tags=["knowledge"])
    def accept(item_id: str, body: AcceptBody, who: Principal = as_investigator) -> dict[str, Any]:
        run_of_item(item_id, who)
        k = need()
        it = mapped(
            lambda: k.accept(actor_of(who), item_id, edits=body.edits, approve=body.approve)
        )
        return item_view(it, detail=False)

    @app.post("/knowledge/items/{item_id}/edit", tags=["knowledge"])
    def edit(item_id: str, body: EditBody, who: Principal = as_investigator) -> dict[str, Any]:
        run_of_item(item_id, who)
        k = need()
        return item_view(mapped(lambda: k.edit(actor_of(who), item_id, body.edits)), detail=False)

    @app.post("/knowledge/items/{item_id}/reject", tags=["knowledge"])
    def reject(item_id: str, body: RejectBody, who: Principal = as_investigator) -> dict[str, Any]:
        run_of_item(item_id, who)
        k = need()
        return item_view(
            mapped(lambda: k.reject(actor_of(who), item_id, body.reason)), detail=False
        )

    # ---- bulk accept with a QA sample --------------------------------------------------------
    @app.post("/knowledge/batches/{batch_id}/sample", tags=["knowledge"])
    def draw(batch_id: str, who: Principal = as_investigator) -> dict[str, Any]:
        """Freeze the batch and draw the QA sample. The seed is chosen by the server and recorded;
        asking again returns the same sample."""
        run_of_batch(batch_id, who)
        k = need()
        return _batch_view(mapped(lambda: k.draw_sample(actor_of(who), batch_id)), k)

    @app.post("/knowledge/batches/{batch_id}/qa", tags=["knowledge"])
    def qa(batch_id: str, body: QaBody, who: Principal = as_investigator) -> dict[str, Any]:
        """Record the result of reviewing sampled items. More errors than allowed fails the batch
        and its items fall back to tier B."""
        run_of_batch(batch_id, who)
        k = need()
        reviews = [r.model_dump() for r in body.reviews]
        return _batch_view(mapped(lambda: k.record_qa(actor_of(who), batch_id, reviews)), k)

    @app.post("/knowledge/batches/{batch_id}/accept", tags=["knowledge"])
    def accept_batch(batch_id: str, who: Principal = as_investigator) -> dict[str, Any]:
        run_of_batch(batch_id, who)
        k = need()
        return _batch_view(mapped(lambda: k.accept_batch(actor_of(who), batch_id)), k)

    # ---- conflicts ---------------------------------------------------------------------------
    @app.post("/knowledge/conflicts/{conflict_id}/resolve", tags=["knowledge"])
    def resolve(conflict_id: str, body: ResolveBody, who: Principal = as_viewer) -> dict[str, Any]:
        """The owner's decision on a conflict (approver or admin role). Until it is recorded the
        concept stays a draft and cannot be approved."""
        k = need()
        cf = k.store.conflict(conflict_id)
        if cf is None:
            raise HTTPException(404, "conflict not found")
        own_run(cf.run_id, who)
        out = mapped(
            lambda: k.resolve_conflict(actor_of(who), conflict_id, body.decision, body.note)
        )
        return dict(scrubber.scrub(out.model_dump()))

    def _batch_view(b: Batch, k: KnowledgeService | None = None) -> dict[str, Any]:
        d = b.model_dump()
        d["size"] = len(b.item_ids)
        d["sample_size"] = len(b.sample_ids)
        if k is not None:
            d["sample"] = [summary(i) for i in (k.store.item(x) for x in b.sample_ids) if i]
        return d


def _by_rule(findings: list[dict[str, Any]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for f in findings:
        out[f["rule"]] = out.get(f["rule"], 0) + 1
    return out


def _actions(i: Item) -> list[str]:
    if i.state != "pending":
        return []
    acts = ["accept", "edit", "reject"]
    if i.conflict_ids:
        acts.append("resolve_conflict")
    return acts
