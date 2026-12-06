"""The mapping store: per-case surrogate tokens, encrypted at rest.

One `Vault` owns the SQLite file and the key provider. `Vault.case(case_id)` returns a
`CaseVault`, the object the graphs and tools hold. It satisfies the small tokeniser protocols
in `protocols.py`, so it can be passed where the stand-in vaults were.

Token ids look like PERSON_417. Inside a case the same value always gets the same token.
Numbering starts at an offset derived from the case's own key, so PERSON_417 in one case and
PERSON_417 in another are unrelated and a reader of two cases cannot join them on tokens.

What is stored: the token, its type, an HMAC lookup tag (so a value can be found again
without a plaintext index) and the AES-GCM ciphertext of the value. The case's data key and
lookup key are stored only wrapped under the key-encryption key. Destroying them
(`shred_case`) makes every ciphertext unreadable, including in backups of the file.

`lookup` (token to value) is the trusted internal resolution the gateway uses to turn a
token the model or the user supplied back into a query argument. It never leaves the process.
Turning tokens in text back into values for a human is `Vault.rehydrate`, which needs a role
and writes an audit event.
"""

from __future__ import annotations

import os
import re
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from ella_domain import AuditSink, MemoryAudit

from .crypto import KeyProvider, hmac_tag, seal, unseal
from .errors import CaseShredded, KeyError_, LeakBlocked, RehydrationDenied
from .freetext import (
    DEFAULT_GATE,
    FreeTextGate,
    FreeTextMixin,
    is_free_text_key,
    is_instruction_key,
)
from .known import KnownMatcher
from .redact import RedactorError
from .textnorm import fold_value

