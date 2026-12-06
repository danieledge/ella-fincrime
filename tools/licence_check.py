#!/usr/bin/env python3
"""Licence allow-list check for installed Python dependencies.

Reads the metadata of every installed distribution and fails (exit 1) if any licence is
copyleft, source-available, non-commercial or unrecognised. Permissive licences pass.
MPL-2.0 passes as file-level copyleft used unmodified. The project's own `ella-*`
packages are skipped.

Usage:
  python tools/licence_check.py            check the current environment
  python tools/licence_check.py --list     also print every dependency and its licence
  python tools/licence_check.py --path DIR check distributions found in DIR instead
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from importlib import metadata

DENY = re.compile(
    r"\bL?A?GPL|GNU (Affero |Lesser )?General Public|Server Side Public|\bSSPL|\bBUSL|"
    r"Business Source|\bBSL\b|Commons Clause|Elastic License|\bELv?2\b|non-?commercial|"
    r"\bCC[- ]BY[- ]NC|Sustainable Use|Polyform|\bEUPL|\bCDDL|\bOSL\b|\bRPL\b",
    re.IGNORECASE,
)
ALLOW = re.compile(
    r"\bMIT\b|\bBSD\b|Apache|\bISC\b|\bPSF\b|Python Software Foundation|Python-2\.0|"
    r"Unlicense|\bCC0|public domain|\bZlib\b|\bHPND\b|\b0BSD\b|\bCNRI-Python\b",
    re.IGNORECASE,
)
WEAK = re.compile(r"\bMPL\b|MPL-|Mozilla Public", re.IGNORECASE)

# Named exceptions, each with the reason. Keep this list short.
EXCEPTIONS: dict[str, str] = {
    "psycopg": "LGPL-3.0, unmodified, required by the Postgres checkpointer (PLAN.md section 4, row 4)",
}
SKIP_PREFIXES = ("ella-", "ella_")

# Ordering for combining alternatives: lower is better.
_RANK = {"allow": 0, "weak": 1, "unknown": 2, "deny": 3}


@dataclass(frozen=True)
class Dep:
    name: str
    version: str
    expression: str  # SPDX-style License-Expression, if any
    license_text: str  # short License field, if any
    classifiers: tuple[str, ...]


@dataclass(frozen=True)
class Finding:
    name: str
    version: str
    verdict: str  # allow | weak | unknown | deny
    shown: str


def _atom(text: str) -> str:
    if DENY.search(text):
        return "deny"
    if WEAK.search(text):
        return "weak"
    if ALLOW.search(text):
        return "allow"
    return "unknown"


def _eval_expression(expr: str) -> str:
    """Evaluate `A AND (B OR C)` style expressions: OR takes the best side, AND the worst."""
    tokens = re.findall(r"\(|\)|\bAND\b|\bOR\b|[^\s()]+", expr, flags=re.IGNORECASE)
    pos = 0

    def parse_or() -> str:
        nonlocal pos
        best = parse_and()
        while pos < len(tokens) and tokens[pos].upper() == "OR":
            pos += 1
            other = parse_and()
            best = min(best, other, key=_RANK.__getitem__)
        return best

    def parse_and() -> str:
        nonlocal pos
        worst = parse_atom()
        while pos < len(tokens) and tokens[pos].upper() == "AND":
            pos += 1
            other = parse_atom()
            worst = max(worst, other, key=_RANK.__getitem__)
        return worst

    def parse_atom() -> str:
        nonlocal pos
        if pos >= len(tokens):
            return "unknown"
        tok = tokens[pos]
        if tok == "(":
            pos += 1
            v = parse_or()
            if pos < len(tokens) and tokens[pos] == ")":
                pos += 1
            return v
        pos += 1
        return _atom(tok)

    return parse_or()


def classify(dep: Dep) -> Finding:
    if dep.expression:
        return Finding(dep.name, dep.version, _eval_expression(dep.expression), dep.expression)
    candidates = ([dep.license_text] if dep.license_text else []) + list(dep.classifiers)
    if not candidates:
        return Finding(dep.name, dep.version, "unknown", "no licence metadata")
    verdicts = [_atom(c) for c in candidates]
    if "deny" in verdicts:  # one bad declaration is enough without an expression to say otherwise
        return Finding(dep.name, dep.version, "deny", "; ".join(candidates))
    return Finding(
        dep.name, dep.version, min(verdicts, key=_RANK.__getitem__), "; ".join(candidates)
    )


def check(deps: Iterable[Dep]) -> tuple[list[Finding], list[Finding]]:
    """Return (all findings, violations)."""
    allf: list[Finding] = []
    bad: list[Finding] = []
    for d in deps:
        if d.name.lower().startswith(SKIP_PREFIXES):
            continue
        f = classify(d)
        allf.append(f)
        if f.verdict in ("deny", "unknown") and d.name.lower() not in EXCEPTIONS:
            bad.append(f)
    return allf, bad


def load_deps(path: list[str] | None = None) -> list[Dep]:
    out: list[Dep] = []
    for dist in metadata.distributions(path=path) if path else metadata.distributions():
        md = dist.metadata
        name = md["Name"]
        if not name:
            continue
        text = (md.get("License") or "").strip()
        if "\n" in text or len(text) > 100:
            text = ""
        classifiers = tuple(
            c.split("::")[-1].strip()
            for c in md.get_all("Classifier") or []
            if c.startswith("License")
        )
        out.append(
            Dep(name, dist.version, (md.get("License-Expression") or "").strip(), text, classifiers)
        )
    return sorted(out, key=lambda d: d.name.lower())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--path", action="append", help="directory holding *.dist-info folders")
    args = ap.parse_args(argv)
    allf, bad = check(load_deps(args.path))
    if args.list:
        for f in allf:
            print(f"{f.verdict:8} {f.name} {f.version}  {f.shown}")
    for f in bad:
        print(f"FAIL {f.name} {f.version}: {f.verdict} licence ({f.shown})", file=sys.stderr)
    print(f"checked {len(allf)} distributions, {len(bad)} not allowed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
