"""Name tokens and string similarity for field-name matching. Standard library only."""

from __future__ import annotations

import re

# Common abbreviations in physical schemas, expanded token by token. Deliberately short: a
# long list starts to invent matches.
ABBREVIATIONS: dict[str, str] = {
    "amt": "amount", "amnt": "amount", "val": "value", "cust": "customer", "cstmr": "customer",
    "clnt": "client", "cli": "client", "acct": "account", "acc": "account", "acnt": "account",
    "txn": "transaction", "trx": "transaction", "trn": "transaction", "tx": "transaction",
    "trans": "transaction", "tran": "transaction", "pmt": "payment", "pay": "payment",
    "cd": "code", "cde": "code", "dt": "date", "dte": "date", "tm": "time", "ts": "timestamp",
    "tstmp": "timestamp", "ctry": "country", "cntry": "country", "cty": "country",
    "cpty": "counterparty", "cp": "counterparty", "cpart": "counterparty",
    "benef": "beneficiary", "bene": "beneficiary", "nm": "name", "desc": "description",
    "descr": "description", "dir": "direction", "chnl": "channel", "chan": "channel",
    "ccy": "currency", "curr": "currency", "cur": "currency", "rsk": "risk", "rtg": "rating",
    "seg": "segment", "sts": "status", "stat": "status", "occ": "occupation", "opn": "opened",
    "onb": "onboarded", "bal": "balance", "num": "number", "no": "number", "nbr": "number",
    "ref": "reference", "id": "id", "ind": "indicator", "typ": "type", "tp": "type",
    "src": "source", "dest": "destination", "mst": "master", "hist": "history", "tbl": "table",
    "mnr": "minor", "mu": "minor", "exp": "expected", "mth": "month", "mthly": "monthly",
    "turn": "turnover", "tov": "turnover", "ord": "order", "qty": "quantity", "px": "price",
    "sett": "settlement", "instr": "instruction", "grp": "group", "lvl": "level",
    "indv": "individual", "org": "organisation", "orgn": "organisation", "addr": "address",
    "tel": "phone", "dob": "birth", "bday": "birth", "reg": "registered", "crtd": "created",
    "upd": "updated", "mod": "modified",
}  # fmt: skip

_SPLIT = re.compile(r"[^A-Za-z0-9]+")
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_DIGITS = re.compile(r"(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])")
_STOP = frozenset(
    {"the", "of", "a", "an", "and", "or", "in", "to", "for", "tbl", "v", "vw", "dim", "fact"}
)


_VOCAB: set[str] | None = None
_EXTRA_WORDS = (
    "minor",
    "units",
    "unit",
    "cents",
    "cent",
    "pence",
    "major",
    "balance",
    "fee",
    "tax",
    "limit",
    "batch",
)


def _vocab() -> set[str]:
    """Words a joined name may be made of: the abbreviations and the words of every synonym."""
    global _VOCAB
    if _VOCAB is None:
        from .canonical import CATALOGUE

        words = set(ABBREVIATIONS) | set(ABBREVIATIONS.values()) | set(_EXTRA_WORDS)
        for a in CATALOGUE:
            for syn in a.synonyms:
                words.update(syn.split())
            words.update(a.name.split("_"))
        _VOCAB = {w for w in words if len(w) >= 2 and w.isalpha()}
    return _VOCAB


def _segment(word: str) -> list[str] | None:
    """Split a joined lowercase name ("amtminor") into known words, fewest pieces first."""
    vocab = _vocab()
    if word in vocab or len(word) < 5 or not word.isalpha():
        return None
    n = len(word)
    best: list[list[str] | None] = [None] * (n + 1)
    best[0] = []
    for i in range(1, n + 1):
        for j in range(max(0, i - 12), i):
            piece = word[j:i]
            prev = best[j]
            if (
                prev is None
                or piece not in vocab
                or (len(piece) < 3 and piece not in ABBREVIATIONS)
            ):
                continue
            cand = [*prev, piece]
            cur = best[i]
            if (
                cur is None
                or len(cand) < len(cur)
                or (len(cand) == len(cur) and max(map(len, cand)) > max(map(len, cur)))
            ):
                best[i] = cand
    got = best[n]
    return got if got and len(got) >= 2 else None