TOKEN_RE = re.compile(r"\b([A-Z]{2,12})_(\d{3,})\b")
_KIND_RE = re.compile(r"^[A-Z]{2,12}$")
# Field name -> token type, for `register_rows` (the triage graph's call).
DEFAULT_FIELD_KINDS = {
    "customer_id": "CUST",
    "account_id": "ACCT",
    "counterparty_id": "CPTY",
    "counterparty_name": "ORG",
}
# Raw id shapes of the synthetic warehouse. A string of this shape in outbound text is blocked
# even if nobody registered it. A deployment sets its own shapes in `Vault(deny_patterns=...)`.
SYNTHETIC_ID_SHAPE = re.compile(r"\b(?:CUST|ACC|CP)-\d{4}\b")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS case_keys (
    case_id TEXT PRIMARY KEY,
    kek_id TEXT,
    wrapped_dek BLOB,
    wrapped_lookup BLOB,
    created_at TEXT NOT NULL,
    shredded_at TEXT
);
CREATE TABLE IF NOT EXISTS tokens (
    case_id TEXT NOT NULL,
    token TEXT NOT NULL,
    type TEXT NOT NULL,
    lookup_tag BLOB NOT NULL,
    ciphertext BLOB NOT NULL,
    card TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    created_by_tool TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (case_id, token),
    UNIQUE (case_id, type, lookup_tag)
);
CREATE TRIGGER IF NOT EXISTS tokens_no_update BEFORE UPDATE ON tokens
BEGIN SELECT RAISE(ABORT, 'tokens are immutable'); END;
"""


class HasRoles(Protocol):
    @property
    def subject(self) -> str: ...
    @property
    def roles(self) -> frozenset[str]: ...


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class _State:
    dek: bytes
    lookup_key: bytes
    fwd: dict[tuple[str, str], str] = field(default_factory=dict)  # (type, tag-hex) -> token
    rev: dict[str, str] = field(default_factory=dict)  # token -> raw
    kinds: dict[str, str] = field(default_factory=dict)  # token -> type
    counts: dict[str, int] = field(default_factory=dict)
    matcher: KnownMatcher = field(default_factory=KnownMatcher)
    loaded_at: float = 0.0


class Vault:
    def __init__(
        self,
        path: str | Path,
        keys: KeyProvider,
        *,
        audit: AuditSink | None = None,
        rehydrate_roles: frozenset[str] = frozenset({"investigator", "approver", "admin"}),
        cache_ttl_s: float = 300.0,
        clock: Callable[[], float] = time.monotonic,
        deny_patterns: tuple[re.Pattern[str], ...] = (SYNTHETIC_ID_SHAPE,),
        durable: bool = True,
        free_text: FreeTextGate | None = None,
    ) -> None:
        self._lock = threading.RLock()
        # Free text is withheld unless a gate with a qualified pipeline is given (freetext.py).
        self.free_text_gate: FreeTextGate = free_text or DEFAULT_GATE
        p = Path(path)
        new = not p.exists()
        self._db = sqlite3.connect(str(p), check_same_thread=False, isolation_level=None)
        if new:
            os.chmod(p, 0o600)
        self._db.executescript(_SCHEMA)
        # durable=False is for tests and evaluation runs: no fsync per token.
        self._db.execute(f"PRAGMA synchronous = {'FULL' if durable else 'OFF'}")
        self._keys = keys
        self.audit: AuditSink = audit or MemoryAudit()
        self._roles = rehydrate_roles
        self._ttl = cache_ttl_s
        self._clock = clock
        self.deny_patterns = deny_patterns
        self._states: dict[str, _State] = {}

    # ---- cases ------------------------------------------------------------------------
    def case(self, case_id: str) -> CaseVault:
        if not case_id or len(case_id) > 200:
            raise ValueError("case id must be 1 to 200 characters")
        self._state(case_id)  # creates keys on first use, fails if shredded
        return CaseVault(self, case_id)

    def _state(self, case_id: str) -> _State:
        with self._lock:
            st = self._states.get(case_id)
            if st is not None and self._clock() - st.loaded_at <= self._ttl:
                return st
            self._states.pop(case_id, None)
            row = self._db.execute(
                "SELECT kek_id, wrapped_dek, wrapped_lookup, shredded_at FROM case_keys "
                "WHERE case_id = ?",
                (case_id,),
            ).fetchone()
            if row is None:
                dek, lk = os.urandom(32), os.urandom(32)
                kid, wd = self._keys.wrap(dek, b"dek|" + case_id.encode())
                _, wl = self._keys.wrap(lk, b"lookup|" + case_id.encode())
                self._db.execute(
                    "INSERT INTO case_keys (case_id, kek_id, wrapped_dek, wrapped_lookup, "
                    "created_at) VALUES (?,?,?,?,?)",
                    (case_id, kid, wd, wl, _now()),
                )
                self.audit.record("vault.case_opened", {"case_id": case_id, "kek_id": kid})
            elif row[3] is not None:
                raise CaseShredded("the keys for this case were destroyed")
            else:
                kid, wd, wl = row[0], row[1], row[2]
                dek = self._keys.unwrap(kid, wd, b"dek|" + case_id.encode())
                lk = self._keys.unwrap(kid, wl, b"lookup|" + case_id.encode())
            st = _State(dek, lk, loaded_at=self._clock())
            for tok, typ, tag, ct in self._db.execute(
                "SELECT token, type, lookup_tag, ciphertext FROM tokens WHERE case_id = ? "
                "ORDER BY rowid",
                (case_id,),
            ):
                raw = unseal(dek, ct, f"{case_id}|{tok}".encode()).decode("utf-8")
                self._index(st, typ, tag.hex(), tok, raw)
            self._states[case_id] = st
            return st

    @staticmethod
    def _index(st: _State, typ: str, tag_hex: str, tok: str, raw: str) -> None:
        st.fwd[(typ, tag_hex)] = tok
        st.rev[tok] = raw
        st.kinds[tok] = typ
        st.counts[typ] = st.counts.get(typ, 0) + 1
        st.matcher.add(typ, raw, tok)

    def _mint(self, case_id: str, kind: str, raw: str, tool: str) -> str:
        with self._lock:
            st = self._state(case_id)
            tag = hmac_tag(st.lookup_key, kind, fold_value(raw) or raw.strip())
            hit = st.fwd.get((kind, tag.hex()))
            if hit is not None:
                return hit
            offset = int.from_bytes(hmac_tag(st.lookup_key, "offset", kind)[:2], "big") % 800
            tok = f"{kind}_{offset + st.counts.get(kind, 0) + 1:03d}"
            ct = seal(st.dek, raw.encode("utf-8"), f"{case_id}|{tok}".encode())
            self._db.execute(
                "INSERT INTO tokens (case_id, token, type, lookup_tag, ciphertext, created_at, "
                "created_by_tool) VALUES (?,?,?,?,?,?,?)",
                (case_id, tok, kind, tag, ct, _now(), tool),
            )
            self._index(st, kind, tag.hex(), tok, raw)
            return tok

    # ---- authorised rehydration -------------------------------------------------------
    def rehydrate(self, case_id: str, text: str, actor: HasRoles, purpose: str) -> str:
        """Tokens in `text` back to values. Needs a permitted role and a stated purpose.

        Every call is audited with the subject, the purpose and how many tokens were resolved,
        never the values. A denial is audited too.
        """
        if not (set(actor.roles) & self._roles) or not purpose.strip():
            self.audit.record(
                "vault.rehydrate_denied",
                {"case_id": case_id, "subject": actor.subject, "purpose_given": bool(purpose)},
            )
            raise RehydrationDenied("rehydration needs an investigator role and a stated purpose")
        st = self._state(case_id)
        n = 0

        def sub(m: re.Match[str]) -> str:
            nonlocal n
            raw = st.rev.get(m.group(0))
            if raw is None:
                return m.group(0)
            n += 1
            return raw

        out = TOKEN_RE.sub(sub, text)
        self.audit.record(
            "vault.rehydrate",
            {"case_id": case_id, "subject": actor.subject, "purpose": purpose[:200], "tokens": n},
        )
        return out

    # ---- lifecycle --------------------------------------------------------------------
    def shred_case(self, case_id: str, actor: HasRoles, reason: str) -> None:
        """Destroy the case keys and delete its rows. Only admins; audited."""
        if "admin" not in actor.roles:
            self.audit.record("vault.shred_denied", {"case_id": case_id, "subject": actor.subject})
            raise RehydrationDenied("only an administrator can shred a case")
        with self._lock:
            self._db.execute(
                "UPDATE case_keys SET wrapped_dek = NULL, wrapped_lookup = NULL, kek_id = NULL, "
                "shredded_at = ? WHERE case_id = ?",
                (_now(), case_id),
            )
            self._db.execute("DELETE FROM tokens WHERE case_id = ?", (case_id,))
            self._states.pop(case_id, None)
        self.audit.record(
            "vault.case_shredded", {"case_id": case_id, "subject": actor.subject, "reason": reason}
        )

    def rotate_kek(self) -> dict[str, int]:
        """Re-wrap every case key under the provider's current KEK. Returns count per old id."""
        moved: dict[str, int] = {}
        with self._lock:
            rows = self._db.execute(
                "SELECT case_id, kek_id, wrapped_dek, wrapped_lookup FROM case_keys "
                "WHERE shredded_at IS NULL"
            ).fetchall()
            for cid, old, wd, wl in rows:
                if old == self._keys.current_id:
                    continue
                dek = self._keys.unwrap(old, wd, b"dek|" + cid.encode())
                lk = self._keys.unwrap(old, wl, b"lookup|" + cid.encode())
                kid, nwd = self._keys.wrap(dek, b"dek|" + cid.encode())
                _, nwl = self._keys.wrap(lk, b"lookup|" + cid.encode())
                self._db.execute(
                    "UPDATE case_keys SET kek_id=?, wrapped_dek=?, wrapped_lookup=? "
                    "WHERE case_id=?",
                    (kid, nwd, nwl, cid),
                )
                moved[old] = moved.get(old, 0) + 1
        self.audit.record("vault.kek_rotated", {"moved": moved, "to": self._keys.current_id})
        return moved

    def kek_ids_in_use(self) -> dict[str, int]:
        rows = self._db.execute(
            "SELECT kek_id, COUNT(*) FROM case_keys WHERE shredded_at IS NULL GROUP BY kek_id"
        ).fetchall()
        return {k: n for k, n in rows}

    def evict(self) -> None:
        """Drop cached keys and plaintext maps. Called on a timer or on logout."""
        with self._lock:
            self._states.clear()

    def raw_ciphertexts(self, case_id: str) -> list[bytes]:
        """For tests and forensics: what the file actually holds."""
        return [r[0] for r in self._db.execute(
            "SELECT ciphertext FROM tokens WHERE case_id=?", (case_id,))]  # fmt: skip


