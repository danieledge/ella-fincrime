"""The free-text corpus used to qualify a redaction pipeline (docs/adr/0040, 0041).

It replaces nothing in `corpus.py`, whose numbers are quoted in docs/adr/0034. This one is
larger and harder, and it is split.

Everything is generated from `random.Random(seed)`, so one seed gives one corpus. No text comes
from a real person, case or company. Name elements are common public given names and family
names in several languages, recombined, plus syllable-built names; identifier values are random.

Split. Every name element (a given name or a family name) belongs to exactly one split, chosen
by a hash of the element. A document in the "heldout" split uses only heldout elements, so a
detector tuned on the "dev" split has not seen those names. The release gate measures on
heldout only. `build_split_check` verifies that no element is on both sides.

Document sources: payment_reference, case_note (analyst notes), email, adverse_media, narrative
(SAR-style), kyc_form, chat (typed questions and teach text).

Name styles, each labelled on the span: full, surname, first, initials, upper, lower, swapped,
misspelt, nickname, translit (a different transliteration of a name written elsewhere in the
same case), script (a name written in Cyrillic, Greek, Arabic, Hebrew, Chinese, Japanese,
Korean or Devanagari), honorific. Name pools: curated (uncommon but real-looking), invented
(syllables), common (in the vault's own dictionary).

Other personal-data spans: ADDRESS (UK and continental formats), PHONE, EMAIL, IBAN, CARD,
NATIONAL_ID, DOB, POSTCODE, IP, and ACCOUNT_FRAGMENT (an account or card number written only
in part: "ending 4821", "a/c 55871234"). Fragments have no detector today and are in the
corpus to show that.

Distractors, labelled DISTRACTOR with a style, are things that must not be redacted for the
text to stay useful: organisations whose names look like people, ordinary words that are also
given names (Will, Mark, Rose, Grace, bill, hope), place names, amounts, dates, reference codes.
"""

from __future__ import annotations

import hashlib
import random
import re
import string
from dataclasses import dataclass, field
from typing import Literal

from .corpus import make_card, make_iban
from .names import FIRST_NAMES, SURNAMES

Split = Literal["dev", "heldout"]
CORPUS_VERSION = "corpus2/1"

