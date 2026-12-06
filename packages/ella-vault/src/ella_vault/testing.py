"""Helpers for tests and local runs: throwaway keys and role stand-ins. Not for production."""

from __future__ import annotations

from dataclasses import dataclass

from ella_connector_sdk.secretrefs import Secret

from .crypto import LocalKeyProvider, new_kek_secret, parse_kek


@dataclass(frozen=True)
class Who:
    subject: str
    roles: frozenset[str]


INVESTIGATOR = Who("ann", frozenset({"investigator"}))
VIEWER = Who("vic", frozenset({"viewer"}))
ADMIN = Who("root", frozenset({"admin"}))


def throwaway_provider(kid: str = "k1") -> LocalKeyProvider:
    k, key = parse_kek(Secret(new_kek_secret(kid)))
    return LocalKeyProvider.from_keys({k: key}, k)
