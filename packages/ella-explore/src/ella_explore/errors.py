"""Errors. Every refusal carries a code and a message that is safe to show the model."""

from __future__ import annotations


class ExploreError(Exception):
    """Base class."""


class Refused(ExploreError):
    """A control stopped a tool call. `message` goes to the model, so it names the rule and
    never a value."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class BudgetExhausted(ExploreError):
    def __init__(self, kind: str, limit: float, used: float) -> None:
        super().__init__(f"budget exhausted: {kind} (limit {limit:g}, used {used:g})")
        self.kind = kind
        self.limit = limit
        self.used = used
