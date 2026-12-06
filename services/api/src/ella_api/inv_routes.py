"""Investigation routes: the evidence board, the notebook and the draft narrative export.

Everything is stored in ELLA's own SQLite file. A pinned view spec must be valid and must name
handles the caller owns. A pinned evidence item must be one the caller may read. Nothing is
sent to any system: an export is a response body that the browser downloads or copies, and
the export is audited with a hash of its text.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from ella_domain import EvidenceItem
from ella_orchestration.viewspec import schema_errors
from fastapi import FastAPI, HTTPException

from .auth import Principal
from .deps import Services
from .invstore import InvestigationStore
from .linter import lint
from .panel import text_hash
from .schemas import (
    InvAnnotate,
    InvCreate,
    Investigation,
    InvMove,
    InvPin,
    InvSummary,
    NarrativeExport,
)
from .scrub import Scrubber

DRAFT_HEADER = (
    "DRAFT, ADVISORY. Generated with AI assistance. Not filed. Verify before use.\n"
    "Values are tokens. Nothing here has been sent to any system."
)
_HANDLE = re.compile(r"h_[0-9a-z]{4,32}")


class InvService:
    def __init__(self, svc: Services, scrubber: Scrubber, store: InvestigationStore) -> None:
        self.svc, self.scrubber, self.store = svc, scrubber, store

    # ---- access ---------------------------------------------------------------------------
    def owned(self, inv_id: str, who: Principal) -> dict[str, Any]:
        """Someone else's investigation looks the same as a missing one."""
        h = self.store.header(inv_id)
        if h is None or not (who.is_admin or h["owner"] == who.subject):
            if h is not None:
                self.svc.audit.record(
                    "auth.forbidden",
                    {"subject": who.subject, "path": "investigations", "id": inv_id},
                )
            raise HTTPException(404, "investigation not found")
        return h

    def evidence_item(self, evidence_id: str, who: Principal) -> EvidenceItem:
        svc = self.svc
        item = svc.ledger.get(evidence_id)
        run = svc.runs.get(item.run_id) if item else None
        ask = svc.ask_runs.latest(item.run_id) if item and svc.ask_runs else None
        owner = run["created_by"] if run else (ask["owner"] if ask else None)
        if item is None or owner is None or not (who.is_admin or owner == who.subject):
            raise HTTPException(404, "evidence not found")
        return item

    def check_spec(self, spec: dict[str, Any], who: Principal) -> None:
        errs = schema_errors(spec)
        if errs:
            raise HTTPException(422, "the view spec is not valid: " + "; ".join(errs[:3]))
        hs = _handles_in(spec)
        if self.svc.handles is None:
            raise HTTPException(503, "result handles are not available")
        for h in hs:
            m = self.svc.handles.meta(h)
            if m is None or not (who.is_admin or m.owner == who.subject):
                raise HTTPException(422, f"handle {h} does not exist, has expired, or is not yours")
        for e in spec.get("evidence", []):
            self.evidence_item(e, who)

    # ---- shapes ---------------------------------------------------------------------------
    def detail(self, header: dict[str, Any]) -> dict[str, Any]:
        iid = header["investigation_id"]
        items, notes = self.store.items(iid), self.store.annotations(iid)
        out = {**header, "items": len(items), "annotations": len(notes),
               "item_list": items, "annotation_list": notes}  # fmt: skip
        return dict(self.scrubber.scrub(out))

    def pin_evidence(
        self, inv_id: str, who: Principal, evidence_id: str, source: str
    ) -> dict[str, Any] | None:
        item = self.evidence_item(evidence_id, who)
        return self.store.add_item(
            inv_id, who.subject, kind="evidence", title=item.tool, source=source,
            evidence_id=evidence_id, tool=item.tool, row_count=item.row_count,
            content_hash=item.content_hash,
        )  # fmt: skip

    def pin_widget(
        self, inv_id: str, who: Principal, spec: dict[str, Any], title: str | None, source: str
    ) -> dict[str, Any] | None:
        self.check_spec(spec, who)
        return self.store.add_item(
            inv_id, who.subject, kind="widget", title=(title or str(spec.get("title", "View")))[:200],
            source=source, spec=spec,
        )  # fmt: skip

    def narrative(self, header: dict[str, Any], who: Principal) -> dict[str, Any]:
        iid = header["investigation_id"]
        items, notes = self.store.items(iid), self.store.annotations(iid)
        lines = [DRAFT_HEADER, "", f"Investigation {iid}: {header['title']}"]
        if header["alert_id"]:
            lines.append(f"Started from alert {header['alert_id']}.")
        lines.append(f"Exported {datetime.now(UTC).isoformat(timespec='seconds')} by "
                     f"{who.subject}.")  # fmt: skip
        lines += ["", "Evidence and views, in the order set on the board:"]
        cited = 0
        by_item: dict[int | None, list[dict[str, Any]]] = {}
        for n in notes:
            by_item.setdefault(n["item_id"], []).append(n)
        for i, it in enumerate(items, start=1):
            if it["kind"] == "evidence":
                refs = [it["evidence_id"]]
                lines.append(
                    f"{i}. [{it['evidence_id']}] {it['tool']}, {it['row_count']} rows, "
                    f"hash {str(it['content_hash'])[:12]}"
                )
            else:
                spec = it["spec"] or {}
                refs = list(spec.get("evidence", []))
                tag = f" [{', '.join(refs)}]" if refs else " [no evidence reference]"
                lines.append(f"{i}. View: {it['title']}{tag}")
                summary = (spec.get("a11y") or {}).get("summary")
                if summary:
                    lines.append(f"   {summary}")
            cited += 1 if refs else 0
            for n in by_item.get(it["item_id"], []):
                lines.append(
                    f"   Note ({n['initials']}, {n['at'][:16].replace('T', ' ')}): {n['text']}"
                )
        general = by_item.get(None, [])
        if general:
            lines += ["", "Notes:"]
            for n in general:
                lines.append(f"- ({n['initials']}, {n['at'][:16].replace('T', ' ')}) {n['text']}")
        lines.append("")
        text = str(self.scrubber.scrub("\n".join(lines)))
        human = " ".join([header["title"], *(n["text"] for n in notes)])
        checks = lint(human, cited=cited, total=len(items))
        return {
            "investigation_id": iid, "filename": f"{iid}-draft-advisory.txt", "text": text,
            "sha256": text_hash(text), "checks": checks, "linter_is_stub": True,
        }  # fmt: skip