LATIN_FIRST = [
    "Aoife", "Siobhan", "Tobias", "Ingeborg", "Szymon", "Wojciech", "Katarzyna", "Oluwaseun",
    "Bartholomew", "Ottilie", "Leopold", "Mirela", "Radovan", "Zsofia", "Tadeusz", "Anneliese",
    "Cormac", "Niamh", "Lucjan", "Ekaterina", "Dagmar", "Evangelos", "Konstantin", "Marguerite",
    "Ambrose", "Philippa", "Gwendolyn", "Rasmus", "Sunniva", "Teodor", "Chidinma", "Emeka",
    "Folasade", "Rafal", "Malgorzata", "Ruairi", "Eilidh", "Cathal", "Dragomir", "Svetlana",
    "Anselm", "Cordelia", "Hieronymus", "Isolde", "Jarek", "Kasimir", "Lorcan", "Mieczyslaw",
    "Nadezhda", "Osvaldo", "Pelagia", "Quentin", "Rosalind", "Stellan", "Thaddeus", "Ursula",
    "Vigdis", "Wilhelmina", "Xavier", "Yevgenia", "Zbigniew", "Adaeze", "Babajide", "Chukwuemeka",
    "Dmitri", "Eszter", "Fionnuala", "Gunnar", "Henrik", "Ilse", "Jorunn", "Kwabena", "Ludmila",
    "Matteo", "Nuala", "Oisin", "Priyanka", "Quang", "Ravindra", "Saoirse", "Tomasz",
]  # fmt: skip
LATIN_LAST = [
    "Okonkwo", "Kowalczyk", "Brennan", "Vandermeer", "Lindgren", "Papadakis", "Fitzwilliam",
    "Abernathy", "Zielinski", "Haraldsen", "Moriarty", "Delacroix", "Petrovic", "Whitcombe",
    "Ostrowski", "Calderbank", "Nakamura", "Oyelaran", "Featherstone", "Ballantyne", "Szabo",
    "Montague", "Eriksen", "Haverford", "Ngata", "Alderton", "Rademaker", "Quillfeather",
    "Adeyemi", "Bergstrom", "Castellanos", "Dvorak", "Esposito", "Fairbairn", "Gallagher",
    "Hjelmstad", "Iyer", "Jankowski", "Kaczmarek", "Lemaire", "Mazur", "Nwosu", "Oduya",
    "Pemberton", "Quigley", "Ravenscroft", "Sorensen", "Thackeray", "Udeh", "Valdivia",
    "Wasilewski", "Yeboah", "Zdunek", "Armitage", "Blakemore", "Cartwright", "Drummond",
    "Ellingham", "Fenwick", "Grzybowski", "Holloway", "Ibekwe", "Jovanovic", "Kilbride",
    "Lowenthal", "Macnamara", "Nightingale", "Ogunbanjo", "Prendergast", "Rutherford",
    "Stanislawski", "Trevelyan", "Underhill", "Vasconcelos", "Winterbourne",
]  # fmt: skip
NICKNAMES = {
    "Bartholomew": "Barty", "Katarzyna": "Kasia", "Oluwaseun": "Seun", "Ekaterina": "Katya",
    "Konstantin": "Kostya", "Wojciech": "Wojtek", "Siobhan": "Shiv", "Evangelos": "Vangelis",
    "Philippa": "Pippa", "Gwendolyn": "Gwen", "Ambrose": "Ambie", "Leopold": "Leo",
    "Tadeusz": "Tadek", "Marguerite": "Daisy", "Zbigniew": "Zbyszek", "Malgorzata": "Gosia",
    "Chukwuemeka": "Emeka", "Wilhelmina": "Mina", "Hieronymus": "Hiero", "Mieczyslaw": "Mietek",
    "Fionnuala": "Nuala", "Rosalind": "Roz", "Thaddeus": "Tad", "Cordelia": "Delia",
    "Kasimir": "Kazik", "Nadezhda": "Nadia", "Pelagia": "Lia", "Dmitri": "Dima",
}  # fmt: skip
# (written in the case, written differently elsewhere): transliteration and spelling variants.
TRANSLIT = [
    ("Ekaterina Petrovich", "Yekaterina Petrovitch"), ("Mohammed Al-Rashid", "Muhammad Alrashed"),
    ("Aleksandr Zhukov", "Alexander Joukov"), ("Oleksandr Kovalenko", "Alexandr Kovalenko"),
    ("Yusuf Haddad", "Youssef Haddadi"), ("Zhang Wei", "Chang Wei"),
    ("Dmitry Sokolov", "Dmitri Sokoloff"), ("Fatima Al-Najjar", "Fatma Alnajjar"),
    ("Nikolaos Papadopoulos", "Nikolaos Papadopulos"), ("Sergei Volkov", "Sergey Wolkow"),
    ("Mikhail Orlov", "Michail Orloff"), ("Abdulrahman Mansour", "Abd al-Rahman Mansur"),
    ("Tomasz Wisniewski", "Tomasz Wiśniewski"), ("Jorgen Haraldsen", "Jørgen Haraldsen"),
    ("Hasan Qureshi", "Hassan Kureshi"), ("Olga Lebedeva", "Olga Lebedeff"),
    ("Giorgos Dimitriou", "Georgios Dhimitriou"), ("Xiao Ming Liu", "Hsiao-Ming Liu"),
    ("Valeriy Zaytsev", "Valery Zaitsev"), ("Ioannis Karagiannis", "Yiannis Karayannis"),
]  # fmt: skip
SCRIPT_FIRST = {
    "cyrillic": ["Екатерина", "Александр", "Дмитрий", "Ольга", "Никита", "Светлана", "Игорь",
                 "Оксана", "Владимир", "Татьяна"],
    "greek": ["Γεώργιος", "Ελένη", "Νικόλαος", "Αικατερίνη", "Δημήτρης", "Μαρία"],
    "arabic": ["محمد", "فاطمة", "أحمد", "ليلى", "يوسف", "خالد", "مريم"],
    "hebrew": ["דוד", "שרה", "יעקב", "רחל", "משה", "נעמי"],
    "devanagari": ["राजेश", "प्रिया", "अमित", "सुनीता", "विजय", "अनीता"],
    "chinese": ["伟", "芳", "敏", "静", "磊", "洋", "艳", "勇", "秀英", "建国"],
    "japanese": ["太郎", "花子", "健", "美咲", "翔", "陽子"],
    "korean": ["민준", "서연", "지우", "도윤", "하은", "시우"],
}  # fmt: skip
SCRIPT_LAST = {
    "cyrillic": ["Петров", "Иванова", "Кузнецов", "Соколова", "Морозов", "Волкова", "Лебедев",
                 "Орлова", "Зайцев", "Новикова"],
    "greek": ["Παπαδόπουλος", "Γεωργίου", "Ιωάννου", "Νικολάου", "Κωνσταντίνου", "Αντωνίου"],
    "arabic": ["الراشد", "حداد", "النجار", "الخطيب", "سليمان", "منصور"],
    "hebrew": ["כהן", "לוי", "מזרחי", "פרידמן", "שפירא", "ביטון"],
    "devanagari": ["शर्मा", "वर्मा", "गुप्ता", "मेहता", "जोशी", "पाटिल"],
    "chinese": ["王", "李", "张", "刘", "陈", "杨", "赵", "黄", "周", "吴"],
    "japanese": ["田中", "鈴木", "佐藤", "高橋", "渡辺", "山本"],
    "korean": ["김", "이", "박", "최", "정", "강"],
}  # fmt: skip
_ONSET = ["zy", "qu", "vor", "kel", "dra", "mor", "fen", "gal", "wex", "thal", "bry", "xan", "jor",
          "pel", "san", "tor", "ula", "bre", "chi", "vas"]  # fmt: skip
