"""Stable surrogate tokens for the ask path, kept in the platform's own store.

The triage vault numbers tokens per run. A chat user types a token from an earlier answer
("PERSON_148"), so these have to survive between requests: each (kind, raw value) gets the
next number of its kind once and keeps it. This is still a stand-in for the tokenisation
gateway (docs/adr/0003); it is not a privacy control on its own.
"""

from __future__ import annotations

import re
import sqlite3
import threading
from pathlib import Path
from typing import Any

from ella_vault import (
    FreeTextMixin,
    KnownMatcher,
    LeakBlocked,
    is_free_text_key,
    is_instruction_key,
)

_RAW_ID_SHAPE = re.compile(r"\b(?:CUST|ACC|CP)-\d{4}\b")
TOKEN_SHAPE = re.compile(r"\b(?:PERSON|ACCT|MERCHANT|NAME)_\d+\b")
# A registered value is matched anywhere in outbound text, including inside a longer string. The
# exception is a short fragment (see `_relaxed`), which is matched where it stands on its own.
EMBEDDED_MIN = 8
_MIN_SCANNED = 3
_ALNUM = r"[^\W_]"


def _relaxed(raw: str) -> bool:
    """Only a value of one to three characters, or a short purely alphabetic one. Anything of
    four or more characters that holds a digit or punctuation is identifier-like and is matched
    as a plain substring."""
    return len(raw) <= 3 or (raw.isalpha() and len(raw) < EMBEDDED_MIN)


def _standalone(raw: str) -> re.Pattern[str]:
    """A short value as a whole word or number. "104" is not in "21045", and "Ada" is not in
    "Adams". It is in "ref 104.", "ID-104", "104.50", "104,105" and "(Ada)"."""
    left = f"(?<!{_ALNUM})" if raw[0].isalnum() else ""
    right = f"(?!{_ALNUM})" if raw[-1].isalnum() else ""
    return re.compile(left + re.escape(raw) + right)


class TokenLeak(LeakBlocked):
    """A raw identifying value is about to leave the boundary. A subclass of the vault's
    LeakBlocked, so `except LeakBlocked` catches both."""


class PersistentTokenVault(FreeTextMixin):
    def __init__(self, path: str | Path) -> None:
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS tokens (kind TEXT NOT NULL, raw TEXT NOT NULL, "
            "n INTEGER NOT NULL, PRIMARY KEY (kind, raw), UNIQUE (kind, n))"
        )
        self._fwd: dict[tuple[str, str], str] = {}
        self._rev: dict[str, str] = {}
        # Matching is on folded words (case, accents, spacing, punctuation), with partial forms
        # of names, so a copy that differs from the registered value only in form is still found.
        self._known = KnownMatcher()
        for kind, raw, n in self._db.execute("SELECT kind, raw, n FROM tokens ORDER BY n"):
            tok = f"{kind}_{n}"
            self._fwd[(kind, raw)] = tok
            self._rev[tok] = raw
            self._known.add(kind, raw, tok)

    def token(self, kind: str, raw: str) -> str:
        with self._lock:
            tok = self._fwd.get((kind, raw))
            if tok is not None:
                return tok
            n = self._db.execute(
                "SELECT COALESCE(MAX(n), 0) + 1 FROM tokens WHERE kind=?", (kind,)
            ).fetchone()[0]
            self._db.execute("INSERT INTO tokens (kind, raw, n) VALUES (?,?,?)", (kind, raw, n))
            tok = f"{kind}_{n}"
            self._fwd[(kind, raw)] = tok
            self._rev[tok] = raw
            self._known.add(kind, raw, tok)
            return tok

    def register(self, kind: str, values: list[str]) -> None:
        """Assign tokens in sorted order, so numbering is the same wherever the data came from."""
        with self._lock:
            new = [v for v in sorted(set(values)) if (kind, v) not in self._fwd]
            if not new:
                return
            n = self._db.execute(
                "SELECT COALESCE(MAX(n), 0) FROM tokens WHERE kind=?", (kind,)
            ).fetchone()[0]
            rows = [(kind, v, n + i + 1) for i, v in enumerate(new)]
            self._db.execute("BEGIN")  # one commit for the batch, not one per value
            try:
                self._db.executemany("INSERT INTO tokens (kind, raw, n) VALUES (?,?,?)", rows)
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            for k, v, num in rows:
                self._fwd[(k, v)] = f"{k}_{num}"
                self._rev[f"{k}_{num}"] = v
                self._known.add(k, v, f"{k}_{num}")

    def lookup(self, tok: str) -> str | None:
        """Token to raw, for the trusted side only (resolving a user's question to a query)."""
        return self._rev.get(tok)

    def scrub(self, obj: Any) -> Any:
        with self._lock:  # one thread may be registering values while another scrubs a reply
            self.register_typed(obj)
            return self._scrub(obj)

    def _scrub(self, obj: Any) -> Any:
        if isinstance(obj, str):
            out = obj
            for (_, raw), tok in sorted(self._fwd.items(), key=lambda kv: -len(kv[0][1])):
                if not raw or raw not in out:
                    continue
                if not _relaxed(raw):
                    out = out.replace(raw, tok)
                elif len(raw) >= _MIN_SCANNED or not raw.isdigit():
                    # one or two digits are every count and date there is, not an identifier
                    out = _standalone(raw).sub(tok, out)  # a token holds no backslash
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
        with self._lock:
            self._assert_clean(text)

    def _assert_clean(self, text: str) -> None:
        for _, raw in self._fwd:
            if len(raw) < _MIN_SCANNED or raw not in text:
                continue
            if not _relaxed(raw) or _standalone(raw).search(text):
                raise TokenLeak("a registered raw value is present in outbound text")
        try:
            found = self._known.find(text)
        except Exception as e:  # fail closed: a scan that cannot run is a block
            raise TokenLeak("the outbound scan could not run") from e
        if found:
            raise TokenLeak("a registered value is present in outbound text, in another form")
        if _RAW_ID_SHAPE.search(text):
            raise TokenLeak("an unregistered id-shaped value is present in outbound text")

    def rehydrate(self, text: str) -> str:
        return TOKEN_SHAPE.sub(lambda m: self._rev.get(m.group(0), m.group(0)), text)
