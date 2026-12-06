from __future__ import annotations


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
    """The credential or file can write. The connector refuses to start."""

    def __init__(self, findings: list[str]) -> None:
        super().__init__("write capability detected: " + "; ".join(findings))
        self.findings = findings


class InvalidRequest(ConnectorError):
    pass


class UnknownDataset(InvalidRequest):
    pass


class SourceTimeout(ConnectorError):
    pass
