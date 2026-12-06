"""Structure and definitions in documents, found without a model.

Every document, whatever its format, reaches this module as light Markdown (headings, tables,
list items, paragraphs). It finds three kinds of thing:

  * defined terms: glossary table rows, "Term: definition" entries under a definitions heading,
    and sentences such as "A wholesale customer is ..." or "Wholesale means ...";
  * field descriptions: table rows under a column or field header;
  * code tables: rows of (code, meaning) under a heading that names the field.

Each carries the line range (and page for a PDF) and the verbatim sentence, so a reviewer can
open the place it came from. A defined term also gets a `Claim`: the codes, thresholds and
status words in its definition, read with patterns. A claim is used to compare a document with
the code that implements the same term. It is never compiled into a concept.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ella_concepts import normalise


@dataclass
class Block:
    kind: str  # heading paragraph table list_item
    text: str
    start: int
    end: int
    level: int = 0
    rows: list[list[str]] = field(default_factory=list)
    path: tuple[str, ...] = ()  # heading path above this block


@dataclass
class Claim:
    codes: list[str] = field(default_factory=list)
    thresholds: list[Threshold] = field(default_factory=list)
    statuses: list[str] = field(default_factory=list)


@dataclass
class Threshold:
    measure: str  # turnover balance revenue ...
    period: str  # annual monthly daily or ''
    op: str  # gt gte lt lte
    value: float
    text: str


@dataclass
class DefinedTerm:
    term: str
    definition: str
    start: int
    end: int
    quote: str
    section: str
    how: str  # table | entry | sentence | heading
    claim: Claim = field(default_factory=Claim)
    page: int | None = None


@dataclass
class FieldDoc:
    name: str
    description: str
    start: int
    end: int
    values: list[str] = field(default_factory=list)


@dataclass
class CodeTable:
    heading: str
    codes: dict[str, str]
    start: int
    end: int


@dataclass
class ParsedDoc:
    blocks: list[Block]
    terms: list[DefinedTerm]
    fields: list[FieldDoc]
    code_tables: list[CodeTable]


_HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
_SEP_ROW = re.compile(r"^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_LIST = re.compile(r"^\s*(?:[-*+]|\d{1,3}[.)])\s+(.*)$")


def _cells(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def parse_blocks(text: str) -> list[Block]:
    lines = text.split("\n")
    blocks: list[Block] = []
    path: list[tuple[int, str]] = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        if not line.strip() or line.strip().startswith("<!--"):
            i += 1
            continue
        m = _HEADING.match(line)
        if m:
            lvl = len(m.group(1))
            while path and path[-1][0] >= lvl:
                path.pop()
            path.append((lvl, m.group(2).strip("# ").strip()))
            blocks.append(
                Block("heading", m.group(2), i + 1, i + 1, lvl, path=tuple(p for _, p in path))
            )
            i += 1
            continue
        here = tuple(p for _, p in path)
        if line.strip().startswith("|"):
            j = i
            rows: list[list[str]] = []
            while j < n and lines[j].strip().startswith("|"):
                if not _SEP_ROW.match(lines[j].strip()):
                    rows.append(_cells(lines[j]))
                j += 1
            blocks.append(Block("table", "\n".join(lines[i:j]), i + 1, j, rows=rows, path=here))
            i = j
            continue
        lm = _LIST.match(line)
        if lm:
            blocks.append(Block("list_item", lm.group(1).strip(), i + 1, i + 1, path=here))
            i += 1
            continue
        j = i
        buf = []
        while (
            j < n
            and lines[j].strip()
            and not _HEADING.match(lines[j])
            and not _LIST.match(lines[j])
            and not lines[j].strip().startswith("|")
        ):
            buf.append(lines[j].strip())
            j += 1
        blocks.append(Block("paragraph", " ".join(buf), i + 1, j, path=here))
        i = j
    return blocks


# ---- defined terms --------------------------------------------------------------------------

_STOP_TERMS = {"this", "that", "it", "there", "which", "who", "what", "these", "those", "he", "she"}
_DEF_HEADING = re.compile(r"(?i)\b(?:definitions?|glossary|terms|terminology)\b")
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'(])")
_SENT_DEF = [
    re.compile(
        r"^(?:A|An|The)\s+(?P<t>[A-Za-z][\w\- /]{1,48}?)\s+(?:is|are)\s+"
        r"(?:defined as|considered|any|a|an|one|those|the|deemed)\s+(?P<d>.{12,})$"
    ),
    re.compile(
        r"^(?:A|An|The)?\s*(?P<t>[A-Za-z][\w\- /]{1,48}?)\s+(?:means|refers to|is defined as|"
        r"are defined as|shall mean)\s+(?P<d>.{12,})$"
    ),
    re.compile(
        r"^(?P<t>[A-Z][a-z][\w\- /]{1,48}?)\s+(?:are|is)\s+(?:those|any|all|customers|clients)\s+"
        r"(?P<d>.{8,})$"
    ),
]
_ENTRY = re.compile(
    r"^\**\s*(?P<t>[A-Za-z][\w\- /]{1,40}?)\s*\**\s*[:\u2013\u2014]\s+(?P<d>.{15,})$"
)


def _clean_term(t: str) -> str | None:
    t = re.sub(r"[*_`]", "", t).strip(" -:")
    words = t.split()
    if not 1 <= len(words) <= 5 or words[0].lower() in _STOP_TERMS:
        return None
    if re.sub(r"^(?:a|an|the)\s+", "", t.lower()) in {"customer", "client", "account"}:
        return None
    return re.sub(r"(?i)^(?:a|an|the)\s+", "", t).strip()


_CODE_Q = re.compile(
    r"[\"'`\u2018\u2019\u201c\u201d]\s*([A-Za-z0-9_\-]{1,12})\s*[\"'`\u2018\u2019\u201c\u201d]"
)
_CODE_SHAPE = re.compile(r"\b([A-Z]{1,3}\d{1,2})\b")
_CODE_WORD = re.compile(
    r"(?i)\b(?:segments?|codes?|bands?|tiers?|categor(?:y|ies)|class(?:es)?)\s+"
    r"((?:[A-Z]{1,4}\d{0,2})(?:\s*(?:,|and|or|/)\s*(?:[A-Z]{1,4}\d{0,2}))*)\b"
)
_STATUS = re.compile(r"(?i)\b(active|dormant|inactive|closed|open|suspended)\b")
_UNIT = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "bn": 1e9, "billion": 1e9}
_THRESH = re.compile(
    r"(?i)(?:(?P<period>annual|yearly|monthly|daily|weekly)\s+)?"
    r"(?P<measure>turnover|revenue|income|balance|volume|assets|deposits|value|sales)"
    r"(?:\s+(?:is|of|was|be|exceeds?))?"
    r"\s+(?:(?P<cmp>of\s+at\s+least|at\s+least|of\s+over|over|above|exceeding|greater\s+than|"
    r"more\s+than|of\s+more\s+than|of|below|under|less\s+than|up\s+to|of\s+up\s+to|equal\s+to|"
    r">=|<=|>|<)\s*)?"
    r"(?:£|\$|€|gbp|usd|eur)?\s*(?P<num>\d[\d,]*(?:\.\d+)?)(?:\s?(?P<unit>k|thousand|m|million|bn|billion)\b)?"
    r"(?P<tail>\s+or\s+(?:more|less|above|below))?"
)


def extract_claim(text: str) -> Claim:
    claim = Claim()
    codes: list[str] = []
    for m in _CODE_Q.finditer(text):
        codes.append(m.group(1))
    for m in _CODE_WORD.finditer(text):
        codes.extend(re.findall(r"[A-Z]{1,4}\d{0,2}", m.group(1)))
    codes.extend(_CODE_SHAPE.findall(text))
    stop = {"A", "I", "OR", "AND", "THE", "NO", "OF"}
    claim.codes = sorted({c for c in codes if c.upper() not in stop})
    claim.statuses = sorted({s.lower() for s in _STATUS.findall(text)})
    for m in _THRESH.finditer(text):
        cmp_ = re.sub(r"\s+", " ", (m.group("cmp") or "").lower())
        tail = (m.group("tail") or "").lower()
        if not cmp_ and not tail:
            continue
        num = float(m.group("num").replace(",", ""))
        num *= _UNIT.get((m.group("unit") or "").lower(), 1.0)
        if (
            cmp_ in ("below", "under", "less than", "up to", "of up to", "<", "<=")
            or "less" in tail
            or "below" in tail
        ):
            op = "lte" if ("up to" in cmp_ or "or less" in tail or cmp_ == "<=") else "lt"
        elif (
            "at least" in cmp_
            or ">=" in cmp_
            or "or more" in tail
            or "or above" in tail
            or "equal" in cmp_
        ):
            op = "gte"
        elif cmp_ == "of":
            op = "gte" if tail else "gt"
        else:
            op = "gt"
        claim.thresholds.append(
            Threshold(
                m.group("measure").lower(),
                (m.group("period") or "").lower().replace("yearly", "annual"),
                op,
                num,
                m.group(0).strip(),
            )
        )
    return claim


def _term_from_sentence(sentence: str) -> tuple[str, str] | None:
    s = sentence.strip().rstrip(".")
    for rx in _SENT_DEF:
        m = rx.match(s)
        if m:
            t = _clean_term(m.group("t"))
            if t:
                return t, m.group("d").strip()
    return None


def _find_terms(blocks: list[Block]) -> list[DefinedTerm]:
    out: list[DefinedTerm] = []
    seen: set[tuple[str, int]] = set()

    def add(
        term: str, definition: str, b: Block, how: str, quote: str, line: int | None = None
    ) -> None:
        key = (normalise(term).__repr__(), line or b.start)
        if key in seen:
            return
        seen.add(key)
        sec = " > ".join(b.path)
        out.append(
            DefinedTerm(
                term.strip(), definition.strip(), line or b.start, b.end if line is None else line,
                quote.strip(), sec, how, extract_claim(definition),
            )
        )  # fmt: skip

    for idx, b in enumerate(blocks):
        in_defs = any(_DEF_HEADING.search(p) for p in b.path)
        if b.kind == "table" and len(b.rows) >= 2:
            head = [h.lower() for h in b.rows[0]]
            ti = next(
                (i for i, h in enumerate(head) if re.search(r"\b(term|concept|name)\b", h)), None
            )
            di = next(
                (i for i, h in enumerate(head) if re.search(r"definition|meaning|description", h)),
                None,
            )
            if (
                ti is not None
                and di is not None
                and ti != di
                and not any(re.search(r"\b(column|field|attribute|code)\b", h) for h in head)
            ):
                for k, row in enumerate(b.rows[1:], start=2):
                    if len(row) > max(ti, di) and row[ti] and row[di]:
                        t = _clean_term(row[ti])
                        if t:
                            add(t, row[di], b, "table", row[di], b.start + k)
        elif b.kind in ("paragraph", "list_item"):
            if in_defs:
                m = _ENTRY.match(b.text)
                if m:
                    t = _clean_term(m.group("t"))
                    if t:
                        add(t, m.group("d"), b, "entry", b.text)
                        continue
            for sent in _SENT_SPLIT.split(b.text):
                hit = _term_from_sentence(sent)
                if hit:
                    add(hit[0], hit[1], b, "sentence", sent)
        elif b.kind == "heading" and in_defs and b.level >= 2 and not _DEF_HEADING.search(b.text):
            nxt = blocks[idx + 1] if idx + 1 < len(blocks) else None
            if nxt is not None and nxt.kind == "paragraph" and len(nxt.text) > 25:
                t = _clean_term(b.text)
                if t:
                    add(t, nxt.text, nxt, "heading", nxt.text)
    return out


def _find_fields(blocks: list[Block]) -> list[FieldDoc]:
    out: list[FieldDoc] = []
    for b in blocks:
        if b.kind != "table" or len(b.rows) < 2:
            continue
        head = [h.lower() for h in b.rows[0]]
        ni = next(
            (i for i, h in enumerate(head) if re.search(r"\b(column|field|attribute)\b", h)), None
        )
        di = next(
            (i for i, h in enumerate(head) if re.search(r"description|meaning|definition", h)), None
        )
        vi = next((i for i, h in enumerate(head) if re.search(r"values?|codes?|allowed", h)), None)
        if ni is None or di is None:
            continue
        for k, row in enumerate(b.rows[1:], start=2):
            if len(row) > max(ni, di) and re.fullmatch(r"`?[A-Za-z_][\w.]*`?", row[ni] or ""):
                vals = (
                    [v.strip(" `'\"") for v in re.split(r"[,;/]", row[vi]) if v.strip()]
                    if vi is not None and len(row) > vi
                    else []
                )
                out.append(FieldDoc(row[ni].strip("`"), row[di], b.start + k, b.start + k, vals))
    return out


def _find_code_tables(blocks: list[Block]) -> list[CodeTable]:
    out: list[CodeTable] = []
    for b in blocks:
        if b.kind != "table" or len(b.rows) < 2:
            continue
        head = [h.lower() for h in b.rows[0]]
        ci = next(
            (
                i
                for i, h in enumerate(head)
                if re.fullmatch(r"(?:code|value|segment|status)s?", h.strip())
            ),
            None,
        )
        mi = next(
            (i for i, h in enumerate(head) if re.search(r"meaning|label|description|name", h)), None
        )
        if ci is None or mi is None or ci == mi:
            continue
        codes = {
            r[ci].strip("`'\" "): r[mi]
            for r in b.rows[1:]
            if len(r) > max(ci, mi) and r[ci].strip("`'\" ")
        }
        if codes:
            out.append(CodeTable(b.path[-1] if b.path else head[ci], codes, b.start, b.end))
    return out


def parse_document(text: str) -> ParsedDoc:
    blocks = parse_blocks(text)
    return ParsedDoc(blocks, _find_terms(blocks), _find_fields(blocks), _find_code_tables(blocks))
