"""The privacy gate between the profiles and any model.

`SafeCard` is the only shape a field takes on its way to a model: name, types, statistics,
format masks, detector labels, the candidate shortlist with its evidence, and code values only
for fields classed non-personal and only when they are frequent. There is no field for a
sampled value. Before a payload is sent, `LeakGate` looks for the run's own raw values in it
and runs the vault's pattern scanner over it. A hit blocks the call and is audited as counts
and kinds, never the value. The gate fails closed.
"""

from __future__ import annotations

import json
from typing import Any

from ella_domain import AuditSink
from ella_vault import LeakBlocked, OutboundScanner, Tokeniser

from .model import CodeList, ColumnProfile, PiiFinding

MIN_RAW_LEN = 6  # shorter values are too common to look for as exact strings


class LeakGate:
    def __init__(self, audit: AuditSink | None, run_id: str) -> None:
        self._audit = audit
        self._run = run_id
        self._raw: set[str] = set()
        self._allowed: set[str] = set()

    def learn(self, values: list[Any]) -> None:
        for v in values:
            s = str(v).strip()
            if len(s) >= MIN_RAW_LEN and not isinstance(v, bool):
                self._raw.add(s)

    def allow(self, values: list[str]) -> None:
        """Values deliberately shown (frequent codes of a non-personal field)."""
        self._allowed.update(values)

    def check(self, payload: Any, where: str = "payload") -> None:
        text = payload if isinstance(payload, str) else json.dumps(payload, sort_keys=True)
        hits = 0
        for raw in self._raw - self._allowed:
            if raw in text:
                hits += 1
        kinds: dict[str, int] = {}
        res = OutboundScanner(None, sink=None).scan([(where, text)])
        for f in res.findings:
            kinds[f.kind] = kinds.get(f.kind, 0) + f.count
        if hits or kinds:
            if self._audit is not None:
                self._audit.record(
                    "discovery.leak_blocked",
                    {"run_id": self._run, "where": where, "raw_value_hits": hits, "kinds": kinds},
                )
            raise LeakBlocked(
                f"discovery payload blocked: {hits} sampled values and {sum(kinds.values())} "
                "identifier-shaped strings found"
            )


def safe_name(name: str, sensitive_terms: list[str], tokeniser: Tokeniser | None) -> str:
    """A table or field name, tokenised when it contains a term the firm marked sensitive."""
    low = name.lower()
    if any(t.lower() in low for t in sensitive_terms if t):
        return tokeniser.token("TERM", name) if tokeniser else "TERM_redacted"
    return name


def card(
    path: str,
    prof: ColumnProfile,
    pii: PiiFinding,
    codes: CodeList | None,
    shortlist: list[dict[str, Any]],
    *,
    sensitive_terms: list[str],
    tokeniser: Tokeniser | None,
) -> dict[str, Any]:
    stats: dict[str, Any] = {
        "inferred": prof.inferred, "declared": prof.declared_type, "null_rate": prof.null_rate,
        "distinct": prof.distinct, "uniqueness": prof.uniqueness,
    }  # fmt: skip
    for k in (
        "integer_only",
        "decimals",
        "negative_rate",
        "round_rate",
        "iso_country_rate",
        "iso_currency_rate",
        "alpha2_rate",
        "iban_valid_rate",
        "date_parse_rate",
        "has_offset_rate",
        "midnight_rate",
        "length_min",
        "length_max",
        "array_len_max",
    ):
        v = getattr(prof, k)
        if v is not None:
            stats[k] = v
    if pii.data_class in {"amount", "category", "unknown", "free_text"} and prof.quantiles:
        stats["quantiles"] = prof.quantiles
    out: dict[str, Any] = {
        "name": safe_name(path, sensitive_terms, tokeniser),
        "stats": stats,
        "class": pii.data_class,
        "masks": [[m, n] for m, n in prof.masks[:3]],
        "flags": prof.flags[:4],
        "shortlist": shortlist,
    }
    if codes is not None and codes.shown and codes.values:
        out["codes"] = [[v.value, v.count] for v in codes.values[:25]]
    return out
