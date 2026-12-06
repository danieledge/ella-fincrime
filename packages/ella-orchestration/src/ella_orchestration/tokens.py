"""Placeholder tokenisation for the slice.

Known raw values are collected from fields classified as identifying, then every string
bound for a model is scrubbed of all of them. A pattern backstop catches id-shaped strings
nobody registered. This is a stand-in for the tokenisation gateway; it is not a privacy
control on its own (see docs/adr/0003).
"""

from __future__ import annotations

import re
from typing import Any, Literal

from ella_vault import (
    FreeTextMixin,
    KnownMatcher,
    LeakBlocked,
    is_free_text_key,
    is_instruction_key,
)

# field name -> token kind
FIELD_KINDS: dict[str, str] = {
    "customer_id": "CUST",
    "account_id": "ACCT",
    "counterparty_id": "CPTY",
    "counterparty_name": "ORG",
}
_RAW_ID_SHAPE = re.compile(r"\b(?:CUST|ACC|CP)-\d{4}\b")
TOKEN_SHAPE = re.compile(r"\b(?:PERSON|ORG|ACCT|CUST|CPTY)_\d+\b")


class LeakError(LeakBlocked):
    """A raw identifying value is about to leave the boundary. The run fails closed.
    A subclass of the vault's LeakBlocked, so `except LeakBlocked` catches both."""


class TokenVault(FreeTextMixin):
    def __init__(self) -> None:
        self._fwd: dict[str, str] = {}
        self._rev: dict[str, str] = {}
        self._counts: dict[str, int] = {}
        # Matching is on folded words (case, accents, spacing, punctuation), with partial forms
        # of names, so a copy that differs from the registered value only in form is still found.
        self._known = KnownMatcher()

    def token(self, kind: str, raw: str) -> str:
        if raw in self._fwd:
            return self._fwd[raw]
        self._counts[kind] = self._counts.get(kind, 0) + 1
        tok = f"{kind}_{self._counts[kind]}"
        self._fwd[raw] = tok
        self._rev[tok] = raw
        self._known.add(kind, raw, tok)
        return tok

    def register_rows(
        self, rows: list[dict[str, Any]], extra: dict[str, str] | None = None
    ) -> None:
        """Register values of classified fields, in row order, so token numbering is stable."""
        kinds = {**FIELD_KINDS, **(extra or {})}
        for row in rows:
            for field, kind in kinds.items():
                v = row.get(field)
                if isinstance(v, str) and v:
                    self.token(kind, v)

    def export(self) -> dict[str, str]:
        """Raw value to token. Holds raw values: keep it in a store the caller owns."""
        return dict(self._fwd)

    @classmethod
    def from_map(cls, raw_to_token: dict[str, str]) -> TokenVault:
        v = cls()
        for raw, tok in raw_to_token.items():
            kind, _, n = tok.rpartition("_")
            v._fwd[raw], v._rev[tok] = tok, raw
            v._known.add(kind, raw, tok)
            if n.isdigit():
                v._counts[kind] = max(v._counts.get(kind, 0), int(n))
        return v

    def scrub(self, obj: Any) -> Any:
        self.register_typed(obj)
        return self._scrub(obj)

    def _scrub(self, obj: Any) -> Any:
        if isinstance(obj, str):
            out = obj
            for raw in sorted(self._fwd, key=len, reverse=True):
                out = out.replace(raw, self._fwd[raw])
            return self._known.replace(out)[0]
        if isinstance(obj, list):
            return [self._scrub(x) for x in obj]
        if isinstance(obj, dict):
            return {k: self._scrub_value(k, v) for k, v in obj.items()}
        return obj

    def _scrub_value(self, key: Any, value: Any) -> Any:
        k = str(key)
        if isinstance(value, str):
            if is_free_text_key(k):
                return self.free_text(value, source=k)
            if is_instruction_key(k):
                return self.instruction_text(value, source=k)
        return self._scrub(value)

    def assert_clean(self, text: str) -> None:
        for raw in self._fwd:
            if raw in text:
                raise LeakError("a registered raw value is present in outbound text")
        try:
            found = self._known.find(text)
        except Exception as e:  # fail closed: a scan that cannot run is a block
            raise LeakError("the outbound scan could not run") from e
        if found:
            raise LeakError("a registered value is present in outbound text, in another form")
        if _RAW_ID_SHAPE.search(text):
            raise LeakError("an unregistered id-shaped value is present in outbound text")

    def rehydrate(self, text: str) -> str:
        """Token to raw. For authorised display only; never on the path to a model."""
        return TOKEN_SHAPE.sub(lambda m: self._rev.get(m.group(0), m.group(0)), text)


def free_text_report(vault: TokenVault | Any, mark: int) -> dict[str, Any]:
    """What the free-text policy did during one run: the gate's status (policy, pipeline, the
    measured recall it rests on) and the notices of this run. Plain data for the API and the
    run record; it holds no text from the case."""
    return {"status": vault.free_text_status(), "notices": vault.free_text_notices(mark)}


def payload_label(vault: Any) -> Literal["freetext_scrubbed", "tokenised"]:
    """The routing label for a request built from this vault's text. A prompt that carries text
    a pipeline redacted is `freetext_scrubbed`, which the router lets through only while the
    free-text gate is open; anything else is `tokenised`."""
    redacted = any(n.get("code") == "free_text_redacted" for n in vault.free_text_notices())
    return "freetext_scrubbed" if redacted else "tokenised"
