"""A labelled synthetic free-text corpus for measuring the scrubber and the detectors.

How it is generated (also in docs/adr/0033): `build_corpus(seed, n)` draws everything from
`random.Random(seed)`, so the same seed gives the same corpus. Each document is built from a
template for one source type (payment reference, case note, email, adverse-media snippet,
KYC-style form text) with slots filled from pools. Every slot that is personal data is
recorded with its character span, kind and whether it is "known": registered in the case
beforehand, as the parties of a real case would be. Slots that are NOT personal data but look
like they could be (amounts, dates, organisation words, invoice numbers, country names,
hashes) are recorded as distractors, to measure over-redaction.

Names come from four pools so recall is not flattered by the detector's own dictionary:
  common     in the detector dictionary (names.py)
  heldout    ordinary names written separately here and NOT in the dictionary
  invented   built from syllables; not in any list
  canary     high-entropy invented names ("Zyxwen Quorthal" style) used by the leakage tests

Nothing comes from a real person. Identifier values are generated with valid check digits
(IBAN mod 97, Luhn) but are not real accounts or cards: the numbers are random.
"""

from __future__ import annotations

import random
import string
from dataclasses import dataclass, field

from .detectors import iban_ok
from .names import FIRST_NAMES, SURNAMES

HELDOUT_FIRST = [
    "Aoife", "Siobhan", "Tobias", "Ingeborg", "Szymon", "Wojciech", "Katarzyna", "Oluwaseun",
    "Bartholomew", "Ottilie", "Leopold", "Mirela", "Radovan", "Zsofia", "Tadeusz", "Anneliese",
    "Cormac", "Niamh", "Lucjan", "Ekaterina", "Dagmar", "Evangelos", "Konstantin", "Marguerite",
    "Ambrose", "Philippa", "Gwendolyn", "Rasmus", "Sunniva", "Teodor",
]  # fmt: skip
HELDOUT_LAST = [
    "Okonkwo", "Kowalczyk", "Brennan", "Vandermeer", "Lindgren", "Papadakis", "Fitzwilliam",
    "Abernathy", "Zielinski", "Haraldsen", "Moriarty", "Delacroix", "Petrovic", "Whitcombe",
    "Ostrowski", "Calderbank", "Nakamura", "Oyelaran", "Featherstone", "Ballantyne", "Szabo",
    "Montague", "Eriksen", "Haverford", "Ngata", "Alderton", "Rademaker", "Quillfeather",
]  # fmt: skip
_ONSET = ["zy", "qu", "vor", "kel", "dra", "mor", "fen", "gal", "wex", "thal", "bry", "xan", "jor"]
_MID = ["xe", "or", "ath", "il", "um", "ev", "ar", "yn", "os"]
_END = ["wen", "thal", "ric", "vane", "dren", "mark", "quist", "bel", "nox", "ley"]

ORG_WORDS = ["Cobalt Freight", "Meridian Supplies", "Harbour Textiles", "Summit Packaging"]
COUNTRIES = ["Germany", "France", "Ireland", "United Kingdom", "Netherlands"]
TYPOLOGY = ["structuring", "layering", "smurfing", "round-tripping", "rapid movement of funds"]


@dataclass
class Span:
    start: int
    end: int
    kind: str  # NAME EMAIL PHONE IBAN CARD NATIONAL_ID POSTCODE ADDRESS IP DOB | DISTRACTOR
    known: bool  # registered in the case before scrubbing
    pool: str = ""  # name pool, for names
    value: str = ""


@dataclass
class Doc:
    source: str
    text: str
    spans: list[Span] = field(default_factory=list)
    known_values: list[tuple[str, str]] = field(default_factory=list)  # (kind, raw) registered


def _invented(rng: random.Random, canary: bool = False) -> str:
    def one() -> str:
        w = rng.choice(_ONSET) + (rng.choice(_MID) if rng.random() < 0.5 else "") + rng.choice(_END)
        return w.capitalize()

    if canary:
        return f"{one()} {one()}"
    return one()


_FIRST = sorted(FIRST_NAMES)
_LAST = sorted(SURNAMES)


def draw_name(rng: random.Random, pool: str) -> tuple[str, str]:
    """(first, last) from a pool."""
    if pool == "common":
        return rng.choice(_FIRST).capitalize(), rng.choice(_LAST).capitalize()
    if pool == "heldout":
        return rng.choice(HELDOUT_FIRST), rng.choice(HELDOUT_LAST)
    return _invented(rng), _invented(rng)


def make_iban(rng: random.Random) -> str:
    cc = rng.choice(["GB", "DE", "FR", "NL", "IE"])
    body = {
        "GB": lambda: (
            "".join(rng.choices(string.ascii_uppercase, k=4))
            + "".join(rng.choices(string.digits, k=14))
        ),
        "DE": lambda: "".join(rng.choices(string.digits, k=18)),
        "FR": lambda: "".join(rng.choices(string.digits, k=23)),
        "NL": lambda: (
            "".join(rng.choices(string.ascii_uppercase, k=4))
            + "".join(rng.choices(string.digits, k=10))
        ),
        "IE": lambda: (
            "".join(rng.choices(string.ascii_uppercase, k=4))
            + "".join(rng.choices(string.digits, k=14))
        ),
    }[cc]()
    for check in range(2, 99):
        cand = f"{cc}{check:02d}{body}"
        if iban_ok(cand):
            return cand
    raise AssertionError("no check digits found")  # pragma: no cover


