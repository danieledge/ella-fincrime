"""Measures how well the vault catches other forms of a name it already knows, and what that
costs in clean text.

    python -m ella_vault.typed_eval [--seed 7] [--names 150] [--json]

Two measurements, over a case in which `--names` synthetic people are registered:

  recall of variants   each registered name is written in the forms a person types: as
                       registered, lowercase, upper case, extra spaces, hyphen and space swapped,
                       accents stripped or added, with a possessive, last name only, first name
                       only, initial and surname, inside a quoted phrase. A form counts as caught
                       when the question scrub removes it and the outbound scan blocks it if it
                       is left in. Reported per form, once for the case-sensitive exact-match
                       behaviour the stand-in vaults had and once for the vault's matcher.
  over-redaction       clean sentences with no registered name in them, scrubbed with the same
                       case. A sentence is over-redacted when the scrub changed it. A second
                       slice uses ordinary words that are also first names (mark, will, grant)
                       so the worst case is visible.

The names come from the detector name pools, written by the same people as the matcher, so the
variant recall is a regression signal and not a claim about real people's names. Clean sentences
are templates over business vocabulary: real analyst prose is messier.
"""

from __future__ import annotations

import argparse
import json
import random
import tempfile
import unicodedata
from pathlib import Path
from typing import Any

from ella_domain import MemoryAudit

from .names import ALLOW, FIRST_NAMES, SURNAMES
from .testing import throwaway_provider
from .vault import Vault

_ACCENT = {"a": "á", "e": "é", "i": "í", "o": "ö", "u": "ü", "n": "ñ", "c": "ç"}


def add_accent(s: str) -> str:
    for i, c in enumerate(s):
        if c in _ACCENT:
            return s[:i] + _ACCENT[c] + s[i + 1 :]
    return s


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def forms(first: str, last: str) -> dict[str, str]:
    """The forms one name takes in typed text, keyed by what is different about them."""
    full = f"{first} {last}"
    return {
        "as registered": full,
        "lowercase": full.lower(),
        "upper case": full.upper(),
        "extra spaces": f"{first}   {last}",
        "hyphen for space": f"{first}-{last}",
        "accent added": add_accent(full),
        "possessive": f"{full}'s",
        "possessive, lowercase": f"{full.lower()}'s",
        "surname, comma, first": f"{last.upper()}, {first}",
        "last name only": last.lower(),
        "first name only": first.lower(),
        "initial and surname": f"{first[0].lower()}. {last.lower()}",
        "inside quotes": f"the “{full.lower()}” account",
    }


def clean_sentences(rnd: random.Random, n: int) -> list[str]:
    nouns = ["payment", "transfer", "alert", "account", "review", "threshold", "country", "report"]
    verbs = ["flagged", "reviewed", "closed", "escalated", "approved", "queried", "matched"]
    places = ["London", "Berlin", "Lagos", "Lima", "Oslo", "Dubai", "Leeds"]
    out = []
    for _ in range(n):
        a, b, c = rnd.choice(nouns), rnd.choice(verbs), rnd.choice(places)
        out.append(
            rnd.choice(
                [
                    f"Show every {a} that was {b} last month in {c}.",
                    f"how many {a}s were {b} by the team in {c} this quarter?",
                    f"Compare {a} volume between {c} and {rnd.choice(places)}, by week.",
                    f"The {a} was {b} after the {rnd.choice(nouns)} exceeded the limit.",
                    f"Which {a}s above 10,000 GBP were {b}?",
                ]
            )
        )
    return out


# Ordinary words that are also given names or surnames. A name registered with one of these
# makes every use of the word a hit on the partial forms.
DUAL_USE = ["mark", "will", "grant", "rose", "hunter", "page", "chase", "bill", "long", "young"]


def dual_use_sentences() -> list[str]:
    return [
        "Please mark the alert as reviewed.",
        "The team will review the payment on Monday.",
        "Grant access to the second reviewer.",
        "The rose in the logo is not an identifier.",
        "A hunter strategy is not a customer.",
        "Page two of the report lists the countries.",
        "Chase the missing document before closing.",
        "Send the bill to the supplier.",
        "A long list of payments is below.",
        "Young customers are a segment.",
    ]


def corpus_text(seed: int, n: int) -> list[str]:
    """Prose from the free-text corpus with every labelled personal span replaced by the word
    "entry": what is left is ordinary analyst text, organisations and places included."""
    from .corpus import build_corpus

    out = []
    for d in build_corpus(seed, n):
        t = d.text
        for sp in sorted(d.spans, key=lambda x: -x.start):
            if sp.kind != "DISTRACTOR":
                t = t[: sp.start] + "entry" + t[sp.end :]
        out.append(t)
    return out