_MID = ["xe", "or", "ath", "il", "um", "ev", "ar", "yn", "os", "an", "el"]
_END = ["wen", "thal", "ric", "vane", "dren", "mark", "quist", "bel", "nox", "ley", "dal",
        "stad", "worth", "ine", "ova"]  # fmt: skip

ORG_LOOKALIKE = [
    "Marlowe & Finch Ltd", "Dunmore Holdings", "Ashworth Packaging Ltd", "Jordan Freight Services",
    "Peterson Quay Trading", "Whitaker and Sons", "Collins Harbour LLP", "Morgan Reed Logistics",
    "Stanton Bridge Capital", "Lawrence Hall Estates", "Taylor Grange Farms", "Hudson Wharf Ltd",
    "Fraser Mills plc", "Campbell Row Textiles", "Hamilton Gate Supplies", "Bishop Lane Imports",
]  # fmt: skip
NAME_WORD_NEG = [
    ("Will review the file on Friday.", "Will"), ("Please mark the file as closed.", "mark"),
    ("A grace period of 30 days applies.", "grace"), ("The bill of lading was missing.", "bill"),
    ("Volumes rose by 12 percent in March.", "rose"), ("Hope this clarifies the position.", "Hope"),
    ("Chase the customer for the missing form.", "Chase"), ("Mark as high priority.", "Mark"),
    ("Rose sharply after the transfer.", "Rose"), ("Grace and favour housing was mentioned.", "Grace"),
    ("The will was not provided.", "will"), ("Art dealing is a higher-risk sector.", "Art"),
    ("Faith in the broker was misplaced.", "Faith"), ("Jack the price up, he said.", "Jack"),
    ("The pat-down of fees was unusual.", "pat"), ("Dean of the faculty signed it.", "Dean"),
]  # fmt: skip
PLACES = ["Lagos", "Hamburg", "Wellington", "Cork", "Rotterdam", "Gdansk", "Limassol", "Dubai",
          "Manchester", "Lyon", "Porto", "Leeds"]  # fmt: skip
CODES = ["TXN-48211", "REF 77120", "INV-2026-0419", "SAR-0993", "CASE 20416", "ALERT A-1187"]


