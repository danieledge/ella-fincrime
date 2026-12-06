"""Result handles.

Every query result is stored once as a handle (`h_...`). The model sees the handle id and a
compact summary computed by code and tokenised; the browser reads rows through the API under
the caller's own authorisation. Rows are kept raw on the server side only.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from ella_domain import canonical_json, sha256_hex
from ella_vault import PLACEHOLDER_REASON, is_free_text_key

from .semantic import SemanticModel
from .tokens import PersistentTokenVault

DEFAULT_TTL_S = 24 * 3600
SAMPLE_ROWS = 5
MAX_CATEGORIES = 8
MAX_PAGE = 200

_SCHEMA = """
CREATE TABLE IF NOT EXISTS handles (
    handle_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    run_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    evidence_id TEXT NOT NULL,
    row_count INTEGER NOT NULL,
    assumption INTEGER NOT NULL,
    schema TEXT NOT NULL,
    summary TEXT NOT NULL,
    provenance TEXT NOT NULL,
    rows TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS handles_no_update BEFORE UPDATE ON handles
BEGIN SELECT RAISE(ABORT, 'handles are immutable'); END;
"""


class Tokeniser(Protocol):
    def token(self, kind: str, raw: str) -> str: ...
    def scrub(self, obj: Any) -> Any: ...


@dataclass(frozen=True)
class HandleMeta:
    handle_id: str
    owner: str
    run_id: str
    created_at: str
    expires_at: str
    evidence_id: str
    row_count: int
    assumption: bool
    schema: list[dict[str, str]]
    summary: dict[str, Any]
    provenance: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "handle": self.handle_id, "run_id": self.run_id, "created_at": self.created_at,
            "expires_at": self.expires_at, "evidence_id": self.evidence_id,
            "row_count": self.row_count, "assumption": self.assumption, "schema": self.schema,
            "summary": self.summary, "provenance": self.provenance,
        }  # fmt: skip


def infer_schema(
    rows: list[dict[str, Any]], model: SemanticModel | None, entity: str, aliases: dict[str, str]
) -> list[dict[str, str]]:
    """Column list with a role and type. Names come from the source columns when known."""
    cols = list(rows[0]) if rows else list(aliases)
    out = []
    ds = model.datasets.get(entity) if model else None
    for c in cols:
        base = aliases.get(c, c)
        col = ds.columns.get(base) if ds else None
        if col is not None:
            out.append({"name": c, "role": col.role, "type": col.type, "surrogate": col.surrogate})
            continue
        vals = [r[c] for r in rows if r.get(c) is not None]
        numeric = bool(vals) and all(
            isinstance(v, int | float) and not isinstance(v, bool) for v in vals
        )
        out.append({"name": c, "role": "measure" if numeric else "dimension",
                    "type": "number" if numeric else "text", "surrogate": ""})  # fmt: skip
    return out


def _is_text_column(col: dict[str, str]) -> bool:
    return col["role"] == "text" or is_free_text_key(col["name"])


def _free_text(vault: Tokeniser, value: str, source: str) -> str:
    """A free-text cell goes through the vault's free-text gate. A vault without one cannot
    redact, so the cell is withheld."""
    gate = getattr(vault, "free_text", None)
    if gate is not None:
        return str(gate(value, source=source))
    return f"{vault.token('TEXT', value)} [{PLACEHOLDER_REASON}]"


def mask_rows(
    rows: list[dict[str, Any]], schema: list[dict[str, str]], vault: Tokeniser
) -> list[dict[str, Any]]:
    kinds = {c["name"]: c["surrogate"] for c in schema if c["surrogate"]}
    text_cols = {c["name"] for c in schema if _is_text_column(c) and not c["surrogate"]}
    out = []
    for r in rows:
        m: dict[str, Any] = {}
        for k, v in r.items():
            if k in text_cols and isinstance(v, str) and v.strip():
                m[k] = _free_text(vault, v, f"rows.{k}")
            elif k in kinds and isinstance(v, str) and v:
                kind = kinds[k]
                if kind.startswith("by:"):  # the family is named by another column of the row
                    kind = str(r.get(kind[3:]) or "").upper()
                m[k] = vault.token(kind, v) if kind else vault.scrub(v)
            else:
                m[k] = vault.scrub(v)
        out.append(m)
    return out


def summarise(
    rows: list[dict[str, Any]], schema: list[dict[str, str]], vault: Tokeniser
) -> dict[str, Any]:
    """Counts, ranges, category tallies and a small sample. Computed by code, tokenised."""
    stats: dict[str, Any] = {}
    cats: dict[str, Any] = {}
    for c in schema:
        name = c["name"]
        vals = [r[name] for r in rows if r.get(name) is not None]
        if c["role"] in ("measure",) and vals and all(isinstance(v, int | float) for v in vals):
            stats[name] = {
                "min": min(vals),
                "max": max(vals),
                "sum": round(sum(vals), 2),
                "n": len(vals),
            }
        elif _is_text_column(c):
            cats[name] = {
                "distinct": len({str(v) for v in vals})
            }  # values are free text: not listed
        elif c["role"] in ("dimension", "time") and vals:
            tally: dict[str, int] = {}
            for v in vals:
                tally[str(v)] = tally.get(str(v), 0) + 1
            if len(tally) <= MAX_CATEGORIES:
                cats[name] = dict(sorted(tally.items()))
            else:
                cats[name] = {"distinct": len(tally)}
    return {
        "row_count": len(rows),
        "columns": [{k: c[k] for k in ("name", "role", "type")} for c in schema],
        "stats": stats,
        "categories": vault.scrub(cats),
        "sample": mask_rows(rows[:SAMPLE_ROWS], schema, vault),
    }


def make_handle_id(run_id: str, evidence_id: str, ordinal: int, salt: str = "") -> str:
    """Deterministic so a replay finds its handles. The salt keeps handles composed for
    different callers of the same run apart; without it the first caller would own the
    row and everyone else would get a handle they cannot read."""
    key = f"{run_id}|{evidence_id}|{ordinal}"
    if salt:
        key += f"|{salt}"
    return "h_" + sha256_hex(key)[:12]


class HandleStore:
    def __init__(
        self, path: str | Path, vault: PersistentTokenVault, *, ttl_s: int = DEFAULT_TTL_S
    ) -> None:
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.executescript(_SCHEMA)
        self.vault, self._ttl = vault, ttl_s

    def create(
        self,
        *,
        owner: str,
        run_id: str,
        evidence_id: str,
        ordinal: int,
        rows: list[dict[str, Any]],
        schema: list[dict[str, str]],
        provenance: dict[str, Any],
        assumption: bool,
        now: datetime | None = None,
        salt: str = "",
    ) -> HandleMeta:
        now = now or datetime.now(UTC)
        hid = make_handle_id(run_id, evidence_id, ordinal, salt)
        summary = summarise(rows, schema, self.vault)
        meta = HandleMeta(
            hid, owner, run_id, now.isoformat(timespec="seconds"),
            (now + timedelta(seconds=self._ttl)).isoformat(timespec="seconds"),
            evidence_id, len(rows), assumption, schema, summary, provenance,
        )  # fmt: skip
        with self._lock:
            self._db.execute(
                "INSERT OR IGNORE INTO handles VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    hid, owner, run_id, meta.created_at, meta.expires_at, evidence_id, len(rows),
                    int(assumption), json.dumps(schema), canonical_json(summary),
                    canonical_json(provenance), canonical_json(rows),
                ),
            )  # fmt: skip
        return self.meta(hid, now=now) or meta

    def meta(self, handle_id: str, *, now: datetime | None = None) -> HandleMeta | None:
        with self._lock:
            r = self._db.execute(
                "SELECT handle_id, owner, run_id, created_at, expires_at, evidence_id, row_count, "
                "assumption, schema, summary, provenance FROM handles WHERE handle_id=?",
                (handle_id,),
            ).fetchone()
        if r is None:
            return None
        if (now or datetime.now(UTC)).isoformat() > r[4]:
            return None  # expired
        return HandleMeta(
            r[0], r[1], r[2], r[3], r[4], r[5], r[6], bool(r[7]),
            json.loads(r[8]), json.loads(r[9]), json.loads(r[10]),
        )  # fmt: skip

    def raw_rows(self, handle_id: str) -> list[dict[str, Any]]:
        with self._lock:
            r = self._db.execute(
                "SELECT rows FROM handles WHERE handle_id=?", (handle_id,)
            ).fetchone()
        return json.loads(r[0]) if r else []

    def page(
        self,
        meta: HandleMeta,
        *,
        offset: int = 0,
        limit: int = 50,
        sort: str | None = None,
        raw: bool = False,
    ) -> dict[str, Any]:
        """One page of rows. Raw values only when `raw`; the caller has decided that is allowed."""
        rows = self.raw_rows(meta.handle_id)
        if sort:
            key = sort.lstrip("-")
            if key not in {c["name"] for c in meta.schema}:
                raise ValueError(f"unknown sort column {key!r}")
            rows = sorted(
                rows,
                key=lambda r: (r.get(key) is None, r.get(key) if r.get(key) is not None else 0),
                reverse=sort.startswith("-"),
            )
        offset = max(0, offset)
        limit = max(1, min(limit, MAX_PAGE))
        page = rows[offset : offset + limit]
        if not raw:
            page = mask_rows(page, meta.schema, self.vault)
        return {
            "handle": meta.handle_id, "view": "raw" if raw else "masked", "offset": offset,
            "limit": limit, "row_count": meta.row_count, "columns": meta.schema, "rows": page,
        }  # fmt: skip