def tokens(name: str, *, expand: bool = True) -> list[str]:
    """Lowercase word tokens of a field or table name: snake, camel, dotted and digit runs."""
    out: list[str] = []
    for part in _SPLIT.split(name):
        if not part:
            continue
        for piece in _CAMEL.sub(" ", _DIGITS.sub(" ", part)).split():
            low = piece.lower()
            if low.isdigit() or low in _STOP:
                continue
            for w in (_segment(low) or [low]) if (piece == low or piece.isupper()) else [low]:
                if w in _STOP:
                    continue
                out.append(ABBREVIATIONS.get(w, w) if expand else w)
    return out


def phrase_tokens(phrase: str) -> list[str]:
    return [ABBREVIATIONS.get(w, w) for w in phrase.lower().split() if w not in _STOP]


def _trigrams(s: str) -> set[str]:
    s = f"  {s} "
    return {s[i : i + 3] for i in range(len(s) - 2)}


def dice(a: str, b: str) -> float:
    ta, tb = _trigrams(a), _trigrams(b)
    if not ta or not tb:
        return 0.0
    return 2 * len(ta & tb) / (len(ta) + len(tb))


GENERIC = frozenset(
    {
        "id",
        "number",
        "code",
        "reference",
        "key",
        "type",
        "date",
        "time",
        "timestamp",
        "name",
        "indicator",
        "value",
    }
)  # words that appear in many unrelated fields; alone they say little


def name_similarity(source_name: str, synonyms: tuple[str, ...]) -> float:
    """0 to 1. Token overlap with the best synonym phrase, blended with trigram similarity.

    Words like id, number and date are in nearly every table, so overlap on them alone is
    discounted. A source name that is only digits and a letter ("f03") has no tokens and
    scores 0, which is right: the name says nothing and the value evidence has to carry it.
    """
    src = tokens(source_name)
    if not src:
        return 0.0
    src_set = set(src)
    src_content = src_set - GENERIC
    best = 0.0
    for syn in synonyms:
        ph = phrase_tokens(syn)
        if not ph:
            continue
        ph_set = set(ph)
        inter = src_set & ph_set
        if not inter:
            continue
        ph_content = ph_set - GENERIC
        precision = len(inter) / len(src_set)
        recall = len(inter) / len(ph_set)
        f = 2 * precision * recall / (precision + recall)
        if not (src_content & ph_content) and (src_content or ph_content):
            f *= 0.35  # only generic words in common
        best = max(best, f)
    joined_src = "".join(src)
    tri = max((dice(joined_src, "".join(phrase_tokens(s))) for s in synonyms), default=0.0)
    return round(max(best, 0.6 * tri if tri > 0.55 else 0.0), 4)


def has_token(name: str, words: tuple[str, ...]) -> bool:
    toks = set(tokens(name))
    return any(set(phrase_tokens(w)) <= toks for w in words if phrase_tokens(w))


def mask(value: str, *, limit: int = 24) -> str:
    """Character-class shape of a value: letters become A or a, digits 9, the rest is kept.

    Runs longer than three are written as `A{n}`. The shape carries format, not content.
    """
    out: list[str] = []
    for ch in value[:64]:
        if ch.isdigit():
            out.append("9")
        elif ch.isalpha():
            out.append("A" if ch.isupper() else "a")
        elif ch.isspace():
            out.append(" ")
        else:
            out.append(ch)
    runs: list[str] = []
    i = 0
    while i < len(out):
        j = i
        while j < len(out) and out[j] == out[i]:
            j += 1
        n = j - i
        runs.append(out[i] * n if n <= 3 or out[i] in " " else f"{out[i]}{{{n}}}")
        i = j
    return "".join(runs)[:limit]
