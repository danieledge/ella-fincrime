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

from .names import ALLOW, DUAL_USE
from .textnorm import compact, fold, words

# A value ending in one of these is a company, which has no first or last name to match alone.
_ORG_WORDS = frozenset(
    [
        "ltd", "limited", "llc", "llp", "lp", "inc", "incorporated", "plc", "gmbh", "ag", "sa",
        "sarl", "bv", "nv", "srl", "spa", "corp", "corporation", "co", "company", "group",
        "holdings", "partners", "trust", "fund", "foundation", "bank",
    ]
)  # fmt: skip
_MIN_COMPACT = 3
_ID_MIN = 6
# What may sit between two bare initials for them to read as initials: "J. S.", "j-s", "j s".
_INITIAL_GAP = re.compile(r"^[ \t.\-]*$")
_DECIMAL_BEFORE = re.compile(r"\d\.$")
_DECIMAL_AFTER = re.compile(r"\.\d")


@dataclass(frozen=True)
class Match:
    start: int  # offsets in the original text
    end: int
    token: str


def _chunk_forms(chunk: str) -> list[tuple[str, ...]]:
    """The ways one space-delimited piece of a value can appear once folded: split at inner
    punctuation ("o", "brien") or glued ("obrien"). A hyphen or an apostrophe is written both
    ways in practice, and the text side always splits, so both are kept as variants."""
    split = tuple(words(fold(chunk)[0]))
    split_words = tuple(w[0] for w in split)
    glued = ("".join(c for c in fold(chunk)[0] if c != " "),)
    forms = [split_words]
    if len(split_words) > 1 and glued[0]:
        forms.append(glued)
    return [f for f in forms if f]


def _variants(raw: str, *, person: bool) -> tuple[set[tuple[str, ...]], set[tuple[str, ...]]]:
    """Word sequences of the folded text that count as a mention of this value. For a person
    that includes the other order, the first name alone, the last name alone, first and last
    with the middle names dropped, and initials. Returns (variants, weak): the weak ones are a
    single ordinary word taken from a longer name, matched only when the text capitalises it."""
    last_word = fold(raw)[0].split()[-1:] or [""]
    # an identifier or a company has no first name
    person = person and not any(c.isdigit() for c in raw) and last_word[0] not in _ORG_WORDS
    chunks = [_chunk_forms(c) for c in raw.split()]
    chunks = [c for c in chunks if c]
    if not chunks or len(chunks) > 6:
        ws = tuple(words(fold(raw)[0]))
        return ({tuple(w[0] for w in ws)} if ws else set()), set()
    out: set[tuple[str, ...]] = set()
    weak: set[tuple[str, ...]] = set()

    def combos(idx: list[int]) -> list[tuple[str, ...]]:
        res: list[tuple[str, ...]] = [()]
        for i in idx:
            res = [r + f for r in res for f in chunks[i]]
        return res

    n = len(chunks)
    order = list(range(n))
    out.update(combos(order))
    if 2 <= n <= 4:
        out.update(combos(order[::-1]))
        out.update(combos([*order[1:], 0]))  # rotation: "Smith Jane"
    if person and n >= 2:
        out.update(combos([0, n - 1]))
        out.update(combos([n - 1, 0]))
        last_forms = chunks[-1]
        if any(len("".join(f)) >= 3 for f in last_forms):
            f0 = chunks[0][0][0][0]  # first letter of the first name
            for lf in last_forms:
                out.add((f0, *lf))
                out.add((*lf, f0))
        if any(len("".join(f)) >= 3 for f in chunks[0]):
            for ff in chunks[0]:
                for lf in last_forms:
                    out.add((*ff, lf[0][0]))
        out.add((chunks[0][0][0][0], chunks[-1][0][0][0]))  # "j s" for J. S.
    if person:
        for forms in (chunks[0], chunks[-1]):  # first and last name alone, in every written form
            for f in forms:
                if len("".join(f)) >= 4 and "".join(f) not in ALLOW:
                    out.add(f)
        for forms in chunks:
            for f in forms:
                for w in f:
                    if len(w) >= 4 and w not in ALLOW and not w.isdigit():
                        out.add((w,))
                if len("".join(f)) >= 4 and "".join(f) not in ALLOW:
                    out.add(("".join(f),))
    if person and len(chunks) > 1:
        weak = {v for v in out if len(v) == 1 and v[0] in DUAL_USE}
        weak -= set(combos(list(range(len(chunks)))))  # the whole value is never weak
    return {v for v in out if v}, weak


class KnownMatcher:
    def __init__(self, part_kinds: frozenset[str] = frozenset({"PERSON", "NAME"})) -> None:
        self._part_kinds = part_kinds
        self._by_first: dict[str, dict[tuple[str, ...], str]] = {}
        self._ordered: dict[str, list[tuple[tuple[str, ...], str]]] = {}  # longest first, lazily
        self._ids: dict[str, str] = {}
        self._id_rx: re.Pattern[str] | None = None
        self._weak: set[tuple[str, ...]] = set()  # matched only when capitalised in the text
        self._strong: set[tuple[str, ...]] = set()
        self._n = 0

    def __len__(self) -> int:
        return self._n

    def add(self, kind: str, raw: str, token: str) -> None:
        folded = fold(raw)[0].strip()
        ws = tuple(folded.split())
        if not ws or len("".join(ws)) < _MIN_COMPACT:
            return
        self._n += 1
        variants, weak = _variants(raw, person=kind in self._part_kinds)
        self._weak |= weak
        self._strong |= variants - weak
        for v in variants:
            slot = self._by_first.setdefault(v[0], {})
            if v not in slot:
                slot[v] = token
                self._ordered.pop(v[0], None)
        comp = "".join(ws)
        if len(comp) >= _ID_MIN and any(c.isdigit() for c in comp):
            self._ids.setdefault(comp, token)
            self._id_rx = None

    def _candidates(self, first: str) -> list[tuple[tuple[str, ...], str]]:
        got = self._ordered.get(first)
        if got is None:
            got = sorted(self._by_first.get(first, {}).items(), key=lambda p: -len(p[0]))
            self._ordered[first] = got
        return got

    def find(self, text: str) -> list[Match]:
        folded, origin = fold(text)
        ws = words(folded)
        found: list[Match] = []
        i = 0
        while i < len(ws):
            hit = None
            for variant, token in self._candidates(ws[i][0]):
                n = len(variant)
                if i + n <= len(ws) and all(ws[i + k][0] == variant[k] for k in range(n)):
                    if (
                        variant in self._weak
                        and variant not in self._strong
                        and not text[origin[ws[i][1]]].isupper()
                    ):
                        continue  # "mark the alert": an ordinary word, not the name
                    if all(len(w) == 1 for w in variant) and not all(
                        _INITIAL_GAP.match(text[origin[ws[i + k][2] - 1] + 1 : origin[ws[i + k + 1][1]]])
                        for k in range(n - 1)
                    ):
                        continue  # two letters from either side of a bracket or a line break
                    if n == 1 and variant[0].isdigit():
                        s0, e0 = origin[ws[i][1]], origin[ws[i][2] - 1] + 1
                        if _DECIMAL_BEFORE.search(text[max(0, s0 - 2) : s0]) or _DECIMAL_AFTER.match(
                            text[e0 : e0 + 2]
                        ):
                            continue  # the whole or the fraction part of another number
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
