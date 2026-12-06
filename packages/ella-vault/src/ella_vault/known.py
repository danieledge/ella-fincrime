"""Dictionary of the values a case already knows, matched against free text.

This is layer 1 of docs/privacy-llm-boundary.md section 3.7 and does most of the work: the
names in a case's free text are mostly the parties already in the case. Matching is on words
of folded text (case, accents, zero-width characters and punctuation ignored), so "SMITH,
Jane", "J. Smith" and "jane   smith" all hit the value "Jane Smith". Identifiers are also
matched with all separators removed, so "GB82 WEST 1234" hits "GB82WEST1234".

Cost: a lookup per word plus a regex over the compacted text for identifiers. Fine for a
case of thousands of values; a very large case would want a proper Aho-Corasick automaton.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .names import ALLOW
from .textnorm import compact, fold, words

_MIN_COMPACT = 3
_ID_MIN = 6


@dataclass(frozen=True)
class Match:
    start: int  # offsets in the original text
    end: int
    token: str


def _variants(ws: tuple[str, ...], *, person: bool) -> set[tuple[str, ...]]:
    out = {ws}
    if 2 <= len(ws) <= 3:
        out.add(tuple(reversed(ws)))
        out.add((*ws[1:], ws[0]))  # rotation: "Smith Jane"
        first, last = ws[0], ws[-1]
        if len(last) >= 3 and len(first) >= 2:
            out.add((first[0], last))
            out.add((last, first[0]))
        if len(first) >= 3 and len(last) >= 2:
            out.add((first, last[0]))
    if person:
        for w in ws:
            if len(w) >= 4 and w not in ALLOW and not w.isdigit():
                out.add((w,))
    return out


class KnownMatcher:
    def __init__(self, part_kinds: frozenset[str] = frozenset({"PERSON"})) -> None:
        self._part_kinds = part_kinds
        self._by_first: dict[str, list[tuple[tuple[str, ...], str]]] = {}
        self._ids: dict[str, str] = {}
        self._id_rx: re.Pattern[str] | None = None
        self._n = 0

    def __len__(self) -> int:
        return self._n

    def add(self, kind: str, raw: str, token: str) -> None:
        folded = fold(raw)[0].strip()
        ws = tuple(folded.split())
        if not ws or len("".join(ws)) < _MIN_COMPACT:
            return
        self._n += 1
        for v in _variants(ws, person=kind in self._part_kinds):
            slot = self._by_first.setdefault(v[0], [])
            if not any(x == v for x, _ in slot):
                slot.append((v, token))
                slot.sort(key=lambda p: -len(p[0]))
        comp = "".join(ws)
        if len(comp) >= _ID_MIN and any(c.isdigit() for c in comp):
            self._ids.setdefault(comp, token)
            self._id_rx = None

    def find(self, text: str) -> list[Match]:
        folded, origin = fold(text)
        ws = words(folded)
        found: list[Match] = []
        i = 0
        while i < len(ws):
            hit = None
            for variant, token in self._by_first.get(ws[i][0], ()):
                n = len(variant)
                if i + n <= len(ws) and all(ws[i + k][0] == variant[k] for k in range(n)):
                    hit = (n, token)
                    break  # longest first
            if hit:
                n, token = hit
                s, e = origin[ws[i][1]], origin[ws[i + n - 1][2] - 1] + 1
                found.append(Match(s, e, token))
                i += n
            else:
                i += 1
        found.extend(self._find_ids(text))
        return _merge(found)

    def _find_ids(self, text: str) -> list[Match]:
        if not self._ids:
            return []
        if self._id_rx is None:
            alts = sorted(self._ids, key=len, reverse=True)
            self._id_rx = re.compile("|".join(re.escape(a) for a in alts))
        comp, origin = compact(text)
        out: list[Match] = []
        for m in self._id_rx.finditer(comp):
            s, e = origin[m.start()], origin[m.end() - 1] + 1
            before = text[s - 1] if s > 0 else " "
            after = text[e] if e < len(text) else " "
            if not (before.isalnum() or after.isalnum()):
                out.append(Match(s, e, self._ids[m.group(0)]))
        return out

    def replace(self, text: str) -> tuple[str, list[Match]]:
        found = self.find(text)
        for m in reversed(found):
            text = text[: m.start] + m.token + text[m.end :]
        return text, found


def _merge(found: list[Match]) -> list[Match]:
    out: list[Match] = []
    for m in sorted(found, key=lambda m: (m.start, -(m.end - m.start))):
        if out and m.start < out[-1].end:
            if m.end > out[-1].end and (m.end - m.start) > (out[-1].end - out[-1].start):
                out[-1] = m
            continue
        out.append(m)
    return out