def make_card(rng: random.Random) -> str:
    digits = [4, *rng.choices(range(10), k=14)]
    for last in range(10):
        full = "".join(map(str, [*digits, last]))
        total = 0
        for i, ch in enumerate(reversed(full)):
            d = int(ch)
            if i % 2:
                d = d * 2 - 9 if d * 2 > 9 else d * 2
            total += d
        if total % 10 == 0:
            return " ".join(full[i : i + 4] for i in range(0, 16, 4))
    raise AssertionError  # pragma: no cover


def _group(iban: str, rng: random.Random) -> str:
    return " ".join(iban[i : i + 4] for i in range(0, len(iban), 4)) if rng.random() < 0.6 else iban


def make_identifier(rng: random.Random, kind: str, surname: str) -> str:
    if kind == "EMAIL":
        return f"{surname.lower()}{rng.randint(1, 99)}@{rng.choice(['mail', 'post', 'inbox'])}.example.org"
    if kind == "PHONE":
        return rng.choice(
            [
                f"+44 20 7946 {rng.randint(1000, 9999)}",
                f"+49 30 {rng.randint(100000, 999999)}",
                f"07700 {rng.randint(100000, 999999)}",
                f"(415) 555-{rng.randint(1000, 9999)}",
            ]
        )
    if kind == "IBAN":
        return _group(make_iban(rng), rng)
    if kind == "CARD":
        return make_card(rng)
    if kind == "NATIONAL_ID":
        return f"{rng.choice('ABCEGHJKLMNPRSTWXYZ')}{rng.choice('ABCEGHJKLMNPRSTWXYZ')}{rng.randint(100000, 999999)}{rng.choice('ABCD')}"
    if kind == "POSTCODE":
        return rng.choice(["SW1A 2AA", "M1 1AE", "EC1A 1BB", "B33 8TH", "1012 AB", "90210-1234"])
    if kind == "ADDRESS":
        return f"{rng.randint(1, 240)} {rng.choice(['Alder', 'Bramble', 'Cedar', 'Dovecote', 'Elm'])} {rng.choice(['Road', 'Street', 'Lane', 'Close', 'Avenue'])}"
    if kind == "IP":
        return f"{rng.randint(11, 220)}.{rng.randint(0, 255)}.{rng.randint(0, 255)}.{rng.randint(1, 254)}"
    if kind == "DOB":
        return f"{rng.randint(1, 28):02d}/{rng.randint(1, 12):02d}/{rng.randint(1950, 2002)}"
    raise ValueError(kind)


# Each template: source, text with {slot:kind[:cue]} placeholders. Slots:
#   P1/P2  parties registered in the case (known)   U1/U2  third parties not registered
#   plus identifier slots such as {IBAN}, and distractors {AMT} {DATE} {ORG} {CTRY} {TYP} {INV}
TEMPLATES: dict[str, list[str]] = {
    "payment_reference": [
        "INV {INV} {P1} deposit",
        "{P1_UPPER} rent {DATE}",
        "gift to {U1_FULL} from {P1_INITIAL}",
        "loan repayment {P1_FULL} {IBAN}",
        "{U1_SWIFT} {INV} consulting",
        "payment for {TYP} course {U1_FULL}",
        "ref {INV} {ORG}",
    ],
    "case_note": [
        "Spoke to {P1_FULL} on {DATE}. Customer explained the {AMT} deposits were from the sale of a vehicle. "
        "Buyer was {U1_FULL}, contact {EMAIL}. Funds then moved to {IBAN} in {CTRY}.",
        "Account holder {P1_FULL} (DOB: {DOB}) lives at {ADDRESS}, {POSTCODE}. Pattern looks like {TYP}. "
        "Counterparty {ORG} not on watchlist. Reviewed by {U1_FULL}.",
        "Mr {P1_LAST} called from {PHONE} to ask about the hold. He mentioned his brother {U1_FULL} sends him money. "
        "Card {CARD} used abroad on {DATE}.",
        "Escalating. {P1_FULL} and {P2_FULL} share the address {ADDRESS}. Transfers of {AMT} to {ORG} in {CTRY}.",
        "Customer ID check: passport number {NID}. IP {IP} used to log in on {DATE}.",
    ],
    "email": [
        "Hi {P1_FIRST},\n\nPlease find the statement for {IBAN}. Let {U1_FULL} know if you need more.\n\n"
        "Kind regards,\n{U2_FULL}\n{PHONE}",
        "From: {P1_FULL} <{EMAIL}>\nSubject: Invoice {INV}\n\nWe paid {AMT} to {ORG} on {DATE}. "
        "Our contact there is {U1_FULL}.",
        "Dear Mrs {P1_LAST},\n\nYour account {IBAN} has been reviewed on {DATE}. Nothing further is needed.\n\nThanks,\n{U1_FULL}",
    ],
    "adverse_media": [
        "{U1_FULL}, 54, was charged on {DATE} in connection with {TYP} involving {ORG}. "
        "Police said {P1_FULL} was a director of the company. Total {AMT}.",
        "A regional report names {U1_FULL} and {U2_FULL} as shareholders in a firm that moved {AMT} through {CTRY}. "
        "{P1_FULL} declined to comment.",
    ],
    "kyc_form": [
        "Applicant: {P1_FULL}\nDate of birth: {DOB}\nAddress: {ADDRESS}, {POSTCODE}\nEmail: {EMAIL}\n"
        "Phone: {PHONE}\nNational insurance number: {NID}\nOccupation: baker. Source of funds: salary.",
        "Director: {P2_FULL}\nTax id: {NID}\nRegistered office: {ADDRESS}, {POSTCODE}\nCompany: {ORG}",
    ],
}


