"""Errors raised by the provider layer. Messages never contain a credential or a prompt."""

from __future__ import annotations


class LlmError(Exception):
    """Base class."""


class ConfigError(LlmError):
    pass


class ProviderError(LlmError):
    """The provider answered with an error, or could not be reached after the retries."""

    def __init__(self, message: str, *, status: int | None = None, retryable: bool = False) -> None:
        super().__init__(message)
        self.status = status
        self.retryable = retryable


class Cancelled(LlmError):
    pass


class BudgetExceeded(LlmError):
    """A per-run or per-day limit would be crossed, or the budget could not be checked.
    The call is not made."""


class PolicyDenied(LlmError):
    """Routing refused the call. `reason` is the recorded reason."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class NotAdmitted(PolicyDenied):
    pass


class ModelDrift(LlmError):
    """The provider reported a model other than the one that was admitted."""


class StructuredOutputError(LlmError):
    """The model's output did not match the schema, even after one repair attempt."""

    def __init__(self, message: str, *, raw: str = "") -> None:
        super().__init__(message)
        self.raw = raw


class ReplayMismatch(LlmError):
    """The request being replayed is not the one that was recorded."""
