"""The calls the graphs and tools make on a vault. Both the stand-in vaults and `CaseVault`
satisfy them, so the orchestration package types against these and not against a class."""

from __future__ import annotations

from typing import Any, Protocol


class Tokeniser(Protocol):
    def token(self, kind: str, raw: str) -> str: ...
    def scrub(self, obj: Any) -> Any: ...
    def assert_clean(self, text: str) -> None: ...


class TriageVault(Tokeniser, Protocol):
    def register_rows(
        self, rows: list[dict[str, Any]], extra: dict[str, str] | None = None
    ) -> None: ...


class AskVault(Tokeniser, Protocol):
    def register(self, kind: str, values: list[str]) -> None: ...
    def lookup(self, tok: str) -> str | None: ...