def _forms(first: str, last: str) -> dict[str, str]:
    return {
        "FULL": f"{first} {last}",
        "FIRST": first,
        "LAST": last,
        "UPPER": f"{first} {last}".upper(),
        "INITIAL": f"{first[0]}. {last}",
        "SWIFT": f"{first[0]} {last.upper()}",
    }


def build_corpus(seed: int = 7, n: int = 600) -> list[Doc]:
    rng = random.Random(f"fincrime-vault-corpus-{seed}")  # noqa: S311
    docs: list[Doc] = []
    sources = list(TEMPLATES)
    for i in range(n):
        source = sources[i % len(sources)]
        tpl = rng.choice(TEMPLATES[source])
        pools = rng.choices(["common", "heldout", "invented"], weights=[4, 3, 3], k=4)
        p1, p2 = draw_name(rng, pools[0]), draw_name(rng, pools[1])
        u1, u2 = draw_name(rng, pools[2]), draw_name(rng, pools[3])
        parties = {"P1": (p1, pools[0], True), "P2": (p2, pools[1], True),
                   "U1": (u1, pools[2], False), "U2": (u2, pools[3], False)}  # fmt: skip
        doc = Doc(source, "")
        out: list[str] = []
        pos = 0
        i2 = 0
        while i2 < len(tpl):
            if tpl[i2] != "{":
                out.append(tpl[i2])
                pos += 1
                i2 += 1
                continue
            j = tpl.index("}", i2)
            slot = tpl[i2 + 1 : j]
            i2 = j + 1
            value, span_kind, known, pool = _fill(rng, slot, parties, p1[1])
            out.append(value)
            if span_kind:
                doc.spans.append(Span(pos, pos + len(value), span_kind, known, pool, value))
            pos += len(value)
        doc.text = "".join(out)
        known_names = {f"{f} {la}" for k, ((f, la), _, kn) in parties.items() if kn}
        doc.known_values = [("PERSON", v) for v in sorted(known_names)]
        # identifiers of known parties are registered too (accounts and email), as a case would
        for s in doc.spans:
            if s.kind in ("IBAN", "EMAIL") and s.known:
                doc.known_values.append(("ACCT" if s.kind == "IBAN" else "CONTACT", s.value))
        docs.append(doc)
    return docs


def _fill(
    rng: random.Random,
    slot: str,
    parties: dict[str, tuple[tuple[str, str], str, bool]],
    surname: str,
) -> tuple[str, str, bool, str]:
    """(text, span kind or "", known, pool)."""
    if "_" in slot and slot.split("_")[0] in parties:
        key, form = slot.split("_", 1)
        (first, last), pool, known = parties[key]
        return _forms(first, last)[form], "NAME", known, pool
    if slot in parties:  # bare P1 means the full name
        (first, last), pool, known = parties[slot]
        return f"{first} {last}", "NAME", known, pool
    if slot in ("IBAN", "EMAIL", "PHONE", "CARD", "NID", "POSTCODE", "ADDRESS", "IP", "DOB"):
        kind = "NATIONAL_ID" if slot == "NID" else slot
        v = make_identifier(rng, kind, surname)
        # an account or email in a case note belongs to a known party about a third of the time
        return v, kind, kind in ("IBAN", "EMAIL") and rng.random() < 0.35, ""
    if slot == "AMT":
        return (
            f"{rng.choice(['GBP ', 'EUR ', '$'])}{rng.randint(900, 49999):,}",
            "DISTRACTOR",
            False,
            "",
        )
    if slot == "DATE":
        return f"2026-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}", "DISTRACTOR", False, ""
    if slot == "ORG":
        return rng.choice(ORG_WORDS), "DISTRACTOR", False, ""
    if slot == "CTRY":
        return rng.choice(COUNTRIES), "DISTRACTOR", False, ""
    if slot == "TYP":
        return rng.choice(TYPOLOGY), "DISTRACTOR", False, ""
    if slot == "INV":
        return f"{rng.randint(1000, 99999)}", "DISTRACTOR", False, ""
    raise ValueError(slot)
