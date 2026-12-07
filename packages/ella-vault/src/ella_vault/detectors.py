"""Deterministic detectors for identifiers in free text: patterns with checksums, plus a
dictionary and context heuristic for personal names.

This is the backstop, not the control. Structured fields are tokenised by classification and
known parties by the vault's own dictionary (`known.py`). These detectors catch what nobody
registered. Measured recall on the synthetic corpus is in `evaluation.py` and docs/adr/0033.

Presidio was considered (MIT) and not used: it needs spaCy and a downloaded model, which is
a large footprint for a backstop whose published recall on names is low (docs/privacy-llm-
boundary.md section 3.7), and its pattern recognisers are the same regexes written here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .names import ALLOW, FIRST_NAMES, SURNAMES
from .textnorm import strip_invisible

# detection kind -> token type
TOKEN_TYPE = {
    "EMAIL": "CONTACT", "PHONE": "CONTACT", "IBAN": "ACCT", "CARD": "ACCT", "CRYPTO": "ACCT",
    "NATIONAL_ID": "DOC", "POSTCODE": "ADDR", "ADDRESS": "ADDR", "IP": "DEVICE",
    "NAME": "PERSON", "DOB": "DOB", "URL": "URL",
}  # fmt: skip
# kinds that are personal data and block an outbound request. URL does not: it is replaced in
# free text (an exfiltration channel) but a link in a prompt is not an identifier.
PERSONAL = frozenset(TOKEN_TYPE) - {"URL"}


@dataclass(frozen=True)
class Detection:
    kind: str
    start: int
    end: int
    confidence: float
    source: str  # pattern | checksum | context | dictionary

    @property
    def token_type(self) -> str:
        return TOKEN_TYPE[self.kind]


def luhn_ok(digits: str) -> bool:
    if not 13 <= len(digits) <= 19 or not digits.isdigit():
        return False
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def iban_ok(compact: str) -> bool:
    if not 15 <= len(compact) <= 34:
        return False
    rearranged = compact[4:] + compact[:4]
    try:
        n = int("".join(str(int(c, 36)) for c in rearranged))
    except ValueError:
        return False
    return n % 97 == 1


_EMAIL = re.compile(
    r"[A-Za-z0-9._%+\-]{1,64}(?:@|\s?[\[(]at[\])]\s?)[A-Za-z0-9\-]+(?:(?:\.|\s?[\[(]dot[\])]\s?)"
    r"[A-Za-z0-9\-]+)*(?:\.|\s?[\[(]dot[\])]\s?)[A-Za-z]{2,}",
    re.I,
)
_IBAN = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}\d{2}(?:[ \-]?[A-Za-z0-9]{2,4}){3,8}(?![A-Za-z0-9])")
_CARD = re.compile(r"(?<![\d\-])(?:\d[ \-]?){12,18}\d(?![\d\-])")
_PHONE = [
    re.compile(r"(?<![\w+])(?:\+|00)\d{1,3}[\s().\-]?(?:\d[\s().\-]?){6,11}\d(?!\d)"),
    re.compile(r"(?<![\w.])0\d{2,4}[ \-]\d{3,4}[ \-]\d{3,4}(?![\w\-])"),
    re.compile(r"(?<![\w.])\(?\d{3}\)?[ .\-]\d{3}[ .\-]\d{4}(?![\w\-])"),
    re.compile(r"(?<![\w.])07\d{3}[ \-]?\d{6}(?!\d)"),
]
_NINO = re.compile(
    r"(?<![A-Za-z0-9])[A-CEGHJ-PR-TW-Z]{2}[ \-]?\d{2}[ \-]?\d{2}[ \-]?\d{2}[ \-]?[A-D](?![A-Za-z0-9])"
)
_SSN = re.compile(r"(?<![\d\-])\d{3}-\d{2}-\d{4}(?![\d\-])")
# "tin" is three letters that sit inside ordinary words (distinct, routine, listing), so it counts
# only as a word of its own (or its plural), written straight onto "no", "num" or "number", or in
# capitals at the end of a mixed-case name such as customerTIN.
_LABELLED_ID = re.compile(
    r"(?:passport|national\s+id|id\s+card|ni\s+number|nino|ssn|social\s+security|tax\s+id|"
    r"(?<![A-Za-z])tin(?:s?(?![A-Za-z])|(?=(?:no|num|number)(?![A-Za-z])))|"
    r"(?-i:(?<![A-Z])TIN(?:s)?(?![A-Za-z]))|"
    r"driving\s+licen[cs]e|licen[cs]e)\s*(?:no\.?|number|num|#|:)?\s*[:#]?\s*"
    r"(?P<v>(?=[A-Z0-9 \-]*\d)[A-Z0-9][A-Z0-9 \-]{5,17}[A-Z0-9])",
    re.I,
)
_POSTCODE = [
    re.compile(r"(?<![A-Za-z0-9])[A-Z]{1,2}\d[A-Z\d]?\s?\d[A-Z]{2}(?![A-Za-z0-9])"),
    re.compile(r"(?<![A-Za-z0-9])\d{4}\s?[A-Z]{2}(?![A-Za-z0-9])"),
    re.compile(r"(?<![\d\-])\d{5}-\d{4}(?![\d\-])"),
    re.compile(r"(?<![A-Za-z0-9])[A-Z]\d[A-Z] ?\d[A-Z]\d(?![A-Za-z0-9])"),
    re.compile(r"(?:zip|post\s?code|postal\s+code)\s*:?\s*(?P<v>\d{4,6})\b", re.I),
]
_IPV4 = re.compile(
    r"(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\d.])"
)
_IPV6 = re.compile(r"(?<![0-9A-Fa-f:])(?:[0-9A-Fa-f]{1,4}:){4,7}[0-9A-Fa-f]{1,4}(?![0-9A-Fa-f:])")
_URL = re.compile(r"(?:https?://|www\.)[^\s<>\"')\]]{3,}", re.I)
_CRYPTO = re.compile(
    r"(?<![A-Za-z0-9])(?:bc1[a-z0-9]{25,60}|[13][a-km-zA-HJ-NP-Z1-9]{25,34}|0x[a-fA-F0-9]{40})(?![A-Za-z0-9])"
)
_MONTH = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_DATE = rf"(?:\d{{4}}-\d{{2}}-\d{{2}}|\d{{1,2}}[/.\-]\d{{1,2}}[/.\-]\d{{2,4}}|\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTH}\.?,?\s+\d{{4}}|{_MONTH}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}})"
_DOB = re.compile(
    rf"(?:dob|d\.o\.b\.?|date\s+of\s+birth|born(?:\s+on)?|birthday)\s*[:\-]?\s*(?P<v>{_DATE})", re.I
)
_STREET = re.compile(
    r"\b(?:(?:flat|apt|apartment|unit|suite)\s+\d+[A-Za-z]?,?\s+)?\d{1,5}[A-Za-z]?\s+"
    r"(?:[A-Z][A-Za-z'\-]+\s+){1,3}"
    r"(?:Street|St|Road|Rd|Avenue|Ave|Lane|Ln|Close|Drive|Dr|Way|Court|Ct|Place|Pl|Square|"
    r"Terrace|Gardens|Crescent|Row|Walk|Hill|Grove|Mews|Boulevard|Blvd)\b\.?"
)
# Latin letters with accents count as letters, so "Zo\u00eb-Marie" is one word and not "Zo".
_LC = "a-z\u00df-\u00f6\u00f8-\u00ff\u0100-\u024f"
_UC = "A-Z\u00c0-\u00d6\u00d8-\u00de"
_NAME_WORD = rf"[{_UC}][{_LC}{_UC}'\u2019\-]{{1,24}}"
_TITLED = re.compile(
    rf"\b(?:Mr|Mrs|Ms|Miss|Mx|Dr|Prof|Sir|Dame|Herr|Frau|Mme|Mlle|Sig|Sra|Sr)\.?\s+"
    rf"(?P<v>{_NAME_WORD}(?:\s+{_NAME_WORD}){{0,2}})"
)
_LABELLED_NAME = re.compile(
    r"\b(?:name|beneficiary|payer|payee|sender|recipient|customer|client|account\s+holder|"
    r"attn|attention|signed|regards|sincerely|thanks|cheers|director|applicant|owner|"
    r"reviewed\s+by|contact|ref(?:erence)?\s+name)"
    rf"\s*[:\-,]?\s+(?P<v>{_NAME_WORD}(?:\s+{_NAME_WORD}){{1,2}})"
)
# After a bare preposition the next words are as often an organisation as a person, so a
# dictionary name must back it up.
_WEAK_LABELLED = re.compile(
    rf"\b(?:from|to|cc|re|by|with|and|met|called|spoke\s+to)\s+(?P<v>{_NAME_WORD}(?:\s+{_NAME_WORD}){{1,2}})"
)
_DEAR = re.compile(rf"\b(?:Dear|Hi|Hello)\s+(?P<v>{_NAME_WORD})\b")
_INITIAL_SURNAME = re.compile(
    r"(?<![A-Za-z])(?P<v>[A-Z](?:\.\s?|\s)(?:[A-Z]{3,20}|[A-Z][a-z]{2,20}))(?![A-Za-z])"
)
_CAP_PAIR = re.compile(
    rf"(?<![{_LC}{_UC}])(?P<a>{_NAME_WORD})\s+(?P<b>{_NAME_WORD})(?![{_LC}{_UC}])"
)
_UPPER_PAIR = re.compile(r"(?<![A-Za-z])(?P<a>[A-Z]{3,20})\s+(?P<b>[A-Z]{3,20})(?![A-Za-z])")


_IBAN_LEN = {
    "AD": 24, "AT": 20, "BE": 16, "BG": 22, "CH": 21, "CY": 28, "CZ": 24, "DE": 22, "DK": 18,
    "EE": 20, "ES": 24, "FI": 18, "FR": 27, "GB": 22, "GR": 27, "HR": 21, "HU": 28, "IE": 22,
    "IS": 26, "IT": 27, "LI": 21, "LT": 20, "LU": 20, "LV": 21, "MC": 27, "MT": 31, "NL": 18,
    "NO": 15, "PL": 28, "PT": 25, "RO": 24, "SE": 24, "SI": 19, "SK": 24, "SM": 27, "TR": 26,
}  # fmt: skip


def _iban_span(m: re.Match[str]) -> tuple[int, int, float] | None:
    """The IBAN inside a greedy match: the prefix of the right length, valid or at least shaped."""
    s = m.group(0)
    compact_idx = [i for i, c in enumerate(s) if c not in " -"]
    comp = "".join(s[i] for i in compact_idx).upper()
    want = _IBAN_LEN.get(comp[:2])
    if want and len(comp) >= want:
        end = m.start() + compact_idx[want - 1] + 1
        return (m.start(), end, 1.0 if iban_ok(comp[:want]) else 0.7)
    for n in range(min(len(comp), 34), 14, -1):
        if iban_ok(comp[:n]):
            return (m.start(), m.start() + compact_idx[n - 1] + 1, 1.0)
    return None


def _add(
    out: list[Detection],
    kind: str,
    m: re.Match[str],
    conf: float,
    src: str,
    group: str | None = None,
) -> None:
    if group and m.group(group) is not None:
        out.append(Detection(kind, m.start(group), m.end(group), conf, src))
    else:
        out.append(Detection(kind, m.start(), m.end(), conf, src))


def _allowed_name(word: str) -> bool:
    return word.casefold() in ALLOW


def _name_dictionary_hits(text: str, out: list[Detection]) -> None:
    for m in _CAP_PAIR.finditer(text):
        a, b = m["a"], m["b"]
        if _allowed_name(a) or _allowed_name(b):
            continue
        fa, fb = a.casefold(), b.casefold()
        if fa in FIRST_NAMES and (fb in SURNAMES or fb not in ALLOW):
            out.append(Detection("NAME", m.start(), m.end(), 0.8, "dictionary"))
        elif fa in SURNAMES and fb in FIRST_NAMES:
            out.append(Detection("NAME", m.start(), m.end(), 0.7, "dictionary"))
    for m in _UPPER_PAIR.finditer(text):
        fa, fb = m["a"].casefold(), m["b"].casefold()
        if fa in ALLOW or fb in ALLOW:
            continue
        if (fa in FIRST_NAMES and fb in SURNAMES) or (fa in SURNAMES and fb in FIRST_NAMES):
            out.append(Detection("NAME", m.start(), m.end(), 0.75, "dictionary"))
    # A name written as a single word is not detected here: a bare common surname is too
    # often an ordinary word. Known parties are caught by the vault dictionary instead.


def detect(raw_text: str, *, pairs: bool = False) -> list[Detection]:
    """All detections over `raw_text`, offsets in the original string, overlaps resolved.

    `pairs=True` adds a low-confidence NAME for any two consecutive capitalised words that are
    not in the allow-list. It raises recall on names nobody listed and also hits organisation
    names, so it is off by default and the strict scrubber setting turns it on.

    Zero-width characters are removed before matching and the offsets mapped back, so a name or
    an account number split by one does not get through.
    """
    text, origin = strip_invisible(raw_text)
    found: list[Detection] = []
    for m in _EMAIL.finditer(text):
        _add(found, "EMAIL", m, 1.0, "pattern")
    for m in _IBAN.finditer(text):
        hit = _iban_span(m)
        if hit:
            found.append(
                Detection(
                    "IBAN", hit[0], hit[1], hit[2], "checksum" if hit[2] == 1.0 else "pattern"
                )
            )
    for m in _CARD.finditer(text):
        digits = re.sub(r"[ \-]", "", m.group(0))
        if luhn_ok(digits):
            _add(found, "CARD", m, 1.0, "checksum")
    for m in _CRYPTO.finditer(text):
        _add(found, "CRYPTO", m, 0.9, "pattern")
    for m in _NINO.finditer(text):
        _add(found, "NATIONAL_ID", m, 0.9, "pattern")
    for m in _SSN.finditer(text):
        _add(found, "NATIONAL_ID", m, 0.9, "pattern")
    for m in _LABELLED_ID.finditer(text):
        _add(found, "NATIONAL_ID", m, 0.8, "context", "v")
    for rx in _PHONE:
        for m in rx.finditer(text):
            digits = re.sub(r"\D", "", m.group(0))
            if 8 <= len(digits) <= 15:
                _add(found, "PHONE", m, 0.9, "pattern")
    for m in _IPV4.finditer(text):
        _add(found, "IP", m, 0.9, "pattern")
    for m in _IPV6.finditer(text):
        _add(found, "IP", m, 0.9, "pattern")
    for m in _URL.finditer(text):
        _add(found, "URL", m, 0.9, "pattern")
    for m in _DOB.finditer(text):
        _add(found, "DOB", m, 0.95, "context", "v")
    for m in _STREET.finditer(text):
        _add(found, "ADDRESS", m, 0.85, "pattern")
    for i, rx in enumerate(_POSTCODE):
        for m in rx.finditer(text):
            _add(found, "POSTCODE", m, 0.8, "pattern", "v" if i == 4 else None)
    for rx, conf in ((_TITLED, 0.9), (_LABELLED_NAME, 0.8), (_DEAR, 0.6)):
        for m in rx.finditer(text):
            if not _allowed_name(m["v"].split()[0]):
                _add(found, "NAME", m, conf, "context", "v")
    for m in _WEAK_LABELLED.finditer(text):
        ws = m["v"].split()
        if any(w.casefold() in FIRST_NAMES or w.casefold() in SURNAMES for w in ws) and not any(
            _allowed_name(w) for w in ws
        ):
            _add(found, "NAME", m, 0.7, "context", "v")
    if pairs:
        # Overlapping scan: in "Is Zyxwen Quorthal" the first pair is rejected for its allowed
        # word, and the search must resume at the second word, not after the pair.
        pos = 0
        while True:
            pm = _CAP_PAIR.search(text, pos)
            if pm is None:
                break
            if not (_allowed_name(pm["a"]) or _allowed_name(pm["b"])):
                found.append(Detection("NAME", pm.start(), pm.end(), 0.55, "heuristic"))
                pos = pm.end()
            else:
                pos = pm.start("b")
    for m in _INITIAL_SURNAME.finditer(text):
        sur = re.sub(r"^[A-Z](?:\.\s?|\s)", "", m["v"])
        if sur.casefold() not in ALLOW and (sur.casefold() in SURNAMES or sur.isupper()):
            _add(found, "NAME", m, 0.7, "context", "v")
    _name_dictionary_hits(text, found)
    resolved = _resolve(found)
    return [
        Detection(d.kind, origin[d.start], origin[d.end - 1] + 1, d.confidence, d.source)
        for d in resolved
    ]


_PRIORITY = {
    "CARD": 9, "IBAN": 9, "CRYPTO": 8, "EMAIL": 8, "NATIONAL_ID": 7, "DOB": 7, "URL": 6,
    "IP": 6, "ADDRESS": 6, "PHONE": 5, "POSTCODE": 4, "NAME": 3,
}  # fmt: skip


def _resolve(found: list[Detection]) -> list[Detection]:
    """Drop a detection that overlaps a stronger one. Same-kind overlaps merge to the widest."""
    ordered = sorted(found, key=lambda d: (-_PRIORITY[d.kind], -d.confidence, -(d.end - d.start)))
    kept: list[Detection] = []
    for d in ordered:
        clash = [k for k in kept if d.start < k.end and k.start < d.end]
        if not clash:
            kept.append(d)
        elif all(k.kind == d.kind for k in clash):
            for k in clash:
                kept.remove(k)
            lo = min([d.start, *(k.start for k in clash)])
            hi = max([d.end, *(k.end for k in clash)])
            kept.append(
                Detection(
                    d.kind, lo, hi, max(d.confidence, *(k.confidence for k in clash)), d.source
                )
            )
    return sorted(kept, key=lambda d: d.start)
