"""The one place the API asks "make this safe for a caller without raw access".

Everything that leaves the API for a viewer, and for anyone who did not ask for the raw view,
goes through a `Scrubber`. Today that is the vault stand-in. The tokenisation package that is
being built replaces it by implementing this one method; no route needs to change.
"""

from __future__ import annotations

from typing import Any, Protocol

from .auth import Principal


class Scrubber(Protocol):
    def scrub(self, obj: Any) -> Any:
        """Return a copy of `obj` with known raw values replaced by their tokens."""
        ...


class VaultScrubber:
    """Scrubs with whatever vault the services were built with."""

    def __init__(self, vault: Scrubber | None) -> None:
        self._vault = vault

    def scrub(self, obj: Any) -> Any:
        if self._vault is None:
            # No vault means the ask path is off. Nothing stored by it can reach a caller.
            return obj
        return self._vault.scrub(obj)


def may_see_raw(who: Principal) -> bool:
    """Raw values, compiled queries and query text are for investigators and administrators."""
    return who.at_least("investigator")