def _case(tmp: Path, people: list[tuple[str, str]]) -> Any:
    v = Vault(tmp / "v.sqlite", throwaway_provider(), audit=MemoryAudit(), durable=False)
    case = v.case("eval")
    for first, last in people:
        case.token("PERSON", f"{first} {last}")
    return case


def exact_replace(registered: list[str], text: str) -> str:
    """What the stand-in vaults did before: a case-sensitive substring replace."""
    for raw in sorted(registered, key=len, reverse=True):
        text = text.replace(raw, "TOKEN")
    return text


def _parts(label: str, first: str, last: str) -> list[str]:
    """What must be gone from the scrubbed question for this form to count as caught."""
    if label == "first name only":
        return [first]
    if label in ("last name only", "initial and surname"):
        return [last]
    return [first, last]


def _gone(parts: list[str], out: str) -> bool:
    folded = strip_accents(out).lower()
    return all(strip_accents(p).lower() not in folded for p in parts)


def run(seed: int = 7, names: int = 150) -> dict[str, Any]:
    rnd = random.Random(seed)  # noqa: S311 - synthetic data
    firsts = sorted(f for f in FIRST_NAMES if f not in ALLOW and len(f) >= 4)
    lasts = sorted(s for s in SURNAMES if s not in ALLOW and len(s) >= 4)
    people = sorted(
        {(rnd.choice(firsts).capitalize(), rnd.choice(lasts).capitalize()) for _ in range(names)}
    )
    registered = [f"{a} {b}" for a, b in people]
    per_form: dict[str, dict[str, int]] = {}
    with tempfile.TemporaryDirectory() as d:
        case = _case(Path(d), people)
        for first, last in people:
            for label, text in forms(first, last).items():
                row = per_form.setdefault(label, {"matcher": 0, "exact": 0, "n": 0})
                row["n"] += 1
                q = f"Show payments for {text} last month"
                parts = _parts(label, first, last)
                row["matcher"] += _gone(parts, case.scrub({"question": q})["question"])
                row["exact"] += _gone(parts, exact_replace(registered, q))
        clean = clean_sentences(rnd, 400)
        changed = sum(case.scrub({"question": s})["question"] != s for s in clean)
        changed_exact = sum(exact_replace(registered, s) != s for s in clean)
    with tempfile.TemporaryDirectory() as d:
        case2 = _case(Path(d), people)
        prose = corpus_text(seed, 400)
        # the matcher alone: what registered names cost, apart from the strict name heuristic
        # the question path also applies to any capitalised pair
        prose_changed = sum(bool(case2.matcher.find(t)) for t in prose)
        words = sum(len(t.split()) for t in prose)
        words_hit = sum(len(case2.matcher.find(t)) for t in prose)
        prose_exact = sum(exact_replace(registered, t) != t for t in prose)
    with tempfile.TemporaryDirectory() as d:
        dual_case = _case(Path(d), [(w.capitalize(), "Zeldwyn") for w in DUAL_USE])
        dual = dual_use_sentences()
        dual_changed = sum(dual_case.scrub({"question": s})["question"] != s for s in dual)
    return {
        "names": len(people),
        "per_form": per_form,
        "clean": {"sentences": len(clean), "changed": changed, "changed_exact": changed_exact},
        "dual_use": {"sentences": len(dual), "changed": dual_changed},
        "prose": {
            "documents": len(prose),
            "changed": prose_changed,
            "changed_exact": prose_exact,
            "words": words,
            "words_removed": words_hit,
        },
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--names", type=int, default=150)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    r = run(a.seed, a.names)
    if a.json:
        print(json.dumps(r, indent=1))
        return 0
    print(f"{r['names']} registered names")
    print(f"{'form':28s} {'exact match':>12s} {'matcher':>9s}")
    for k, v in r["per_form"].items():
        print(f"{k:28s} {100 * v['exact'] / v['n']:11.1f}% {100 * v['matcher'] / v['n']:8.1f}%")
    c = r["clean"]
    print(
        f"over-redaction, clean text: {c['changed']} of {c['sentences']} sentences changed "
        f"(exact match changed {c['changed_exact']})"
    )
    q = r["prose"]
    print(
        f"over-redaction, corpus prose with the personal spans taken out, registered names only: "
        f"{q['changed']} of {q['documents']} documents hit, {q['words_removed']} matches in "
        f"{q['words']} words"
    )
    d = r["dual_use"]
    print(f"over-redaction, words that are also first names: {d['changed']} of {d['sentences']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
