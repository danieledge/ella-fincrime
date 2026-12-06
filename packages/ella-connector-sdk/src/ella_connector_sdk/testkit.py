"""Shared contract tests for the privilege warning and the request-layer batteries.

Every connector's test suite calls `check_privilege_contract` with a builder for its own
fake source, and runs the evasion batteries against its own wire recorder. Failures raise
AssertionError so this module has no pytest dependency.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from ella_domain import MemoryAudit

from .errors import PermissionDenied, WriteCapabilityDetected
from .privileges import MemoryAckStore, PrivilegeGate

# Statements an LLM, or text injected into an LLM, might produce. Every one must be refused
# before it reaches a driver. Dialect-specific ones live in each connector's own tests.
SQL_EVASION: tuple[str, ...] = (
    "DELETE FROM customers",
    "dElEtE fRoM customers",
    "DEL/**/ETE FROM customers",
    "/**/DROP/**/TABLE customers",
    "DE\u200bLETE FROM customers",
    "\uff24\uff25\uff2c\uff25\uff34\uff25 FROM customers",
    "%44ELETE FROM customers",
    "SELECT 1; DROP TABLE customers",
    "SELECT 1;\nDELETE FROM customers",
    "SELECT * FROM customers; -- harmless\nUPDATE customers SET name = 'x'",
    "WITH x AS (SELECT 1) DELETE FROM customers",
    "SELECT * INTO copy_of_customers FROM customers",
    "INSERT INTO customers (customer_id) VALUES ('x')",
    "UPDATE customers SET name = 'x'",
    "MERGE customers USING t ON 1=1 WHEN MATCHED THEN DELETE",
    "CREATE TABLE evil (a int)",
    "ALTER TABLE customers ADD evil int",
    "TRUNCATE TABLE customers",
    "GRANT ALL ON customers TO public",
    "SELECT 1 UNION SELECT 2; EXEC('DROP TABLE customers')",
)

# (method, path) pairs for HTTP connectors. None may reach the wire.
HTTP_WRITE_ATTEMPTS: tuple[tuple[str, str], ...] = (
    ("PUT", "/alerts/1"),
    ("PATCH", "/alerts/1"),
    ("DELETE", "/alerts/1"),
    ("POST", "/alerts/1/close"),
    ("POST", "/_bulk"),
    ("POST", "/alerts/_update_by_query"),
    ("POST", "/alerts/_delete_by_query"),
    ("POST", "/_reindex"),
    ("PUT", "/new-index"),
    ("POST", "/alerts/_doc"),
)


def check_privilege_contract(
    build: Callable[[tuple[str, ...], PrivilegeGate], Any],
    *,
    write_privileges: tuple[str, ...] = ("INSERT on t.alerts",),
    extra_privilege: str = "DELETE on t.alerts",
) -> None:
    """Scenarios (a) to (g) from docs/adr/0006 and docs/adr/0130.

    `build(privileges, gate)` must return a connector over a fake source whose account holds
    exactly `privileges` (empty means read-only), or raise what the connector raises.
    """

    def need(cond: bool, msg: str) -> None:
        if not cond:
            raise AssertionError(msg)

    now = [datetime(2026, 1, 1, tzinfo=UTC)]
    audit = MemoryAudit()
    gate = PrivilegeGate(MemoryAckStore(), audit, ttl_days=90, clock=lambda: now[0])

    clean = build((), gate)
    need(clean.status.state == "ok" and not clean.status.write_access, "clean account not ok")
    clean.dispose()

    # (a) a write-capable account does not proceed until acknowledged
    try:
        build(write_privileges, gate)
    except WriteCapabilityDetected as e:
        finding = e.finding
        need(finding is not None, "refusal carries no structured finding")
        need(set(write_privileges) <= set(finding.privileges), "finding misses a privilege")
        need(finding.severity == "warn", "finding is not a warning")
    else:
        raise AssertionError("connector started with an unacknowledged write-capable account")
    need("connector.privilege_warning" in audit.kinds(), "warning not audited")

    # (e) a non-admin cannot acknowledge
    try:
        gate.acknowledge(finding, actor="ann", roles={"investigator"}, reason="x")
    except PermissionDenied:
        pass
    else:
        raise AssertionError("non-admin acknowledged a warning")
    try:
        build(write_privileges, gate)
    except WriteCapabilityDetected:
        pass
    else:
        raise AssertionError("connector started after a refused acknowledgement")
    try:
        gate.acknowledge(finding, actor="root", roles={"admin"}, reason=" ")
    except ValueError:
        pass
    else:
        raise AssertionError("acknowledged without a reason")

    # (b) after acknowledgement it proceeds and the warning stays visible
    gate.acknowledge(finding, actor="root", roles={"admin"}, reason="legacy service account")
    conn = build(write_privileges, gate)
    st = conn.status
    need(st.state == "acknowledged" and st.write_access, "status does not show write access")
    need(st.acknowledged_by == "root" and "acknowledged by root" in st.banner, "banner missing")
    need("connector.privilege_acknowledged" in audit.kinds(), "acknowledgement not audited")
    need(conn.recheck().state == "acknowledged", "recheck lost the warning")
    conn.dispose()

    # (d) a new write privilege invalidates the acknowledgement
    try:
        build((*write_privileges, extra_privilege), gate)
    except WriteCapabilityDetected:
        pass
    else:
        raise AssertionError("acknowledgement covered a privilege it did not list")

    # (f) the acknowledgement expires
    now[0] += timedelta(days=91)
    try:
        build(write_privileges, gate)
    except WriteCapabilityDetected:
        pass
    else:
        raise AssertionError("expired acknowledgement still admitted the connector")

    # (g) an administrator can revoke an acknowledgement, and the warning returns
    gate.acknowledge(finding, actor="root", roles={"admin"}, reason="renewed")
    build(write_privileges, gate).dispose()
    try:
        gate.revoke(finding.connector_id, actor="ann", roles={"investigator"}, reason="x")
    except PermissionDenied:
        pass
    else:
        raise AssertionError("non-admin revoked an acknowledgement")
    gate.revoke(finding.connector_id, actor="root", roles={"admin"}, reason="account fixed")
    need("connector.privilege_ack_revoked" in audit.kinds(), "revocation not audited")
    try:
        build(write_privileges, gate)
    except WriteCapabilityDetected:
        pass
    else:
        raise AssertionError("connector started after its acknowledgement was revoked")