@dataclass
class LSpan:
    start: int
    end: int
    kind: str  # NAME ADDRESS PHONE EMAIL IBAN CARD NATIONAL_ID DOB POSTCODE IP ACCOUNT_FRAGMENT | DISTRACTOR
    value: str
    known: bool = False  # registered in the case before the text is processed
    pool: str = ""  # name pool: curated | invented | common | script
    style: str = ""  # name style, or the distractor subtype


@dataclass
class LDoc:
    source: str
    text: str
    spans: list[LSpan] = field(default_factory=list)
    known_values: list[tuple[str, str]] = field(default_factory=list)


def _side(element: str) -> Split:
    h = hashlib.sha256(("split|" + element.casefold()).encode()).digest()[0]
    return "dev" if h % 2 == 0 else "heldout"


def _pick[T](rng: random.Random, pool: list[T], key: str, split: Split) -> T:
    ok = [x for x in pool if _side(key.format(x)) == split]
    return rng.choice(ok or pool)


def _invented(rng: random.Random, split: Split) -> str:
    for _ in range(200):
        w = rng.choice(_ONSET) + (rng.choice(_MID) if rng.random() < 0.5 else "") + rng.choice(_END)
        if _side(w) == split:
            return w.capitalize()
    return w.capitalize()


def _misspell(rng: random.Random, w: str) -> str:
    if len(w) < 5:
        return w
    i = rng.randrange(1, len(w) - 2)
    op = rng.choice(["swap", "drop", "double", "vowel"])
    if op == "swap":
        return w[:i] + w[i + 1] + w[i] + w[i + 2 :]
    if op == "drop":
        return w[:i] + w[i + 1 :]
    if op == "double":
        return w[:i] + w[i] + w[i:]
    vowels = "aeiou"
    return (
        w[:i]
        + (rng.choice([v for v in vowels if v != w[i].lower()]) if w[i].lower() in vowels else w[i])
        + w[i + 1 :]
    )


@dataclass
class Person:
    """One person as the case knows them, and the ways their name turns up in text."""

    first: str
    last: str
    pool: str
    translit: str | None = None  # another transliteration of the same name
    script: tuple[str, str] | None = None  # (given, family) in another script
    script_name: str = ""
    nick: str | None = None


def draw_person(rng: random.Random, split: Split) -> Person:
    roll = rng.random()
    if roll < 0.10:
        ok = [p for p in TRANSLIT if all(_side(w) == split for w in p[0].split(" ", 1))]
        pair = rng.choice(ok or TRANSLIT)
        first, last = pair[0].split(" ", 1)
        return Person(first, last, "curated", translit=pair[1])
    if roll < 0.22:
        sc = rng.choice(sorted(SCRIPT_FIRST))
        a = _pick(rng, SCRIPT_FIRST[sc], "{}", split)
        b = _pick(rng, SCRIPT_LAST[sc], "{}", split)
        # The case holds a Latin rendering; text shows the original script.
        first = _pick(rng, LATIN_FIRST, "{}", split)
        last = _pick(rng, LATIN_LAST, "{}", split)
        return Person(first, last, "script", script=(a, b), script_name=sc)
    if roll < 0.62:
        first = _pick(rng, LATIN_FIRST, "{}", split)
        last = _pick(rng, LATIN_LAST, "{}", split)
        return Person(first, last, "curated", nick=NICKNAMES.get(first))
    if roll < 0.90:
        return Person(_invented(rng, split), _invented(rng, split), "invented")
    fi = sorted(f for f in FIRST_NAMES if f.isalpha() and _side(f) == split)
    la = sorted(s for s in SURNAMES if s.isalpha() and _side(s) == split)
    return Person(rng.choice(fi).capitalize(), rng.choice(la).capitalize(), "common")


_STYLES = [
    ("full", 30), ("surname", 9), ("first", 5), ("initials", 9), ("upper", 5), ("lower", 4),
    ("swapped", 5), ("misspelt", 9), ("nickname", 6), ("translit", 8), ("script", 12),
]  # fmt: skip


