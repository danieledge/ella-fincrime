from __future__ import annotations

from typing import Any


class ConnectorError(Exception):
    """Base class for connector failures."""


class ReadOnlyViolation(ConnectorError):
    """Something tried to write, or looked like it could. Never retried."""


class SqlRejected(ReadOnlyViolation):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class EgressDenied(ReadOnlyViolation):
    def __init__(self, reason: str, rule_id: str | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.rule_id = rule_id


class WriteCapabilityDetected(ReadOnlyViolation):
    """The account can write and no valid acknowledgement covers it. The connector does not start."""

    def __init__(self, findings: list[str], finding: Any = None) -> None:
        super().__init__("write capability detected: " + "; ".join(findings))
        self.findings = findings
        self.finding = finding  # a PrivilegeFinding when raised by the privilege gate


class InvalidRequest(ConnectorError):
    pass


class UnknownDataset(InvalidRequest):
    pass


class SourceTimeout(ConnectorError):
    pass


class PermissionDenied(ConnectorError):
    """The caller lacks the role for an administrative action."""