def _handles_in(spec: dict[str, Any]) -> list[str]:
    data = spec.get("data") or {}
    hs = [
        v
        for k, v in data.items()
        if k in ("handle", "nodes", "edges", "left", "right") and isinstance(v, str)
    ]
    body = spec.get("body") or {}
    for t in body.get("tiles", []):
        if isinstance(t, dict) and isinstance(t.get("handle"), str):
            hs.append(t["handle"])
    return [h for h in hs if _HANDLE.fullmatch(h)]


def install_investigations(
    app: FastAPI,
    svc: Services,
    scrubber: Scrubber,
    store: InvestigationStore,
    *,
    as_investigator: Any,
) -> InvService:
    s = InvService(svc, scrubber, store)
    r = app

    @r.get("/investigations", response_model=list[InvSummary], tags=["investigations"])
    def list_investigations(who: Principal = as_investigator) -> list[dict[str, Any]]:
        """Your investigations (all of them for an administrator)."""
        return store.summaries(None if who.is_admin else who.subject)

    @r.post(
        "/investigations", response_model=Investigation, status_code=201, tags=["investigations"]
    )
    def create_investigation(body: InvCreate, who: Principal = as_investigator) -> dict[str, Any]:
        h = store.create(who.subject, body.title.strip(), body.alert_id)
        svc.audit.record(
            "investigation.created",
            {"id": h["investigation_id"], "by": who.subject, "alert_id": body.alert_id},
        )
        return s.detail(h)

    @r.get("/investigations/{inv_id}", response_model=Investigation, tags=["investigations"])
    def get_investigation(inv_id: str, who: Principal = as_investigator) -> dict[str, Any]:
        return s.detail(s.owned(inv_id, who))

    @r.post("/investigations/{inv_id}/items", response_model=Investigation, tags=["investigations"])
    def pin(inv_id: str, body: InvPin, who: Principal = as_investigator) -> dict[str, Any]:
        """Pin an evidence record or a view spec. The same one twice is refused."""
        h = s.owned(inv_id, who)
        if body.kind == "evidence":
            if not body.evidence_id:
                raise HTTPException(422, "give an evidence_id")
            added = s.pin_evidence(inv_id, who, body.evidence_id, "pinned")
        else:
            if body.spec is None:
                raise HTTPException(422, "give a view spec")
            added = s.pin_widget(inv_id, who, body.spec, body.title, "pinned")
        if added is None:
            raise HTTPException(409, "that item is already on the board")
        svc.audit.record(
            "investigation.item_pinned",
            {"id": inv_id, "by": who.subject, "kind": body.kind, "evidence_id": body.evidence_id},
        )
        return s.detail(h)

    @r.post(
        "/investigations/{inv_id}/items/{item_id}/remove",
        response_model=Investigation,
        tags=["investigations"],
    )
    def unpin(inv_id: str, item_id: int, who: Principal = as_investigator) -> dict[str, Any]:
        h = s.owned(inv_id, who)
        if not store.remove_item(inv_id, item_id):
            raise HTTPException(404, "item not found")
        svc.audit.record(
            "investigation.item_removed", {"id": inv_id, "by": who.subject, "item": item_id}
        )
        return s.detail(h)

    @r.post(
        "/investigations/{inv_id}/items/{item_id}/move",
        response_model=Investigation,
        tags=["investigations"],
    )
    def move(
        inv_id: str, item_id: int, body: InvMove, who: Principal = as_investigator
    ) -> dict[str, Any]:
        h = s.owned(inv_id, who)
        if store.item(inv_id, item_id) is None:
            raise HTTPException(404, "item not found")
        if store.move(inv_id, item_id, body.direction):
            svc.audit.record(
                "investigation.item_moved",
                {"id": inv_id, "by": who.subject, "item": item_id, "direction": body.direction},
            )
        return s.detail(h)

    @r.post(
        "/investigations/{inv_id}/annotations",
        response_model=Investigation,
        tags=["investigations"],
    )
    def annotate(
        inv_id: str, body: InvAnnotate, who: Principal = as_investigator
    ) -> dict[str, Any]:
        """A note in the analyst's own words, on the board or on one item. Kept as written."""
        h = s.owned(inv_id, who)
        if body.item_id is not None and store.item(inv_id, body.item_id) is None:
            raise HTTPException(404, "item not found")
        store.annotate(inv_id, who.subject, body.text.strip(), body.item_id)
        svc.audit.record(
            "investigation.annotated",
            {"id": inv_id, "by": who.subject, "item": body.item_id, "chars": len(body.text)},
        )
        return s.detail(h)

    @r.post(
        "/investigations/{inv_id}/export", response_model=NarrativeExport, tags=["investigations"]
    )
    def export(inv_id: str, who: Principal = as_investigator) -> dict[str, Any]:
        """A draft narrative as plain text. The browser downloads or copies it; this route
        sends it nowhere. Each call is audited with the hash of the text."""
        h = s.owned(inv_id, who)
        out = s.narrative(h, who)
        svc.audit.record(
            "investigation.exported",
            {"id": inv_id, "by": who.subject, "sha256": out["sha256"], "chars": len(out["text"]),
             "warnings": sum(c["status"] == "warn" for c in out["checks"])},
        )  # fmt: skip
        return out

    return s