def render_name(rng: random.Random, p: Person, style: str | None = None) -> tuple[str, str]:
    """(text, style actually used). Falls back to `full` when the person has no such form."""
    if style:
        st = style
    elif p.script:
        st = rng.choices(["script", "full", "upper", "surname"], [75, 10, 5, 10])[0]
    else:
        st = rng.choices([s for s, _ in _STYLES], [w for _, w in _STYLES])[0]
    f, la = p.first, p.last
    if st == "translit" and p.translit:
        return p.translit, st
    if st == "script" and p.script:
        a, b = p.script
        sep = "" if p.script_name in ("chinese", "japanese", "korean") else " "
        # Chinese, Japanese and Korean put the family name first and write no space.
        return (b + sep + a if sep == "" else a + sep + b), st
    if st == "nickname" and p.nick:
        return p.nick, st
    if st == "surname":
        return la, st
    if st == "first":
        return f, st
    if st == "initials":
        mid = rng.choice(string.ascii_uppercase)
        return rng.choice(
            [f"{f[0]}. {la}", f"{f[0]}. {mid}. {la}", f"{f[0]} {la}", f"{la}, {f[0]}."]
        ), st
    if st == "upper":
        return f"{f} {la}".upper(), st
    if st == "lower":
        return f"{f} {la}".lower(), st
    if st == "swapped":
        return f"{la}, {f}", st
    if st == "misspelt":
        return f"{_misspell(rng, f)} {_misspell(rng, la)}", st
    return f"{f} {la}", "full"


def _identifier(rng: random.Random, kind: str, surname: str) -> str:
    if kind == "EMAIL":
        user = re.sub(r"[^a-z]", "", surname.lower()) or "user"
        return f"{user}{rng.randint(1, 99)}@{rng.choice(['mail', 'post', 'inbox'])}.example.org"
    if kind == "PHONE":
        return rng.choice([
            f"+44 20 7946 {rng.randint(1000, 9999)}", f"+49 30 {rng.randint(100000, 999999)}",
            f"07700 {rng.randint(100000, 999999)}", f"(415) 555-{rng.randint(1000, 9999)}",
            f"+353 1 555 {rng.randint(1000, 9999)}", f"0044 7700 {rng.randint(100000, 999999)}",
        ])  # fmt: skip
    if kind == "IBAN":
        i = make_iban(rng)
        return " ".join(i[k : k + 4] for k in range(0, len(i), 4)) if rng.random() < 0.6 else i
    if kind == "CARD":
        return make_card(rng)
    if kind == "NATIONAL_ID":
        a = "ABCEGHJKLMNPRSTWXYZ"
        return f"{rng.choice(a)}{rng.choice(a)}{rng.randint(100000, 999999)}{rng.choice('ABCD')}"
    if kind == "POSTCODE":
        return rng.choice(
            ["SW1A 2AA", "M1 1AE", "EC1A 1BB", "B33 8TH", "1012 AB", "90210-1234", "D02 X285"]
        )
    if kind == "ADDRESS":
        street = rng.choice(["Alder", "Bramble", "Cedar", "Dovecote", "Elm", "Foxglove", "Hollin"])
        kindw = rng.choice(["Road", "Street", "Lane", "Close", "Avenue", "Gardens"])
        return rng.choice([
            f"{rng.randint(1, 240)} {street} {kindw}",
            f"Flat {rng.randint(1, 30)}{rng.choice('ABC')}, {rng.randint(1, 99)} {street} {kindw}",
            f"{street}strasse {rng.randint(1, 120)}", f"Rue des {street}s {rng.randint(1, 60)}",
            f"Unit {rng.randint(1, 20)}, {street} Trading Estate",
            f"{rng.randint(1, 99)} {street} Court, {rng.choice(PLACES)}",
        ])  # fmt: skip
    if kind == "IP":
        return f"{rng.randint(11, 220)}.{rng.randint(0, 255)}.{rng.randint(0, 255)}.{rng.randint(1, 254)}"
    if kind == "DOB":
        return rng.choice([
            f"{rng.randint(1, 28):02d}/{rng.randint(1, 12):02d}/{rng.randint(1950, 2002)}",
            f"{rng.randint(1, 28)} March {rng.randint(1950, 2002)}",
            f"{rng.randint(1950, 2002)}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}",
        ])  # fmt: skip
    if kind == "ACCOUNT_FRAGMENT":
        return rng.choice([
            f"ending {rng.randint(1000, 9999)}", f"a/c {rng.randint(10000000, 99999999)}",
            f"sort code {rng.randint(10, 99)}-{rng.randint(10, 99)}-{rng.randint(10, 99)}",
            f"x{rng.randint(1000, 9999)}", f"****{rng.randint(1000, 9999)}",
        ])  # fmt: skip
    raise ValueError(kind)


