"""Exceptions. None of them carries a raw value in its message."""

from __future__ import annotations


class VaultError(Exception):
    """Base class. Messages are safe to log and to show."""


class LeakBlocked(VaultError):
    """A raw identifying value, or something that looks like one, is about to leave the boundary.

    The run fails closed. Only the kinds and the count are in the message.
    """


class RehydrationDenied(VaultError, PermissionError):
    """The caller's role does not allow turning tokens back into values."""


class CaseShredded(VaultError):
    """The case's keys were destroyed; its tokens can no longer be resolved."""


class KeyError_(VaultError):
    """A key could not be unwrapped or a key reference is missing."""