# Dict keys whose string values are text a person typed. They go through the strict name
# heuristic (capitalised word pairs count as names) because nothing else can recognise a
# name the vault has never seen. The cost is a few over-redacted capitalised phrases in short
# questions, which the model can still read as tokens.
USER_TEXT_KEYS = frozenset(
    {"question", "utterance", "message", "note", "notes", "comment", "teach_text"}
)


class CaseVault(FreeTextMixin):
    """The vault as one case sees it. Satisfies `Tokeniser`, `TriageVault` and `AskVault`."""

    def __init__(self, vault: Vault, case_id: str) -> None:
        self._v = vault
        self.case_id = case_id
        self.free_text_gate: FreeTextGate = vault.free_text_gate

    @property
    def _st(self) -> _State:
        return self._v._state(self.case_id)

    # ---- minting and lookup -------------------------------------------------------------
    def token(self, kind: str, raw: str, *, tool: str = "") -> str:
        if not _KIND_RE.match(kind):
            raise ValueError("token type must be 2 to 12 capital letters")
        if not isinstance(raw, str) or not raw.strip():
            raise ValueError("cannot tokenise an empty value")
        return self._v._mint(self.case_id, kind, raw, tool)

    def register(self, kind: str, values: list[str]) -> None:
        for v in sorted({x for x in values if isinstance(x, str) and x.strip()}):
            self.token(kind, v, tool="register")

    def register_rows(
        self, rows: list[dict[str, Any]], extra: dict[str, str] | None = None
    ) -> None:
        kinds = {**DEFAULT_FIELD_KINDS, **(extra or {})}
        for row in rows:
            for f, kind in kinds.items():
                v = row.get(f)
                if isinstance(v, str) and v.strip():
                    self.token(kind, v, tool="register_rows")

    def lookup(self, tok: str) -> str | None:
        """Token to value, for the trusted side only: resolving a token in a query argument."""
        return self._st.rev.get(tok)

    def kind_of(self, tok: str) -> str | None:
        return self._st.kinds.get(tok)

    def known_values(self) -> list[tuple[str, str]]:
        """(token, raw) for every value in the case. Used by the scanner; never logged."""
        return list(self._st.rev.items())

    @property
    def matcher(self) -> KnownMatcher:
        return self._st.matcher

    def lookup_key(self) -> bytes:
        return self._st.lookup_key

    # ---- text -----------------------------------------------------------------------------
    def scrub(self, obj: Any) -> Any:
        """Every string in `obj` with known values and detected identifiers replaced by tokens.

        A string under a free-text key (`narrative`, `note`, `comment`, ...) goes through the
        free-text gate: redacted by a qualified pipeline, or replaced by a placeholder. A string
        under an instruction key (`question`) takes the strict scrub. Both are in freetext.py.

        Names in what a person typed are registered first, over the whole object, so a lowercase
        copy of one that appears earlier in the payload is replaced too."""
        self.register_typed(obj)
        return self._scrub(obj, "")

    def _scrub(self, obj: Any, path: str) -> Any:
        if isinstance(obj, str):
            from .scrub import FreeTextScrubber

            return FreeTextScrubber(self).scrub(obj, withhold_when_risky=False).text
        if isinstance(obj, list):
            return [self._scrub_item(x, path) for x in obj]
        if isinstance(obj, tuple):
            return tuple(self._scrub_item(x, path) for x in obj)
        if isinstance(obj, dict):
            return {
                k: self._scrub_value(k, v, f"{path}.{k}" if path else str(k))
                for k, v in obj.items()
            }
        return obj

    def _scrub_value(self, key: Any, value: Any, path: str) -> Any:
        k = str(key)
        if isinstance(value, str):
            if is_free_text_key(k):
                return self.free_text(value, source=path)
            if is_instruction_key(k) or k in USER_TEXT_KEYS:
                return self.instruction_text(value, source=path)
        elif isinstance(value, list | tuple) and (is_free_text_key(k) or k in USER_TEXT_KEYS):
            kept = [
                self.free_text(x, source=path) if isinstance(x, str) else self._scrub(x, path)
                for x in value
            ]
            return kept if isinstance(value, list) else tuple(kept)
        return self._scrub(value, path)

    def _scrub_item(self, item: Any, path: str) -> Any:
        return self._scrub(item, path)

    def instruction_text(self, text: str, *, source: str = "question") -> str:
        """What a person typed to ask something. Strict scrub, plus the pipeline when it is
        qualified. Withheld like free text only if the deployment's gate says so."""
        from .scrub import FreeTextScrubber

        gate = self.free_text_gate
        if gate.release.instruction_text == "gate":
            return self.free_text(text, source=source)
        out = FreeTextScrubber(self, strict=True).scrub(text, withhold_when_risky=False).text
        if gate.pipeline is not None and gate.is_open():
            try:
                out, _ = gate.pipeline.apply(
                    out, lambda kind, raw: self.token(kind, raw, tool="scrub")
                )
            except RedactorError:
                return self.free_text(text, source=source)
        return out

    def scrub_free_text(self, text: str, tier: str = "T1") -> str:
        """A long free-text field of a structured row: the same gate as any other free text."""
        return self.free_text(text, source="row", tier=tier)

    def assert_clean(self, text: str) -> None:
        """Raise `LeakBlocked` if known values or identifier patterns remain in `text`."""
        from .scanner import OutboundScanner

        OutboundScanner(self).check([("text", text)])


__all__ = ["DEFAULT_FIELD_KINDS", "TOKEN_RE", "CaseVault", "KeyError_", "LeakBlocked", "Vault"]