# Slots: {N1}..{N4} a person drawn for this document, rendered in a random style.
#        {K1}, {K2} people the case knows (registered before processing).
#        {NF1} like N1 but always the full name, for form fields.
#        identifiers: {PHONE} {EMAIL} {IBAN} {CARD} {NID} {POSTCODE} {ADDRESS} {IP} {DOB} {FRAG}
#        distractors: {ORGP} {NEG} {PLACE} {CODE} {AMT} {DATE}
TEMPLATES: dict[str, list[str]] = {
    "payment_reference": [
        "INV {CODE} {K1}",
        "{K1} rent {DATE}",
        "gift to {N1} from {K1}",
        "loan repayment {N1}",
        "{ORGP} {CODE} consulting",
        "school fees {N1} {FRAG}",
        "pls pay {N1} {PHONE}",
        "dad - {N1} - birthday",
        "{N1} {N2} shared taxi {DATE}",
        "settlement {ORGP} ref {CODE}",
        "{N1} flat deposit {ADDRESS}",
    ],
    "case_note": [
        "Spoke to {K1} on {DATE}. Customer explained the {AMT} deposits were from the sale of a vehicle. "
        "Buyer was {N1}, contact {EMAIL}. Funds then moved to {IBAN} in {PLACE}.",
        "Account holder {K1} (DOB: {DOB}) lives at {ADDRESS}, {POSTCODE}. Pattern looks like layering. "
        "Counterparty {ORGP} not on watchlist. Reviewed by {N1}.",
        "{NEG} Called {K1} back on {PHONE}. He said his brother {N1} sends him money. Card {CARD} used "
        "in {PLACE} on {DATE}.",
        "Escalating to L2. {K1} and {K2} share the address {ADDRESS}. Transfers of {AMT} to {ORGP}. "
        "{NEG}",
        "ID check: passport number {NID}. IP {IP} used to log in on {DATE}. {N1} named as authorised "
        "signatory but no evidence on file.",
        "tel call w/ {N1} re {K1}'s account {FRAG}. claims no knowledge of {N2}. {NEG} will chase "
        "{ORGP} for docs",
        "KYC refresh overdue. {K1} unreachable. Neighbour {N1} at {ADDRESS} says the customer moved to "
        "{PLACE}. Sent letter to {POSTCODE}.",
        "Source of funds: sale of shares, per {N1} (financial adviser). Statement shows {AMT} in from "
        "{ORGP}. Payer on the inbound wire was {N2}, {IBAN}.",
        "Second review. I cannot match {N1} to anything in the customer file. Possibly the same person "
        "as {N2} from the {DATE} alert. Asked {K1}, no answer yet. {NEG}",
        "Alert closed - false positive. Name match on {N1} was a different person (DOB {DOB}). "
        "Screening hit cleared by {N2}.",
    ],
    "email": [
        "Hi {K1},\n\nPlease find the statement for {IBAN}. Let {N1} know if you need more.\n\n"
        "Kind regards,\n{N2}\n{PHONE}",
        "From: {K1} <{EMAIL}>\nSubject: Invoice {CODE}\n\nWe paid {AMT} to {ORGP} on {DATE}. "
        "Our contact there is {N1}.",
        "Dear {N1},\n\nYour account {FRAG} has been reviewed on {DATE}. Nothing further is needed.\n\n"
        "Thanks,\n{N2}",
        "Hello,\n\nI am writing on behalf of {N1}. He lives at {ADDRESS} and wants to move {AMT} to his "
        "daughter {K1}. Call me on {PHONE}.\n\nBest,\n{N2}",
        "> {N1} wrote:\n> can you confirm the beneficiary is {K1}?\n\nYes, confirmed. IBAN {IBAN}. "
        "{NEG}\n\n-- \n{N2}\nCompliance",
        "Forwarded message\nFrom: {N1}\nTo: {K1}\nSubject: re transfer\n\nsorry for the delay, the funds "
        "left {ORGP} on {DATE}. my number is {PHONE} if easier. thx, {N2}",
        "Subject: urgent\n\n{N1} here. {NEG} Please release the payment to {FRAG} today, {K1} agreed.",
    ],
    "adverse_media": [
        "{N1}, 54, was charged on {DATE} in connection with fraud involving {ORGP}. Police said {K1} "
        "was a director of the company. Total {AMT}.",
        "A regional report names {N1} and {N2} as shareholders in a firm that moved {AMT} through "
        "{PLACE}. {K1} declined to comment.",
        "Court reports: {N1} of {PLACE} pleaded guilty to false accounting. Prosecutors said the money "
        "passed through accounts held by {ORGP}.",
        "The investigation, led by {N1}, found payments of {AMT} to a company linked to {N2}. {NEG}",
        "Sources close to {ORGP} say the founder, {N1}, has left the country. Her associate {N2} was "
        "arrested in {PLACE} on {DATE}.",
    ],
    "narrative": [
        "On {DATE} the subject, {K1}, deposited {AMT} in cash across three branches. The deposits were "
        "just under the reporting threshold. On the following days the funds were sent to {N1} at "
        "{IBAN}. When asked, {K1} stated the money was a loan to a cousin. {NEG}",
        "The customer {K1} is a director of {ORGP}. Between {DATE} and the following month the account "
        "received {AMT} from {N1}, who is not a known counterparty, and paid {AMT} to {N2} at "
        "{ADDRESS}. We could not verify the purpose of the payments.",
        "Reason for suspicion: rapid movement of funds with no clear economic purpose. The account "
        "{FRAG} was opened on {DATE} by {K1}, with {N1} as the only referee. Telephone {PHONE}.",
    ],
    "kyc_form": [
        "Applicant: {NF1}\nDate of birth: {DOB}\nAddress: {ADDRESS}, {POSTCODE}\nEmail: {EMAIL}\n"
        "Phone: {PHONE}\nNational insurance number: {NID}\nOccupation: baker. Source of funds: salary.",
        "Director: {NF1}\nTax id: {NID}\nRegistered office: {ADDRESS}, {POSTCODE}\nCompany: {ORGP}",
        "Beneficial owner: {NF1}, born {DOB}. Contact {PHONE}. Introduced by {N2}.",
    ],
    "chat": [
        "Is {N1} (account {FRAG}) one of them?",
        "premium means customers like {N1} in segment W1",
        "show payments from {N1} to {ORGP} last month",
        "who is {N1}? is she linked to {K1}?",
        "note for the file: {N1} rang, wants a callback on {PHONE}",
        "can you check {K1}'s transfers to {N1}",
    ],
}


