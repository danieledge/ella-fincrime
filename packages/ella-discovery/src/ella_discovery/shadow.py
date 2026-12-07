"""Activated mappings: draft, shadow, live, retired. See docs/adr/0130 and 0131.

A release is one approved mapping version. Entering shadow starts answering a sample of real
asks with it in the background, next to the path users get today (the live mapping, or the
oracle when none is live), and storing how the two compare. Shadow output is never returned, never
turned into a handle and never written to the evidence ledger; the ask path hands over a copy of
its planned queries and carries on.

Promoting to live is a separate act. It needs the approver role, someone other than the person
who wrote the mapping or reviewed it, a shadow report that meets the criteria fixed when shadow
began, and a privilege set on the source that is the one recorded at that time.
"""

from __future__ import annotations

import hashlib
import json
import logging
import queue
import threading
import uuid
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any

from ella_connector_sdk import ReadOnlyConnector
from ella_domain import AuditSink, canonical_json
from ella_tools.query import QueryIR
from ella_vault.freetext import wilson

from .mapped import MappedConnector
from .mapping import MappingDoc, from_yaml
from .service import DiscoveryError, DiscoveryService
from .shadow_compare import CountingConnector, compare, run_both
from .shadow_store import ALLOWED, ShadowStore

log = logging.getLogger("ella.shadow")

MAX_QUERIES_PER_ASK = 6
MAX_EXAMPLES_IN_REPORT = 20


class ShadowError(DiscoveryError):
    """A rule was not met. `status` is the HTTP code a router should use."""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass(frozen=True)
class Gates:
    """What a shadow report has to show before a release may go live."""

    min_compared: int = 30
    min_agreement: float = 0.99
    max_shadow_error_rate: float = 0.01
    max_cost_ratio: float | None = 5.0  # candidate source queries per reference query
    max_latency_ratio: float | None = None  # p95, candidate over reference; off unless set

    def stricter_or_equal(self, floor: Gates) -> bool:
        def le(a: float | None, b: float | None) -> bool:  # a is at least as strict as b
            return b is None or (a is not None and a <= b)

        return (
            self.min_compared >= floor.min_compared
            and self.min_agreement >= floor.min_agreement
            and self.max_shadow_error_rate <= floor.max_shadow_error_rate
            and le(self.max_cost_ratio, floor.max_cost_ratio)
            and le(self.max_latency_ratio, floor.max_latency_ratio)
        )


@dataclass(frozen=True)
class Reference:
    """The path a candidate is compared with. `kind` is live, oracle or none."""

    kind: str
    connector: ReadOnlyConnector | None = None


@dataclass
class _Job:
    release_id: str
    ask_run_id: str
    queries: list[dict[str, Any]]


def sampled(release_id: str, ask_run_id: str, rate: float) -> bool:
    """Whether an ask is in the sample. A hash, so the same ask gives the same answer on every
    node and a replay of the decision is possible. It does not depend on who asked."""
    if rate <= 0:
        return False
    if rate >= 1:
        return True
    h = hashlib.sha256(f"{release_id}|{ask_run_id}".encode()).digest()
    return int.from_bytes(h[:8], "big") / 2**64 < rate


def _pct(xs: list[float], p: float) -> float:
    if not xs:
        return 0.0
    s = sorted(xs)
    return round(s[min(len(s) - 1, max(0, round(p * len(s) + 0.5) - 1))], 2)


