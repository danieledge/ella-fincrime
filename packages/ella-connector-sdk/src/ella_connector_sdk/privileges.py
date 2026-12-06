"""Write-capability findings, administrator acknowledgement, and connector status.

Replaces the earlier rule that a connector refuses to start on a write-capable account
(docs/adr/0006). The privilege check still never mutates anything. Its result is a
structured finding. A connector starts only if there is no finding, or an administrator
has acknowledged exactly this set of privileges for this connector and the
acknowledgement has not expired. The warning is never hidden: `PrivilegeStatus` carries
it for as long as it is true, and it is logged at warn level on every connect.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol

from ella_domain import AuditSink, sha256_hex
from pydantic import BaseModel, ConfigDict

from .errors import PermissionDenied, WriteCapabilityDetected

log = logging.getLogger("ella.privileges")
ADMIN_ROLE = "admin"
DEFAULT_TTL_DAYS = 90


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PrivilegeFinding(_Frozen):
    connector_id: str
    privileges: tuple[str, ...]  # e.g. "INSERT on dbo.customers", sorted, de-duplicated
    severity: Literal["warn"] = "warn"

    @property
    def fingerprint(self) -> str:
        return sha256_hex("\n".join(self.privileges))[:32]


def make_finding(connector_id: str, privileges: Iterable[str]) -> PrivilegeFinding | None:
    found = tuple(sorted(set(privileges)))
    return PrivilegeFinding(connector_id=connector_id, privileges=found) if found else None


class Acknowledgement(_Frozen):
    connector_id: str
    fingerprint: str
    privileges: tuple[str, ...]
    acknowledged_by: str
    acknowledged_at: datetime
    expires_at: datetime
    reason: str


class AckStore(Protocol):
    def get(self, connector_id: str) -> Acknowledgement | None: ...
    def put(self, ack: Acknowledgement) -> None: ...
    def delete(self, connector_id: str) -> None: ...


class MemoryAckStore:
    def __init__(self) -> None:
        self._acks: dict[str, Acknowledgement] = {}

    def get(self, connector_id: str) -> Acknowledgement | None:
        return self._acks.get(connector_id)

    def put(self, ack: Acknowledgement) -> None:
        self._acks[ack.connector_id] = ack

    def delete(self, connector_id: str) -> None:
        self._acks.pop(connector_id, None)


class PrivilegeStatus(_Frozen):
    """What the connector-health API and the UI status strip show."""

    state: Literal["ok", "acknowledged", "blocked"] = "ok"
    write_access: bool = False
    privileges: tuple[str, ...] = ()
    fingerprint: str | None = None  # of the privilege set an acknowledgement is bound to
    acknowledged_by: str | None = None
    acknowledged_at: datetime | None = None
    expires_at: datetime | None = None
    reason: str | None = None
    verified: bool = True  # False when the source offers no way to inspect the account
    banner: str = ""

    @property
    def usable(self) -> bool:
        return self.state != "blocked"


CLEAN = PrivilegeStatus()


class PrivilegeGate:
    def __init__(
        self,
        store: AckStore | None = None,
        audit: AuditSink | None = None,
        *,
        ttl_days: int = DEFAULT_TTL_DAYS,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        from ella_domain import MemoryAudit

        self.store: AckStore = store or MemoryAckStore()
        self._audit: AuditSink = audit or MemoryAudit()
        self._ttl = ttl_days
        self._clock = clock

    def acknowledge(
        self,
        finding: PrivilegeFinding,
        *,
        actor: str,
        roles: Iterable[str],
        reason: str,
        ttl_days: int | None = None,
    ) -> Acknowledgement:
        if ADMIN_ROLE not in set(roles):
            self._audit.record(
                "connector.privilege_ack_denied",
                {"connector": finding.connector_id, "by": actor, "reason": "not an administrator"},
            )
            raise PermissionDenied("only an administrator can acknowledge a write-access warning")
        if not reason.strip():
            raise ValueError("a reason is required")
        now = self._clock()
        ack = Acknowledgement(
            connector_id=finding.connector_id,
            fingerprint=finding.fingerprint,
            privileges=finding.privileges,
            acknowledged_by=actor,
            acknowledged_at=now,
            expires_at=now + timedelta(days=ttl_days or self._ttl),
            reason=reason.strip(),
        )
        self.store.put(ack)
        self._audit.record(
            "connector.privilege_acknowledged",
            {
                "connector": ack.connector_id,
                "by": actor,
                "at": now.isoformat(),
                "privileges": list(ack.privileges),
                "fingerprint": ack.fingerprint,
                "reason": ack.reason,
                "expires_at": ack.expires_at.isoformat(),
            },
        )
        return ack

    def revoke(
        self, connector_id: str, *, actor: str, roles: Iterable[str], reason: str
    ) -> Acknowledgement:
        """Withdraw the current acknowledgement. The connector is blocked again at its next check.

        Administrator only, and a reason is required, as for acknowledging. The withdrawn
        record is written to the audit log in full, since the store keeps no history.
        """
        if ADMIN_ROLE not in set(roles):
            self._audit.record(
                "connector.privilege_revoke_denied",
                {"connector": connector_id, "by": actor, "reason": "not an administrator"},
            )
            raise PermissionDenied("only an administrator can revoke an acknowledgement")
        if not reason.strip():
            raise ValueError("a reason is required")
        ack = self.store.get(connector_id)
        if ack is None:
            raise LookupError("there is no acknowledgement to revoke")
        self.store.delete(connector_id)
        self._audit.record(
            "connector.privilege_ack_revoked",
            {
                "connector": connector_id,
                "by": actor,
                "at": self._clock().isoformat(),
                "reason": reason.strip(),
                "was_acknowledged_by": ack.acknowledged_by,
                "was_acknowledged_at": ack.acknowledged_at.isoformat(),
                "fingerprint": ack.fingerprint,
                "privileges": list(ack.privileges),
            },
        )
        return ack

    def admit(self, connector_id: str, finding: PrivilegeFinding | None) -> PrivilegeStatus:
        """Return the status, or raise WriteCapabilityDetected if the account may not be used."""
        if finding is None:
            return CLEAN
        ack = self.store.get(connector_id)
        valid = (
            ack is not None
            and ack.fingerprint == finding.fingerprint
            and self._clock() < ack.expires_at
        )
        payload = {
            "connector": connector_id,
            "severity": "warn",
            "privileges": list(finding.privileges),
            "acknowledged": valid,
        }
        self._audit.record("connector.privilege_warning", payload)
        if valid and ack is not None:
            status = PrivilegeStatus(
                state="acknowledged",
                write_access=True,
                privileges=finding.privileges,
                fingerprint=finding.fingerprint,
                acknowledged_by=ack.acknowledged_by,
                acknowledged_at=ack.acknowledged_at,
                expires_at=ack.expires_at,
                reason=ack.reason,
                banner=f"account has write access, acknowledged by {ack.acknowledged_by} "
                f"on {ack.acknowledged_at.date().isoformat()}",
            )
            log.warning("%s: %s", connector_id, status.banner)
            return status
        log.warning(
            "%s: account has write access and is not acknowledged: %s",
            connector_id,
            "; ".join(finding.privileges),
        )
        raise WriteCapabilityDetected(list(finding.privileges), finding)


def blocked_status(finding: PrivilegeFinding) -> PrivilegeStatus:
    return PrivilegeStatus(
        state="blocked",
        write_access=True,
        privileges=finding.privileges,
        fingerprint=finding.fingerprint,
        banner="account has write access and is not acknowledged",
    )


class PrivilegeMonitor:
    """Holds a connector's current privilege status and re-runs its read-only inspection.

    `inspect` returns the write-capable privileges found, or nothing. It must not mutate.
    `check` runs at connect and on every recheck. A refusal blocks the connector until a
    later check passes, and `require_usable` makes every verb fail closed while it is blocked.
    """

    def __init__(
        self,
        connector_id: str,
        gate: PrivilegeGate | None,
        inspect: Callable[[], Iterable[str]],
        *,
        verifiable: Callable[[], bool] = lambda: True,
    ) -> None:
        self._verifiable = verifiable
        self._id = connector_id
        self._gate = gate or PrivilegeGate()
        self._inspect = inspect
        self._status = CLEAN

    @property
    def status(self) -> PrivilegeStatus:
        return self._status

    def check(self) -> PrivilegeStatus:
        finding = make_finding(self._id, self._inspect())
        try:
            self._status = self._gate.admit(self._id, finding)
        except WriteCapabilityDetected:
            if finding is not None:
                self._status = blocked_status(finding)
            raise
        if not self._verifiable():
            note = "privileges unverified"
            self._status = self._status.model_copy(
                update={
                    "verified": False,
                    "banner": f"{self._status.banner}; {note}" if self._status.banner else note,
                }
            )
            log.warning("%s: %s", self._id, note)
        return self._status

    def require_usable(self) -> None:
        if self._status.state == "blocked":
            raise WriteCapabilityDetected(list(self._status.privileges))