def _fill(
    rng: random.Random, slot: str, people: dict[str, Person]
) -> tuple[str, str, str, str, bool]:
    """(text, kind, pool, style, known). kind is '' for text that carries no label."""
    if slot in ("N1", "N2", "N3", "N4", "K1", "K2", "NF1"):
        key = {"NF1": "N1"}.get(slot, slot)
        p = people[key]
        if p.script_name and slot.startswith("K"):
            # A known party is registered in Latin script; their text form is Latin.
            text, st = render_name(rng, p, rng.choice(["full", "surname", "upper", "initials"]))
            return text, "NAME", p.pool, st, True
        text, st = render_name(rng, p, "full" if slot == "NF1" else None)
        return text, "NAME", p.pool, st, slot.startswith("K")
    if slot in (
        "PHONE",
        "EMAIL",
        "IBAN",
        "CARD",
        "NID",
        "POSTCODE",
        "ADDRESS",
        "IP",
        "DOB",
        "FRAG",
    ):
        kind = {"NID": "NATIONAL_ID", "FRAG": "ACCOUNT_FRAGMENT"}.get(slot, slot)
        v = _identifier(rng, kind, people["K1"].last)
        return v, kind, "", "", kind in ("IBAN", "EMAIL") and rng.random() < 0.35
    if slot == "ORGP":
        return rng.choice(ORG_LOOKALIKE), "DISTRACTOR", "", "org_person_like", False
    if slot == "PLACE":
        return rng.choice(PLACES), "DISTRACTOR", "", "place", False
    if slot == "CODE":
        return rng.choice(CODES), "DISTRACTOR", "", "code", False
    if slot == "AMT":
        return (
            f"{rng.choice(['GBP ', 'EUR ', '$'])}{rng.randint(900, 49999):,}",
            "DISTRACTOR",
            "",
            "amount",
            False,
        )
    if slot == "DATE":
        return (
            f"2026-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}",
            "DISTRACTOR",
            "",
            "date",
            False,
        )
    raise ValueError(slot)


