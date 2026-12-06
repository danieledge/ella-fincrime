"""The admission registry: where reports are stored and where routing asks "may this run?".

Rules enforced here, not by convention:
  * a report is stored with its hash and signature and is never updated or deleted
  * every read re-verifies the signature; a report that fails is treated as absent and audited
  * a deployment can be enabled only against a stored, verified, passing report that matches
    the deployment as configured now (id, alias, tier, endpoint host, prompt pack) and that a
    named approver, different from whoever ran the harness, has signed off
  * a deployment is usable for a task only if it is enabled and that task is in the report
  * `disable` is the kill switch; `suspend` is what drift detection uses. Both take effect on
    the next call
"""

from __future__ import annotations

import hashlib
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ella_connector_sdk.secretrefs import Secret, SecretResolver
from ella_domain import AuditSink, MemoryAudit

from ..credentials import resolve_key
from ..errors import NotAdmitted
from ..routing import Deployment
from .report import AdmissionReport, sign_body, verify

_SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (
    report_id TEXT PRIMARY KEY,
    deployment_id TEXT NOT NULL,
    body TEXT NOT NULL,
    body_sha256 TEXT NOT NULL,
    signature TEXT NOT NULL,
    key_id TEXT NOT NULL,
    passed INTEGER NOT NULL,
    run_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS approvals (
    report_id TEXT NOT NULL,
    approver TEXT NOT NULL,
    note TEXT NOT NULL,
    at TEXT NOT NULL,
    PRIMARY KEY (report_id, approver)
);
CREATE TABLE IF NOT EXISTS controls (
    deployment_id TEXT PRIMARY KEY,
    state TEXT NOT NULL,          -- enabled | disabled | suspended
    report_id TEXT,
    reason TEXT NOT NULL,
    at TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS reports_no_update BEFORE UPDATE ON reports
BEGIN SELECT RAISE(ABORT, 'reports are immutable'); END;
CREATE TRIGGER IF NOT EXISTS reports_no_delete BEFORE DELETE ON reports
BEGIN SELECT RAISE(ABORT, 'reports are immutable'); END;
CREATE TRIGGER IF NOT EXISTS approvals_no_update BEFORE UPDATE ON approvals
BEGIN SELECT RAISE(ABORT, 'approvals are immutable'); END;
CREATE TRIGGER IF NOT EXISTS approvals_no_delete BEFORE DELETE ON approvals
BEGIN SELECT RAISE(ABORT, 'approvals are immutable'); END;
"""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class AdmissionRegistry:
    def __init__(
        self,
        path: str | Path,
        signing_key: Secret,
        *,
        key_id: str = "k1",
        audit: AuditSink | None = None,
    ) -> None:
        raw = signing_key.reveal().encode()
        if len(raw) < 32:
            raise ValueError("the admission signing key must be at least 32 characters")
        self._key = hashlib.sha256(raw).digest()
        self._key_id = key_id
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.executescript(_SCHEMA)
        self.audit: AuditSink = audit or MemoryAudit()

    @classmethod
    def from_ref(
        cls,
        path: str | Path,
        ref: str,
        *,
        resolver: SecretResolver | None = None,
        audit: AuditSink | None = None,
    ) -> AdmissionRegistry:
        return cls(path, resolve_key(ref, resolver), audit=audit)

    # ---- reports ------------------------------------------------------------------------------
    def store(self, body: dict[str, Any], run_by: str) -> AdmissionReport:
        digest, sig = sign_body(body, self._key)
        rid = f"adm_{digest[:16]}"
        with self._lock:
            self._db.execute(
                "INSERT OR IGNORE INTO reports (report_id, deployment_id, body, body_sha256, signature, "
                "key_id, passed, run_by, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (rid, body["deployment"]["id"], _canon(body), digest, sig, self._key_id,
                 int(bool(body.get("passed"))), run_by, _now()),
            )  # fmt: skip
        self.audit.record("admission.report_stored", {"report_id": rid, "deployment": body["deployment"]["id"],
                                                      "passed": bool(body.get("passed")), "run_by": run_by})  # fmt: skip
        return AdmissionReport(rid, body, digest, sig, self._key_id)

    def get(self, report_id: str) -> AdmissionReport | None:
        import json

        row = self._db.execute(
            "SELECT body, body_sha256, signature, key_id FROM reports WHERE report_id=?",
            (report_id,),
        ).fetchone()
        if row is None:
            return None
        body = json.loads(row[0])
        if not verify(body, row[1], row[2], self._key):
            self.audit.record("admission.report_tampered", {"report_id": report_id})
            return None
        return AdmissionReport(report_id, body, row[1], row[2], row[3])

    def reports_for(self, deployment_id: str) -> list[AdmissionReport]:
        ids = [r[0] for r in self._db.execute(
            "SELECT report_id FROM reports WHERE deployment_id=? ORDER BY rowid DESC", (deployment_id,))]  # fmt: skip
        return [r for i in ids if (r := self.get(i)) is not None]

    def run_by(self, report_id: str) -> str:
        r = self._db.execute(
            "SELECT run_by FROM reports WHERE report_id=?", (report_id,)
        ).fetchone()
        return str(r[0]) if r else ""

    # ---- approval and control ---------------------------------------------------------------------
    def approve(self, report_id: str, approver: str, note: str = "") -> None:
        rep = self.get(report_id)
        if rep is None:
            raise NotAdmitted("no such report, or its signature does not verify")
        if not rep.passed:
            raise NotAdmitted("a failing report cannot be approved")
        if approver == self.run_by(report_id):
            raise NotAdmitted(
                "the approver must be someone other than the person who ran the harness"
            )
        with self._lock:
            self._db.execute(
                "INSERT OR IGNORE INTO approvals (report_id, approver, note, at) VALUES (?,?,?,?)",
                (report_id, approver, note[:500], _now()),
            )
        self.audit.record("admission.approved", {"report_id": report_id, "approver": approver})

    def _approved(self, report_id: str) -> bool:
        return (
            self._db.execute("SELECT 1 FROM approvals WHERE report_id=?", (report_id,)).fetchone()
            is not None
        )

    def _match(self, d: Deployment) -> tuple[AdmissionReport | None, str]:
        why = "no admission report is stored for this deployment"
        for rep in self.reports_for(d.id):
            if not rep.passed:
                why = "the latest report is failing" if why.startswith("no ") else why
                continue
            if rep.body["deployment"] != d.fingerprint():
                why = (
                    "the deployment changed since the report (alias, tier, endpoint or prompt pack)"
                )
                continue
            if not self._approved(rep.report_id):
                why = "the passing report has no approver sign-off"
                continue
            return rep, ""
        return None, why

    def enable(self, d: Deployment, by: str) -> AdmissionReport:
        with self._lock:
            rep, why = self._match(d)
            if rep is None:
                raise NotAdmitted(why)
            self._db.execute(
                "INSERT INTO controls (deployment_id, state, report_id, reason, at) VALUES (?,?,?,?,?) "
                "ON CONFLICT(deployment_id) DO UPDATE SET state=excluded.state, report_id=excluded.report_id, "
                "reason=excluded.reason, at=excluded.at",
                (d.id, "enabled", rep.report_id, f"enabled by {by}", _now()),
            )
        self.audit.record(
            "admission.enabled", {"deployment": d.id, "report_id": rep.report_id, "by": by}
        )
        return rep

    def _set(self, deployment_id: str, state: str, reason: str, by: str) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO controls (deployment_id, state, report_id, reason, at) VALUES (?,?,NULL,?,?) "
                "ON CONFLICT(deployment_id) DO UPDATE SET state=excluded.state, reason=excluded.reason, "
                "at=excluded.at",
                (deployment_id, state, reason[:300], _now()),
            )
        self.audit.record(
            f"admission.{state}", {"deployment": deployment_id, "reason": reason[:300], "by": by}
        )

    def disable(self, deployment_id: str, reason: str, by: str) -> None:
        self._set(deployment_id, "disabled", reason, by)

    def suspend(self, deployment_id: str, reason: str) -> None:
        self._set(deployment_id, "suspended", reason, "system")

    def state(self, deployment_id: str) -> str:
        r = self._db.execute(
            "SELECT state FROM controls WHERE deployment_id=?", (deployment_id,)
        ).fetchone()
        return str(r[0]) if r else "never_enabled"

    # ---- what routing asks ----------------------------------------------------------------------------
    def is_admitted(self, deployment: Deployment, task: str) -> tuple[bool, str]:
        st = self.state(deployment.id)
        if st != "enabled":
            return False, f"deployment is {st.replace('_', ' ')}"
        rep, why = self._match(deployment)
        if rep is None:
            return False, why
        if task not in rep.body.get("tasks", []):
            return False, f"task {task!r} is not covered by the admission report"
        return True, ""

    def admitted_provider_models(self, deployment: Deployment) -> list[str]:
        rep, _ = self._match(deployment)
        return list(rep.body.get("provider_models", [])) if rep else []


def _canon(body: dict[str, Any]) -> str:
    from ella_domain import canonical_json

    return canonical_json(body)
