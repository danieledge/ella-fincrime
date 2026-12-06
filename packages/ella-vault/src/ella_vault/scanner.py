"""The outbound payload scanner: the last check before a request reaches a T1 or T2 model.

It looks for two things in every string of the request (messages, tool definitions, schemas):

  * a value the vault knows for this case, in any of the matcher's variants
  * an identifier-shaped value or a likely personal name from the pattern detectors

Any hit blocks the request. It is blocked, not redacted and sent: redaction is the scrubber's
job and a hit here means the scrubber missed something, which is a defect to see. The event
carries the kinds, the count and where in the request it was, never the value, and goes to the
audit sink as `leak.blocked`.

Tokens, handle ids and evidence ids are blanked before the pattern pass so that they do not
trigger it.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ella_domain import AuditSink

from .detectors import PERSONAL, detect
from .errors import LeakBlocked

if TYPE_CHECKING:
    from .vault import CaseVault

_SAFE_SHAPES = re.compile(
    r"\b[A-Z]{2,12}_\d{3,}\b|\bh_[0-9a-f]{8,}\b|\bEV-[A-Za-z0-9_\-]+\b|\bint_[0-9a-f]{6,}\b|\b[0-9a-f]{32,64}\b"
)
SCAN_MIN_CONFIDENCE = 0.6


@dataclass(frozen=True)
class Finding:
    kind: str  # token type for a known value, detector kind for a pattern hit
    source: str  # known | pattern | deny_pattern
    where: str  # for example messages[1] or tools[0].parameters
    count: int = 1


@dataclass(frozen=True)
class ScanResult:
    findings: tuple[Finding, ...]

    @property
    def ok(self) -> bool:
        return not self.findings

    def summary(self) -> str:
        kinds: Counter[str] = Counter()
        for f in self.findings:
            kinds[f.kind] += f.count
        return ", ".join(f"{k} x{n}" for k, n in sorted(kinds.items()))


class OutboundScanner:
    def __init__(
        self,
        case: CaseVault | None,
        *,
        sink: AuditSink | None = None,
        block_kinds: frozenset[str] = PERSONAL,
        context: dict[str, Any] | None = None,
    ) -> None:
        self._case = case
        self._sink = sink if sink is not None else (case._v.audit if case else None)
        self._kinds = block_kinds
        self._context = context or {}

    def scan(self, items: Iterable[tuple[str, str]]) -> ScanResult:
        found: list[Finding] = []
        deny = self._case._v.deny_patterns if self._case else ()
        for where, text in items:
            if not text:
                continue
            if self._case is not None:
                try:
                    # the same folding the scrubber uses: case, accents, spacing, punctuation,
                    # and the partial forms of a name, so a copy in another form is a hit too
                    known = self._case.matcher.find(text)
                except Exception:  # fail closed: a scan that cannot run blocks the request
                    found.append(Finding("SCAN_ERROR", "known", where))
                    continue
                by_type = Counter(self._case.kind_of(m.token) or "KNOWN" for m in known)
                found.extend(Finding(t, "known", where, n) for t, n in by_type.items())
            for rx in deny:
                n = len(rx.findall(text))
                if n:
                    found.append(Finding("RAW_ID", "deny_pattern", where, n))
            blanked = _SAFE_SHAPES.sub(lambda m: " " * len(m.group(0)), text)
            counts = Counter(
                d.kind
                for d in detect(blanked)
                if d.kind in self._kinds and d.confidence >= SCAN_MIN_CONFIDENCE
            )
            found.extend(Finding(k, "pattern", where, n) for k, n in counts.items())
        return ScanResult(tuple(found))

    def check(self, items: Iterable[tuple[str, str]]) -> None:
        """Raise `LeakBlocked` and record a leak event, without the value, if anything is found."""
        res = self.scan(items)
        if res.ok:
            return
        if self._sink is not None:
            self._sink.record(
                "leak.blocked",
                {
                    "case_id": self._case.case_id if self._case else None,
                    "findings": [
                        {"kind": f.kind, "source": f.source, "where": f.where, "count": f.count}
                        for f in res.findings
                    ],
                    **self._context,
                },
            )
        raise LeakBlocked(f"outbound payload blocked: {res.summary()}")