class ShadowService:
    def __init__(
        self,
        store: ShadowStore,
        discovery: DiscoveryService,
        *,
        audit: AuditSink,
        resolve: Callable[[str], ReadOnlyConnector],
        privilege: Callable[[str], dict[str, Any]],
        reference: Callable[[str], Reference],
        floors: Gates | None = None,
        default_rate: float = 0.2,
        queue_size: int = 200,
        start_worker: bool = True,
    ) -> None:
        self.store = store
        self._disc = discovery
        self._audit = audit
        self._resolve = resolve
        self._privilege = privilege
        self._reference = reference
        self.floors = floors or Gates()
        self.default_rate = default_rate
        self._q: queue.Queue[_Job] = queue.Queue(maxsize=queue_size)
        self._docs: dict[str, MappingDoc] = {}
        self._lock = threading.Lock()
        self._worker: threading.Thread | None = None
        if start_worker:
            self._worker = threading.Thread(target=self._loop, name="shadow-worker", daemon=True)
            self._worker.start()

    # ---- looking things up ----------------------------------------------------------------
    def get(self, release_id: str) -> dict[str, Any]:
        r = self.store.release(release_id)
        if r is None:
            raise ShadowError("no such release", 404)
        return r

    @staticmethod
    def _safe_priv(snap: Any) -> Any:
        """Drop raw grant text and the acknowledgement reason from a stored snapshot.

        New snapshots never hold them. A store written before that change might, and
        release records are readable by investigators."""
        if not isinstance(snap, dict):
            return snap
        out = {k: v for k, v in snap.items() if k not in {"privileges", "reason"}}
        if "privileges" in snap and "grant_count" not in out:
            out["grant_count"] = len(snap["privileges"])
        return out

    def _scrub(self, row: dict[str, Any]) -> dict[str, Any]:
        for k in ("privilege_snapshot", "privilege_at_promotion"):
            if k in row:
                row[k] = self._safe_priv(row[k])
        return row

    def view(self, release_id: str, *, with_report: bool = False) -> dict[str, Any]:
        r = self.get(release_id)
        out = self._scrub({k: v for k, v in r.items() if k != "yaml"})
        out["history"] = self.store.transitions(release_id)
        out["counters"] = self.store.counters(release_id)
        if with_report and r["state"] in {"shadow", "live", "retired"} and r["gates"]:
            out["report"] = self.report(release_id)
        return out

    def listing(self, connector_id: str | None = None) -> list[dict[str, Any]]:
        out = []
        for r in self.store.releases(connector_id):
            row = self._scrub(
                {k: v for k, v in r.items() if k not in {"yaml", "privilege_at_promotion"}}
            )
            row["counters"] = self.store.counters(r["release_id"])
            out.append(row)
        return out

    def policy(self) -> dict[str, Any]:
        return {"default_sample_rate": self.default_rate, "floors": asdict(self.floors)}

    # ---- lifecycle ------------------------------------------------------------------------
    def _move(
        self,
        rel: dict[str, Any],
        to: str,
        by: str,
        note: str = "",
        report_id: str | None = None,
        **cols: Any,
    ) -> None:
        if to not in ALLOWED[rel["state"]]:
            raise ShadowError(f"a {rel['state']} release cannot become {to}", 409)
        self.store.update_release(rel["release_id"], state=to, **cols)
        self.store.add_transition(rel["release_id"], rel["state"], to, by, _now(), note, report_id)

    def create(self, connector_id: str, version: str, by: str, note: str = "") -> dict[str, Any]:
        v = self._disc.store.version(connector_id, version)
        if v is None:
            raise ShadowError("no such approved mapping version", 404)
        doc = from_yaml(v["yaml"])
        if doc.content_hash != v["content_hash"]:
            self._audit.record(
                "discovery.tamper_detected", {"connector": connector_id, "version": version}
            )
            raise ShadowError("the stored mapping does not match its approved hash", 409)
        open_ = [
            r
            for r in self.store.releases(connector_id, ("draft", "shadow"))
            if r["version"] == version
        ]
        if open_:
            raise ShadowError(
                f"{version} already has an open release ({open_[0]['release_id']})", 409
            )
        run = self._disc.store.get_run(v["run_id"]) or {}
        rid = "MR-" + uuid.uuid4().hex[:10]
        at = _now()
        self.store.add_release(
            {
                "release_id": rid,
                "connector_id": connector_id,
                "version": version,
                "content_hash": v["content_hash"],
                "yaml": v["yaml"],
                "run_id": v["run_id"],
                "author": run.get("created_by") or v["created_by"],
                "reviewers": v["reviewers"],
                "approved_by": v["approved_by"],
                "approved_at": v["approved_at"],
                "created_by": by,
                "created_at": at,
                "shadow_skipped": False,
                "state": "draft",
            }
        )
        self.store.add_transition(rid, None, "draft", by, at, note)
        self._audit.record(
            "shadow.release_created",
            {
                "release": rid,
                "connector": connector_id,
                "version": version,
                "by": by,
                "content_hash": v["content_hash"],
                "author": v["created_by"],
                "approved_by": v["approved_by"],
            },
        )
        return self.view(rid)

    def start(
        self,
        release_id: str,
        by: str,
        *,
        sample_rate: float | None = None,
        gates: Gates | None = None,
    ) -> dict[str, Any]:
        rel = self.get(release_id)
        if rel["state"] != "draft":
            raise ShadowError(
                f"only a draft release can start shadow; this one is {rel['state']}", 409
            )
        rate = self.default_rate if sample_rate is None else sample_rate
        if not 0 < rate <= 1:
            raise ShadowError("the sample rate is above 0 and at most 1", 422)
        g = gates or self.floors
        if not g.stricter_or_equal(self.floors):
            raise ShadowError(
                "the pass criteria cannot be looser than this deployment's minimum", 422
            )
        other = self.store.releases(rel["connector_id"], ("shadow",))
        if other:
            raise ShadowError(
                f"{other[0]['release_id']} is already in shadow on this connector", 409
            )
        priv = self._privilege(rel["connector_id"])
        if priv["state"] == "blocked":
            raise ShadowError(
                "the source is blocked until an administrator reviews its access", 409
            )
        try:  # the mapping has to build over the source before anything is compared
            self._candidate(rel)
            self._resolve(rel["connector_id"])
        except Exception as e:
            raise ShadowError(
                f"the mapping cannot be built over the source: {type(e).__name__}", 409
            ) from e
        ref = self._reference(rel["connector_id"])
        self._move(
            rel,
            "shadow",
            by,
            "",
            activated_by=by,
            activated_at=_now(),
            privilege_snapshot=priv,
            settings={"sample_rate": rate, "max_queries_per_ask": MAX_QUERIES_PER_ASK},
            gates=asdict(g),
            reference_kind=ref.kind,
        )
        self._audit.record(
            "shadow.started",
            {
                "release": release_id,
                "connector": rel["connector_id"],
                "version": rel["version"],
                "by": by,
                "sample_rate": rate,
                "gates": asdict(g),
                "reference": ref.kind,
                "privilege_state": priv["state"],
                "privilege_fingerprint": priv.get("fingerprint"),
            },
        )
        return self.view(release_id)

    def set_rate(self, release_id: str, rate: float, by: str) -> dict[str, Any]:
        rel = self.get(release_id)
        if rel["state"] != "shadow":
            raise ShadowError("the sample rate can change only while a release is in shadow", 409)
        if not 0 <= rate <= 1:
            raise ShadowError("the sample rate is between 0 and 1", 422)
        old = (rel["settings"] or {}).get("sample_rate")
        self.store.update_release(
            release_id, settings={**(rel["settings"] or {}), "sample_rate": rate}
        )
        self._audit.record(
            "shadow.rate_changed", {"release": release_id, "by": by, "from": old, "to": rate}
        )
        return self.view(release_id)

    def promote(
        self,
        release_id: str,
        by: str,
        *,
        is_approver: bool,
        note: str = "",
        bind: Callable[[MappedConnector, MappingDoc], dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        rel = self.get(release_id)

        def refuse(why: str, status: int = 409, report_id: str | None = None) -> ShadowError:
            self._audit.record(
                "shadow.promotion_refused",
                {"release": release_id, "by": by, "reason": why, "report": report_id},
            )
            return ShadowError(why, status)

        if not is_approver:
            raise refuse("the approver role is needed to promote a release", 403)
        if by == rel["author"] or by in rel["reviewers"]:
            raise refuse(
                "the person who promotes must be someone other than the author of the mapping "
                "or anyone who reviewed it",
                403,
            )
        if rel["state"] != "shadow":
            raise refuse(f"only a release in shadow can be promoted; this one is {rel['state']}")
        rep = self.report(release_id)
        report_id = self._store_report(release_id, by, rep)
        if not rep["passing"]:
            failed = [c["detail"] for c in rep["checks"] if not c["ok"]]
            raise refuse("the shadow report does not pass: " + "; ".join(failed), 409, report_id)
        now = self._privilege(rel["connector_id"])
        was = rel["privilege_snapshot"] or {}
        if now["state"] == "blocked":
            raise refuse(
                "the source is blocked until an administrator reviews its access", 409, report_id
            )
        if now.get("fingerprint") != was.get("fingerprint"):
            raise refuse(
                "the write privileges on the source changed since shadow began; "
                "start a new release so the comparison covers the account as it is now",
                409,
                report_id,
            )
        try:
            bound = self._disc.activate(rel["connector_id"], rel["version"], by, bind)
        except DiscoveryError as e:
            raise refuse(str(e), e.status, report_id) from e
        prev = [
            r
            for r in self.store.releases(rel["connector_id"], ("live",))
            if r["release_id"] != release_id
        ]
        for p in prev:
            self._move(
                p,
                "retired",
                by,
                f"replaced by {release_id}",
                retired_by=by,
                retired_at=_now(),
                retire_reason=f"replaced by {release_id}",
            )
        self._move(
            rel,
            "live",
            by,
            note,
            report_id,
            promoted_by=by,
            promoted_at=_now(),
            privilege_at_promotion=now,
        )
        self._audit.record(
            "shadow.promoted",
            {
                "release": release_id,
                "connector": rel["connector_id"],
                "version": rel["version"],
                "by": by,
                "author": rel["author"],
                "report": report_id,
                "agreement": rep["agreement"]["rate"],
                "compared": rep["queries"]["compared"],
                "replaced": [p["release_id"] for p in prev],
                "ask_bound": bool(bound.get("ask_bound")),
            },
        )
        return {
            **self.view(release_id),
            "ask_bound": bound.get("ask_bound", False),
            "ask_reason": bound.get("ask_reason"),
        }

    def retire(
        self, release_id: str, by: str, reason: str, unbind: Callable[[], None] | None = None
    ) -> dict[str, Any]:
        rel = self.get(release_id)
        if rel["state"] == "retired":
            raise ShadowError("this release is already retired", 409)
        if rel["state"] == "live":
            try:
                self._disc.deactivate(rel["connector_id"], by, unbind)
            except DiscoveryError as e:
                if e.status != 404:
                    raise
        self._move(
            rel, "retired", by, reason, retired_by=by, retired_at=_now(), retire_reason=reason
        )
        self._audit.record(
            "shadow.retired",
            {
                "release": release_id,
                "connector": rel["connector_id"],
                "version": rel["version"],
                "by": by,
                "was": rel["state"],
                "reason": reason,
            },
        )
        return self.view(release_id)

    # ---- activation outside the shadow path, kept in the same record ------------------------
    def record_direct_activation(
        self, connector_id: str, version: str, by: str, privilege: dict[str, Any]
    ) -> str | None:
        """Direct activation (no shadow period) leaves a live release in this store, marked as
        having skipped shadow, so that the store is the whole record of what has been live."""
        v = self._disc.store.version(connector_id, version)
        if v is None:
            return None
        live = self.store.releases(connector_id, ("live",))
        if any(r["version"] == version for r in live):
            return str(live[0]["release_id"])
        run = self._disc.store.get_run(v["run_id"]) or {}
        rid = "MR-" + uuid.uuid4().hex[:10]
        at = _now()
        self.store.add_release(
            {
                "release_id": rid,
                "connector_id": connector_id,
                "version": version,
                "content_hash": v["content_hash"],
                "yaml": v["yaml"],
                "run_id": v["run_id"],
                "author": run.get("created_by") or v["created_by"],
                "reviewers": v["reviewers"],
                "approved_by": v["approved_by"],
                "approved_at": v["approved_at"],
                "created_by": by,
                "created_at": at,
                "shadow_skipped": True,
                "state": "draft",
            }
        )
        self.store.add_transition(rid, None, "draft", by, at, "activated without a shadow period")
        for p in live:
            self._move(
                p,
                "retired",
                by,
                f"replaced by {rid}",
                retired_by=by,
                retired_at=at,
                retire_reason=f"replaced by {rid}",
            )
        rel = self.get(rid)
        self.store.update_release(rid, privilege_snapshot=privilege)
        self._move(rel, "shadow", by, "no shadow period", activated_by=by, activated_at=at)
        rel = self.get(rid)
        self._move(
            rel,
            "live",
            by,
            "no shadow period",
            promoted_by=by,
            promoted_at=at,
            privilege_at_promotion=privilege,
        )
        self._audit.record(
            "shadow.skipped",
            {
                "release": rid,
                "connector": connector_id,
                "version": version,
                "by": by,
                "note": "activated without a shadow period",
            },
        )
        return rid

    def record_direct_deactivation(self, connector_id: str, by: str) -> None:
        for r in self.store.releases(connector_id, ("live",)):
            self._move(
                r,
                "retired",
                by,
                "deactivated",
                retired_by=by,
                retired_at=_now(),
                retire_reason="deactivated",
            )
            self._audit.record(
                "shadow.retired",
                {
                    "release": r["release_id"],
                    "connector": connector_id,
                    "version": r["version"],
                    "by": by,
                    "was": "live",
                    "reason": "deactivated",
                },
            )

    # ---- sampling and running -------------------------------------------------------------
    def observe(self, ask_run_id: str, queries: Iterable[dict[str, Any]]) -> None:
        """Called by the ask path after the user's answer is stored. Takes copies, returns at
        once and never raises: a failure here must not reach the person who asked."""
        try:
            qs = [
                {"label": q.get("label", ""), "ir": json.loads(json.dumps(q["ir"]))}
                for q in queries
                if isinstance(q, dict) and q.get("ir")
            ][:MAX_QUERIES_PER_ASK]
            if not qs:
                return
            for rel in self.store.releases(None, ("shadow",)):
                rate = float((rel["settings"] or {}).get("sample_rate", 0))
                self.store.bump(rel["release_id"], "asks_seen")
                if not sampled(rel["release_id"], ask_run_id, rate):
                    continue
                try:
                    self._q.put_nowait(_Job(rel["release_id"], ask_run_id, qs))
                    self.store.bump(rel["release_id"], "asks_sampled")
                except queue.Full:
                    self.store.bump(rel["release_id"], "dropped_busy")
        except Exception:
            log.exception("shadow: could not take an ask for comparison")

    def wait_idle(self, timeout: float = 30.0) -> bool:
        """Block until queued comparisons are done. For tests and for a report that must be current."""
        import time

        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self._q.unfinished_tasks == 0:
                return True
            time.sleep(0.01)
        return False

    def _loop(self) -> None:
        while True:
            job = self._q.get()
            try:
                self._run_job(job)
            except Exception:
                log.exception("shadow: comparison failed")
                self._safe_bump(job.release_id, "worker_errors")
            finally:
                self._q.task_done()

    def _safe_bump(self, release_id: str, name: str) -> None:
        try:
            self.store.bump(release_id, name)
        except Exception:  # pragma: no cover
            log.exception("shadow: counter failed")

    def _doc(self, rel: dict[str, Any]) -> MappingDoc:
        with self._lock:
            d = self._docs.get(rel["release_id"])
            if d is None:
                d = self._docs[rel["release_id"]] = from_yaml(rel["yaml"])
            return d

    def _candidate(self, rel: dict[str, Any]) -> MappedConnector:
        return MappedConnector(self._resolve(rel["connector_id"]), self._doc(rel))

    def _run_job(self, job: _Job) -> None:
        rel = self.store.release(job.release_id)
        if rel is None or rel["state"] != "shadow":
            return
        ref = self._reference(rel["connector_id"])
        if ref.connector is None:
            self.store.bump(job.release_id, "no_reference", len(job.queries))
            return

        def build_candidate() -> tuple[ReadOnlyConnector, CountingConnector]:
            counted = CountingConnector(self._resolve(rel["connector_id"]))
            return MappedConnector(counted, self._doc(rel)), counted

        def build_reference() -> tuple[ReadOnlyConnector, CountingConnector]:
            base = ref.connector
            assert base is not None  # noqa: S101
            if isinstance(base, MappedConnector):  # count the source queries it issues
                counted = CountingConnector(base.inner)
                return MappedConnector(counted, base.doc), counted
            counted = CountingConnector(base)
            return counted, counted

        for i, q in enumerate(job.queries):
            ir = QueryIR.model_validate(q["ir"])
            tool = "query_aggregate" if ir.is_aggregate else "query_rows"
            a, b = run_both(build_reference, build_candidate, ir, tool)
            out = compare(ir, q.get("label", ""), a, b)
            self.store.add_comparison(
                job.release_id,
                {
                    "ask_run_id": job.ask_run_id,
                    "ordinal": i,
                    "at": _now(),
                    "label": str(q.get("label", ""))[:120],
                    "entity": ir.entity,
                    "tool": tool,
                    "outcome": out.outcome,
                    "kind": out.kind,
                    "reference_kind": ref.kind,
                    "ref_queries": a.queries,
                    "ref_rows": a.source_rows,
                    "ref_ms": round(a.ms, 3),
                    "shadow_queries": b.queries,
                    "shadow_rows": b.source_rows,
                    "shadow_ms": round(b.ms, 3),
                    "examples": out.examples,
                },
            )

    # ---- the report -----------------------------------------------------------------------
    def report(self, release_id: str) -> dict[str, Any]:
        rel = self.get(release_id)
        gates = Gates(**rel["gates"]) if rel["gates"] else self.floors
        rows = self.store.all_comparisons(release_id)
        counters = self.store.counters(release_id)
        by_outcome: dict[str, int] = {}
        kinds: dict[str, int] = {}
        for r in rows:
            by_outcome[r["outcome"]] = by_outcome.get(r["outcome"], 0) + 1
            if r["outcome"] == "disagree":
                kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
        compared = by_outcome.get("agree", 0) + by_outcome.get("disagree", 0)
        agreed = by_outcome.get("agree", 0)
        rate = round(agreed / compared, 4) if compared else 0.0
        lo, hi = wilson(agreed, compared) if compared else (0.0, 1.0)
        usable = [r for r in rows if r["outcome"] in {"agree", "disagree"}]
        ref_q, sh_q = (
            sum(r["ref_queries"] for r in usable),
            sum(r["shadow_queries"] for r in usable),
        )
        ref_r, sh_r = sum(r["ref_rows"] for r in usable), sum(r["shadow_rows"] for r in usable)
        ref_ms = [r["ref_ms"] for r in usable]
        sh_ms = [r["shadow_ms"] for r in usable]
        cost_ratio = round(sh_q / ref_q, 3) if ref_q else None
        lat_ratio = round(_pct(sh_ms, 0.95) / _pct(ref_ms, 0.95), 3) if _pct(ref_ms, 0.95) else None
        not_mapped = sorted(
            {
                f"{e['entity']}.{f.strip()}"
                for r in rows
                if r["outcome"] == "agree"
                for e in r["examples"]
                if e["kind"] == "fields_not_mapped"
                for f in e["note"].split(",")
            }
        )
        shadow_errors = kinds.get("shadow_error", 0)
        err_rate = round(shadow_errors / compared, 4) if compared else 0.0
        examples = [
            {**e, "ask_run_id": r["ask_run_id"], "at": r["at"], "kind_of_difference": r["kind"]}
            for r in sorted(rows, key=lambda x: -x["id"])
            if r["outcome"] == "disagree"
            for e in r["examples"]
        ][:MAX_EXAMPLES_IN_REPORT]
        checks = [
            _check(
                "reference",
                rel["reference_kind"] not in {None, "none"} and not counters.get("no_reference"),
                "there is a path to compare with"
                if rel["reference_kind"] not in {None, "none"}
                else "there is nothing to compare with: no live mapping and no oracle",
            ),
            _check(
                "compared",
                compared >= gates.min_compared,
                f"{compared} queries compared, at least {gates.min_compared} needed",
            ),
            _check(
                "agreement",
                compared > 0 and rate >= gates.min_agreement,
                f"agreement {rate:.2%}, at least {gates.min_agreement:.2%} needed",
            ),
            _check(
                "errors",
                err_rate <= gates.max_shadow_error_rate,
                f"the mapping refused or failed on {shadow_errors} of {compared} queries "
                f"({err_rate:.2%}); at most {gates.max_shadow_error_rate:.2%} allowed",
            ),
        ]
        if gates.max_cost_ratio is not None:
            checks.append(
                _check(
                    "cost",
                    cost_ratio is None or cost_ratio <= gates.max_cost_ratio,
                    f"the mapping issues {cost_ratio if cost_ratio is not None else 'n/a'} source "
                    f"queries per reference query; at most {gates.max_cost_ratio} allowed",
                )
            )
        if gates.max_latency_ratio is not None:
            checks.append(
                _check(
                    "latency",
                    lat_ratio is None or lat_ratio <= gates.max_latency_ratio,
                    f"p95 latency is {lat_ratio if lat_ratio is not None else 'n/a'} times the "
                    f"reference; at most {gates.max_latency_ratio} allowed",
                )
            )
        return {
            "release_id": release_id,
            "connector_id": rel["connector_id"],
            "version": rel["version"],
            "state": rel["state"],
            "generated_at": _now(),
            "reference": rel["reference_kind"] or "none",
            "sample_rate": (rel["settings"] or {}).get("sample_rate"),
            "window": {
                "first": rows[0]["at"] if rows else None,
                "last": rows[-1]["at"] if rows else None,
            },
            "gates": asdict(gates),
            "asks": {
                "seen": counters.get("asks_seen", 0),
                "sampled": counters.get("asks_sampled", 0),
                "dropped_busy": counters.get("dropped_busy", 0),
                "without_reference": counters.get("no_reference", 0),
            },
            "queries": {
                "compared": compared,
                "agreed": agreed,
                "disagreed": by_outcome.get("disagree", 0),
                "shadow_errors": shadow_errors,
                "reference_errors": by_outcome.get("reference_error", 0),
            },
            "agreement": {"rate": rate, "wilson_low": round(lo, 4), "wilson_high": round(hi, 4)},
            "disagreement_kinds": dict(sorted(kinds.items())),
            "fields_not_mapped": not_mapped,
            "cost": {
                "reference_queries": ref_q,
                "shadow_queries": sh_q,
                "reference_rows": ref_r,
                "shadow_rows": sh_r,
                "queries_ratio": cost_ratio,
                "rows_ratio": round(sh_r / ref_r, 3) if ref_r else None,
            },
            "latency_ms": {
                "reference": {
                    "mean": round(sum(ref_ms) / len(ref_ms), 2) if ref_ms else 0.0,
                    "p50": _pct(ref_ms, 0.5),
                    "p95": _pct(ref_ms, 0.95),
                },
                "shadow": {
                    "mean": round(sum(sh_ms) / len(sh_ms), 2) if sh_ms else 0.0,
                    "p50": _pct(sh_ms, 0.5),
                    "p95": _pct(sh_ms, 0.95),
                },
                "p95_ratio": lat_ratio,
            },
            "examples": examples,
            "checks": checks,
            "passing": all(c["ok"] for c in checks),
        }

    def _store_report(self, release_id: str, by: str, body: dict[str, Any]) -> str:
        text = canonical_json(body)
        sha = hashlib.sha256(text.encode()).hexdigest()
        rid = "SR-" + uuid.uuid4().hex[:10]
        self.store.add_report(rid, release_id, body["generated_at"], by, text, sha)
        self._audit.record(
            "shadow.report_stored",
            {
                "release": release_id,
                "report": rid,
                "sha256": sha,
                "by": by,
                "compared": body["queries"]["compared"],
                "agreement": body["agreement"]["rate"],
                "passing": body["passing"],
            },
        )
        return rid


def _check(name: str, ok: bool, detail: str) -> dict[str, Any]:
    return {"name": name, "ok": bool(ok), "detail": detail}
