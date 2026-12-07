"""Column classes for sources nobody has modelled, and the masking that follows from them.

With the typed query path the semantic layer says what each field is. Here nothing does, so
the class of a column is decided from what can be seen: its name (a hint that can only raise
the class), the values in a sample (pattern detectors, shape, cardinality), and its type. When
the evidence does not settle it the column is tokenised. The default is the strict one, so a
column with an obfuscated name and personal values is masked because of the values.

Classes:
  number    kept as is (amounts, counts, measures)
  date      kept as is (ISO date or time text, or a time-named integer)
  category  kept as is; few distinct values, repeated, short, nothing personal found
  token     replaced by a stable vault token of a stated type; same value, same token
  text      free text: goes through the vault's free-text gate (withheld unless qualified)
  drop      credentials and the like: never shown to anybody downstream, removed from results

A token keeps no content but joins, grouping and counting still work on it, and the profile
reports the value shape (for example AAAA-9999) so the model can reason about formats.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from ella_domain import hash_json
from ella_vault import TOKEN_TYPE, detect

Kind = Literal["number", "date", "category", "token", "text", "drop"]
_STRICTNESS: dict[str, int] = {
    "number": 0,
    "date": 0,
    "category": 1,
    "token": 3,
    "text": 4,
    "drop": 5,
}

SAMPLE_VALUES = 500
SHAPE_OK = frozenset({"ID", "ACCT", "DOC"})
MAX_CATEGORIES = 30
DETECT_SHARE = 0.10

_NAME_HINTS: list[tuple[re.Pattern[str], str, str]] = [
    (re.compile(r"(^|_)(password|passwd|secret|cvv|pin|api_?key|token|credential)s?($|_)"), "drop", ""),
    (re.compile(r"(^|_)(email|e_?mail|phone|mobile|msisdn|telephone|tel|fax)($|_)"), "token", "CONTACT"),
    (re.compile(r"(^|_)(address|street|city|town|postcode|postal|zip|addr)($|_)"), "token", "ADDR"),
    (re.compile(r"(^|_)(dob|birth|birthdate|date_of_birth)($|_)"), "token", "DOB"),
    (re.compile(r"(^|_)(passport|nino|ssn|national_id|tax_id|tin|licen[cs]e)($|_)"), "token", "DOC"),
    (re.compile(r"(^|_)(iban|pan|card_?(number|no)|account_?(number|no|num)|acct_?(no|num))($|_)"), "token", "ACCT"),
    (re.compile(r"(^|_)(name|surname|forename|firstname|lastname|fullname|holder|payee|payer|beneficiary)($|_)"), "token", "NAME"),
    (re.compile(r"(^|_)(narrative|note|notes|comment|comments|description|memo|reference|remark|message|body)($|_)"), "text", ""),
]  # fmt: skip
_ID_HINT = re.compile(r"(^|_)(id|ref|key|no|num|code|cif|number)($|_)|id$")
_TIME_HINT = re.compile(r"(^|_)(ts|time|date|dt|at|created|updated|posted|booked|epoch)($|_)")
_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?)?$")
_COMPACT_DATE = re.compile(r"^(19|20)\d{6}$")
_IDLIKE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-/]{3,40}$")
_CAPWORDS = re.compile(r"^[A-Z][\w'\-]+( [A-Z&][\w'\-.]*)+$")
TOKEN_IN_TEXT = re.compile(r"\b[A-Z]{2,12}_\d+\b")


@dataclass(frozen=True)
class ColumnClass:
    kind: Kind
    token_type: str = ""
    why: str = ""

    @property
    def tainted(self) -> bool:
        """Values of this class are identifying or free text; anything derived from them is
        masked whole."""
        return self.kind in ("token", "text", "drop")


def stricter(a: ColumnClass, b: ColumnClass) -> ColumnClass:
    return a if _STRICTNESS[a.kind] >= _STRICTNESS[b.kind] else b


def shape(value: Any) -> str:
    """Letters to A or a, digits to 9, other characters kept; runs longer than 4 are cut."""
    out: list[str] = []
    for ch in str(value)[:40]:
        out.append("A" if ch.isupper() else "a" if ch.isalpha() else "9" if ch.isdigit() else ch)
    s = "".join(out)
    return re.sub(r"(.)\1{4,}", lambda m: m.group(1) * 4 + "+", s)


def _hint(name: str) -> tuple[str, str] | None:
    low = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name).lower()
    for rx, kind, tok in _NAME_HINTS:
        if rx.search(low):
            return kind, tok
    return None


def _is_number(v: Any) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool)


def classify_column(
    name: str, declared_type: str, values: Sequence[Any]
) -> tuple[ColumnClass, dict[str, Any]]:
    """Decide a column's class from a sample and return it with a profile the model may see.

    The profile holds statistics and shapes only. Category values are listed because the class
    means they are short, repeated and clean; for any other class no value appears.
    """
    vals = [v for v in values if v is not None and v != ""]
    n_all = len(values)
    n = len(vals)
    base: dict[str, Any] = {
        "type": declared_type or "unknown",
        "null_rate": round(1 - n / n_all, 3) if n_all else 0.0,
        "sampled": n_all,
    }
    if n == 0:
        return ColumnClass("category", why="no values in the sample"), {**base, "class": "category"}
    distinct = len({str(v) for v in vals})
    base["distinct_in_sample"] = distinct
    hint = _hint(name)
    cls = _decide(name, vals, n, distinct, hint)
    prof = {**base, "class": cls.kind, "why": cls.why}
    if cls.kind == "token":
        prof["token_type"] = cls.token_type
        if cls.token_type in SHAPE_OK:  # the letter pattern of a name says too much
            shapes = Counter(shape(v) for v in vals).most_common(3)
            prof["value_shapes"] = [{"shape": s, "share": round(c / n, 2)} for s, c in shapes]
            lens = [len(str(v)) for v in vals]
            prof["length_range"] = [min(lens), max(lens)]
    elif cls.kind == "number":
        nums = [v for v in vals if _is_number(v)]
        if nums:
            prof["min"], prof["max"] = min(nums), max(nums)
            prof["mean"] = round(sum(nums) / len(nums), 4)
    elif cls.kind == "date":
        txt = sorted(str(v) for v in vals)
        prof["min"], prof["max"] = txt[0], txt[-1]
        prof["value_shapes"] = [
            {"shape": s, "share": round(c / n, 2)}
            for s, c in Counter(shape(v) for v in vals).most_common(2)
        ]
    elif cls.kind == "category":
        tally = Counter(str(v) for v in vals)
        prof["values"] = dict(tally.most_common(MAX_CATEGORIES))
    elif cls.kind == "text":
        lens = [len(str(v)) for v in vals]
        prof["length_range"] = [min(lens), max(lens)]
    return cls, prof


def _decide(
    name: str, vals: list[Any], n: int, distinct: int, hint: tuple[str, str] | None
) -> ColumnClass:
    if hint and hint[0] == "drop":
        return ColumnClass("drop", why="name suggests a credential")
    strs = [v for v in vals if isinstance(v, str)]
    # 1. what the values look like beats what the column is called
    if strs:
        hits: Counter[str] = Counter()
        for s in strs[:SAMPLE_VALUES]:
            kinds = {d.kind for d in detect(s) if d.confidence >= 0.6 and d.kind in TOKEN_TYPE}
            hits.update(kinds - {"URL"})
        if hits:
            kind, cnt = hits.most_common(1)[0]
            if cnt / max(1, min(len(strs), SAMPLE_VALUES)) >= DETECT_SHARE:
                return ColumnClass("token", TOKEN_TYPE[kind], f"values look like {kind.lower()}")
    # 2. the name can only raise the class
    if hint and hint[0] == "token":
        return ColumnClass("token", hint[1], "name suggests an identifying field")
    if hint and hint[0] == "text":
        return ColumnClass("text", why="name suggests free text")
    # 3. numbers
    nums = [v for v in vals if _is_number(v)]
    if len(nums) == len(vals):
        ints = [v for v in nums if isinstance(v, int)]
        if len(ints) == len(nums):
            digits = {len(str(abs(v))) for v in ints}
            fixed = len(digits) == 1 and min(digits) >= 6
            if fixed and distinct / n >= 0.95:
                return ColumnClass("token", "ID", "fixed-width integer, nearly unique")
        if ints and _ID_HINT.search(name.lower()) and distinct / n >= 0.5 and distinct >= 10:
            return ColumnClass("token", "ID", "integer identifier by name and spread")
        if _TIME_HINT.search(name.lower()) and ints:
            return ColumnClass("date", why="integer with a time-like name")
        return ColumnClass("number", why="numeric values")
    # 4. dates
    if strs and len(strs) == len(vals):
        iso = sum(1 for s in strs if _ISO.match(s) or _COMPACT_DATE.match(s))
        if iso / len(strs) >= 0.9:
            return ColumnClass("date", why="ISO date or time text")
        if all(isinstance(v, bool) for v in vals):
            return ColumnClass("category", why="boolean")
        avg_len = sum(len(s) for s in strs) / len(strs)
        # an identifier that repeats (an account id on many transactions) is still an identifier
        codes = sum(1 for s in strs if len(s) >= 5 and re.search(r"\d{3,}", s) and _IDLIKE.match(s))
        if codes / len(strs) >= 0.9:
            return ColumnClass("token", "ID", "identifier-shaped values")
        # 5. small repeated vocabularies are categories
        if distinct <= MAX_CATEGORIES and n >= 3 * distinct and avg_len <= 24:
            return ColumnClass("category", why="few distinct values, repeated")
        # 6. long or sentence-like text
        spaces = sum(s.count(" ") for s in strs) / len(strs)
        if avg_len > 40 or spaces >= 3:
            return ColumnClass("text", why="long or sentence-like")
        capwords = sum(1 for s in strs if _CAPWORDS.match(s))
        if capwords / len(strs) >= 0.7:
            return ColumnClass("token", "NAME", "capitalised words, many distinct values")
        if _ID_HINT.search(name.lower()) or all(_IDLIKE.match(s) for s in strs[:50]):
            return ColumnClass("token", "ID", "identifier-shaped, many distinct values")
        return ColumnClass("token", "VAL", "many distinct values, unclassified")
    return ColumnClass("token", "VAL", "mixed types, unclassified")


class Tokeniser(Protocol):
    def token(self, kind: str, raw: str) -> str: ...


def mask_value(cls: ColumnClass, value: Any, vault: Tokeniser, free_text: Any = None) -> Any:
    """One cell as a model may see it. Dropped columns are removed by the caller."""
    if value is None:
        return None
    if cls.kind == "token":
        s = str(value)
        return vault.token(cls.token_type or "VAL", s) if s.strip() else value
    if cls.kind == "text":
        if isinstance(value, str) and value.strip():
            return free_text(value) if free_text else "[withheld: free text]"
        return value
    return value


def suppress_small_groups(
    rows: list[dict[str, Any]], count_col: str | None, k: int
) -> tuple[list[dict[str, Any]], int, int]:
    """Drop groups whose count is under k. Returns (kept rows, groups dropped, rows they held).

    `count_col` is the output column that holds the group size. Without one there is nothing to
    judge, so the caller adds a hidden count to the statement before it runs.
    """
    if not count_col:
        return rows, 0, 0
    kept = []
    dropped = held = 0
    for r in rows:
        c = r.get(count_col)
        if isinstance(c, int | float) and not isinstance(c, bool) and c < k:
            dropped += 1
            held += int(c)
        else:
            kept.append(r)
    return kept, dropped, held


def suppress_by_quasi(
    rows: list[dict[str, Any]], quasi: Sequence[str], k: int
) -> tuple[list[dict[str, Any]], int]:
    """Row-level k-anonymity on the returned columns: rows are grouped by the values of the
    quasi-identifier columns they carry, and a group of fewer than k rows is dropped. Returns
    (kept rows, rows dropped). With no quasi-identifier column nothing is dropped.

    This counts rows of the result. A caller that can count the query's whole population (a
    window count over the same filter, before any LIMIT) should do that instead."""
    if not quasi:
        return rows, 0
    tally = Counter(tuple(r.get(q) for q in quasi) for r in rows)
    kept = [r for r in rows if tally[tuple(r.get(q) for q in quasi)] >= k]
    return kept, len(rows) - len(kept)


def result_hash(rows: Sequence[Sequence[Any]]) -> str:
    """A hash of a result that does not depend on row order, so a replay that gets the same rows
    in another order still matches."""
    return hash_json(sorted(hash_json(list(r)) for r in rows))


def role_of(cls: ColumnClass) -> str:
    """The `role` the handle store and the view specs use."""
    return {
        "number": "measure", "date": "time", "category": "dimension", "token": "id",
        "text": "text", "drop": "dimension",
    }[cls.kind]  # fmt: skip


def schema_entry(name: str, cls: ColumnClass, declared: str = "") -> dict[str, str]:
    return {
        "name": name,
        "role": role_of(cls),
        "type": "number" if cls.kind == "number" else (declared.lower() or "text"),
        "surrogate": cls.token_type if cls.kind == "token" else "",
    }