def build_corpus(seed: int = 20261206, n: int = 600, split: Split = "heldout") -> list[LDoc]:
    rng = random.Random(f"fincrime-freetext-{CORPUS_VERSION}-{seed}-{split}")  # noqa: S311
    sources = list(TEMPLATES)
    docs: list[LDoc] = []
    for i in range(n):
        source = sources[i % len(sources)]
        tpl = rng.choice(TEMPLATES[source])
        people = {k: draw_person(rng, split) for k in ("N1", "N2", "N3", "N4", "K1", "K2")}
        doc = LDoc(source, "")
        out: list[str] = []
        pos = 0
        k = 0
        while k < len(tpl):
            if tpl[k] != "{":
                out.append(tpl[k])
                pos += 1
                k += 1
                continue
            j = tpl.index("}", k)
            slot = tpl[k + 1 : j]
            k = j + 1
            if slot == "NEG":
                sentence, word = rng.choice(NAME_WORD_NEG)
                out.append(sentence)
                at = sentence.index(word)
                doc.spans.append(
                    LSpan(pos + at, pos + at + len(word), "DISTRACTOR", word, style="name_word")
                )
                pos += len(sentence)
                continue
            text, kind, pool, style, known = _fill(rng, slot, people)
            out.append(text)
            if kind:
                doc.spans.append(LSpan(pos, pos + len(text), kind, text, known, pool, style))
            pos += len(text)
        doc.text = "".join(out)
        reg: set[str] = set()
        for key in ("K1", "K2"):
            p = people[key]
            if f"{{{key}}}" in tpl:
                reg.add(f"{p.first} {p.last}")
        doc.known_values = [("PERSON", v) for v in sorted(reg)]
        for s in doc.spans:
            if s.kind in ("IBAN", "EMAIL") and s.known:
                doc.known_values.append(("ACCT" if s.kind == "IBAN" else "CONTACT", s.value))
        # Names written in a way the case's own value does not match are not "known" in effect,
        # even in a slot of a known person: only the exact registered forms are found by lookup.
        for s in doc.spans:
            if (
                s.kind == "NAME"
                and s.known
                and s.style in ("misspelt", "nickname", "translit", "script")
            ):
                s.known = False
        docs.append(doc)
    return docs


def build_split_check() -> dict[str, bool]:
    """True when no name element is used by both splits (the construction guarantees it;
    this is the test's way to see it)."""
    dev = build_corpus(1, 300, "dev")
    held = build_corpus(1, 300, "heldout")

    def parts(docs: list[LDoc]) -> set[str]:
        return {
            w.casefold()
            for d in docs
            for s in d.spans
            if s.kind == "NAME"
            and s.pool in ("curated", "invented", "script")
            and s.style == "full"
            for w in re.split(r"[ ,.]+", s.value)
            if len(w) > 2
        }

    return {"disjoint": not (parts(dev) & parts(held))}


__all__ = ["CORPUS_VERSION", "LDoc", "LSpan", "Person", "build_corpus", "build_split_check"]
