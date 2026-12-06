"""Leakage and detector metrics on the synthetic corpus.

    python -m ella_vault.evaluation [--seed 7] [--n 600] [--json]

Three measurements, each reported per kind:

  detector precision and recall   `detect()` alone, no case knowledge. A detection counts as
                                  a hit when it overlaps a labelled span of the same kind by at
                                  least half of the shorter one. Precision is over everything
                                  detected; distractors are not personal data, so a detection
                                  inside one is a false positive.
  pipeline leak rate              the full scrubber with the case's known parties registered.
                                  A span leaks when its raw value (folded) still appears in the
                                  output. Reported separately for known and unknown parties.
  over-redaction                  share of distractor spans whose text disappeared.

The numbers depend on the corpus and its pools. They are a regression signal and a way to see
where the backstop is weak, not a claim about real-world text (docs/adr/0033).
"""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .corpus import Doc, build_corpus
from .crypto import LocalKeyProvider, new_kek_secret, parse_kek
from .detectors import detect
from .scrub import FreeTextScrubber
from .textnorm import fold
from .vault import Vault


@dataclass
class Counts:
    tp: int = 0
    fp: int = 0
    fn: int = 0

    @property
    def precision(self) -> float:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else 1.0

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else 1.0


@dataclass
class Report:
    docs: int
    detector: dict[str, Counts] = field(default_factory=dict)
    leak: dict[str, list[int]] = field(default_factory=dict)  # key -> [leaked, total]
    overredaction: list[int] = field(default_factory=lambda: [0, 0])
    withheld: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "docs": self.docs,
            "detector": {
                k: {"tp": c.tp, "fp": c.fp, "fn": c.fn,
                    "precision": round(c.precision, 3), "recall": round(c.recall, 3)}
                for k, c in sorted(self.detector.items())
            },
            "leak_rate": {k: {"leaked": a, "total": b, "rate": round(a / b, 4) if b else 0.0}
                          for k, (a, b) in sorted(self.leak.items())},
            "over_redaction": {"redacted": self.overredaction[0], "total": self.overredaction[1],
                               "rate": round(self.overredaction[0] / max(1, self.overredaction[1]), 4)},
            "withheld_docs": self.withheld,
        }  # fmt: skip


def _overlap(a0: int, a1: int, b0: int, b1: int) -> bool:
    inter = min(a1, b1) - max(a0, b0)
    return inter > 0 and inter * 2 >= min(a1 - a0, b1 - b0)


def evaluate_detectors(docs: list[Doc], *, strict: bool = False) -> dict[str, Counts]:
    out: dict[str, Counts] = defaultdict(Counts)
    for d in docs:
        dets = [x for x in detect(d.text, pairs=strict) if x.confidence >= (0.5 if strict else 0.6)]
        used: set[int] = set()
        for s in d.spans:
            if s.kind == "DISTRACTOR":
                continue
            hit = next(
                (
                    i
                    for i, x in enumerate(dets)
                    if x.kind == s.kind and _overlap(s.start, s.end, x.start, x.end)
                ),
                None,
            )
            if hit is None:
                out[s.kind].fn += 1
            else:
                out[s.kind].tp += 1
                used.add(hit)
        for i, x in enumerate(dets):
            if i in used:
                continue
            # a detection on a name span of another kind is not a false positive for that kind
            no_real_overlap = not any(
                s.kind != "DISTRACTOR" and _overlap(s.start, s.end, x.start, x.end) for s in d.spans
            )
            no_same_kind = not any(
                s.kind == x.kind and _overlap(s.start, s.end, x.start, x.end) for s in d.spans
            )
            if no_real_overlap or no_same_kind:
                out[x.kind].fp += 1
    total = Counts()
    for c in out.values():
        total.tp, total.fp, total.fn = total.tp + c.tp, total.fp + c.fp, total.fn + c.fn
    out["ALL"] = total
    return dict(out)


def _leaked(value: str, output: str) -> bool:
    return fold(value)[0].strip() in fold(output)[0]


def evaluate_pipeline(
    docs: list[Doc], workdir: Path, *, use_known: bool = True, strict: bool = False
) -> Report:
    kid, key = parse_kek(_secret(new_kek_secret("eval")))
    vault = Vault(
        workdir / "eval-vault.sqlite", LocalKeyProvider.from_keys({kid: key}, kid), durable=False
    )
    rep = Report(len(docs))
    for i, d in enumerate(docs):
        case = vault.case(f"eval-{i}")
        if use_known:
            for kind, raw in d.known_values:
                case.token(kind, raw)
        res = FreeTextScrubber(case, strict=strict).scrub(d.text)
        rep.withheld += res.withheld
        for s in d.spans:
            if s.kind == "DISTRACTOR":
                rep.overredaction[1] += 1
                rep.overredaction[0] += not _leaked(s.value, res.text)
                continue
            key_ = f"{'known' if s.known else 'unknown'}:{s.kind}"
            for k in (key_, f"{'known' if s.known else 'unknown'}:ALL", "ALL"):
                row = rep.leak.setdefault(k, [0, 0])
                row[1] += 1
                row[0] += _leaked(s.value, res.text)
            if s.kind == "NAME":
                k = f"unknown-name-pool:{s.pool}" if not s.known else f"known-name-pool:{s.pool}"
                row = rep.leak.setdefault(k, [0, 0])
                row[1] += 1
                row[0] += _leaked(s.value, res.text)
    vault.evict()
    return rep


def _secret(v: str) -> Any:
    from ella_connector_sdk.secretrefs import Secret

    return Secret(v)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--n", type=int, default=600)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    docs = build_corpus(a.seed, a.n)
    with tempfile.TemporaryDirectory() as t:
        rep = evaluate_pipeline(docs, Path(t))
    det = evaluate_detectors(docs)
    out = {"seed": a.seed, **rep.as_dict(),
           "detector": {k: {"precision": round(c.precision, 3), "recall": round(c.recall, 3),
                            "tp": c.tp, "fp": c.fp, "fn": c.fn} for k, c in sorted(det.items())}}  # fmt: skip
    if a.json:
        print(json.dumps(out, indent=2))
        return
    print(f"corpus: {a.n} documents, seed {a.seed}")
    print("\ndetector alone (no case knowledge)")
    for k, v in out["detector"].items():
        print(
            f"  {k:12s} precision {v['precision']:.3f}  recall {v['recall']:.3f}  (tp {v['tp']} fp {v['fp']} fn {v['fn']})"
        )
    print("\nfull scrubber, case parties registered: share of spans whose value is still present")
    for k, v in out["leak_rate"].items():
        print(f"  {k:28s} {v['leaked']:4d}/{v['total']:4d}  {v['rate']:.4f}")
    o = out["over_redaction"]
    print(f"\nover-redaction (distractors removed): {o['redacted']}/{o['total']} = {o['rate']:.4f}")
    print(f"documents withheld whole: {out['withheld_docs']}")


if __name__ == "__main__":
    main()


_ = os  # keep os imported for callers that set TMPDIR before running
