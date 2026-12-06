"""Measure redaction pipelines on the labelled free-text corpus, and qualify one for the gate.

    python -m ella_vault.freetext_eval                     report, pattern redactors only
    python -m ella_vault.freetext_eval --ner en_core_web_sm --ner en_core_web_md --presidio
    python -m ella_vault.freetext_eval --qualify out.json --pipeline union-sm --ner en_core_web_sm

What is reported, per redactor and per union, on the dev split and on the held-out split:

  recall           share of labelled spans fully covered by the redactor's spans (every letter
                   of the span is inside some detection). A name caught only in part counts as
                   a miss, because the rest of it still goes out. With a Wilson 95 percent
                   interval, per kind, per name style and per name pool.
  overlap recall   the looser figure: any detection overlapping the span. Shown so the gap
                   between "touched" and "covered" is visible.
  precision        share of a redactor's spans that overlap some labelled personal-data span.
  over-redaction   share of distractor spans (look-alike organisations, ordinary words that are
                   also names, places, codes, amounts, dates) that a detection overlaps.
  residual leak    through the full path (case parties registered, known-value lookup, then the
                   pipeline): share of unknown names of which any word of three or more letters
                   is still in the output. This is the figure the 86 percent in docs/adr/0034
                   is the comparable of.
  latency          milliseconds per document, median and 95th percentile, on this machine.

The corpus is generated (`corpus2.py`); the numbers describe that corpus. They say how a
pipeline does on templated synthetic text with the stated name pools, not on a firm's real text.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import statistics
import tempfile
import time
import uuid
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .corpus2 import CORPUS_VERSION, LDoc, LSpan, Split, build_corpus
from .crypto import LocalKeyProvider, new_kek_secret, parse_kek
from .detectors import Detection
from .freetext import Qualification, now_iso, wilson
from .redact import (
    CapsWordRedactor,
    PatternRedactor,
    RedactionPipeline,
    Redactor,
    RedactorError,
    ScriptRedactor,
)
from .textnorm import fold, words
from .vault import Vault

DEFAULT_SEED = 20261206
DEFAULT_N = 800


def corpus_sha256(docs: Sequence[LDoc]) -> str:
    blob = json.dumps(
        [[d.text, [(s.start, s.end, s.kind) for s in d.spans]] for d in docs], ensure_ascii=False
    )
    return hashlib.sha256(blob.encode()).hexdigest()


@dataclass
class Tally:
    hits: int = 0
    total: int = 0

    def add(self, hit: bool) -> None:
        self.total += 1
        self.hits += bool(hit)

    @property
    def rate(self) -> float:
        return self.hits / self.total if self.total else 0.0

    def ci(self) -> tuple[float, float]:
        return wilson(self.hits, self.total)

    def as_dict(self) -> dict[str, Any]:
        lo, hi = self.ci()
        return {"hits": self.hits, "total": self.total, "rate": round(self.rate, 4),
                "ci95": [round(lo, 4), round(hi, 4)]}  # fmt: skip


@dataclass
class Measurement:
    name: str
    split: str
    docs: int
    covered: dict[str, Tally] = field(default_factory=lambda: defaultdict(Tally))
    touched: dict[str, Tally] = field(default_factory=lambda: defaultdict(Tally))
    useful: dict[str, Tally] = field(
        default_factory=lambda: defaultdict(Tally)
    )  # per detected kind
    distractor: dict[str, Tally] = field(default_factory=lambda: defaultdict(Tally))
    collateral: Tally = field(default_factory=Tally)  # ordinary words that were redacted
    leak: dict[str, Tally] = field(default_factory=lambda: defaultdict(Tally))
    latency_ms: list[float] = field(default_factory=list)
    name_per_doc: list[tuple[int, int]] = field(default_factory=list)

    def bootstrap_name_recall(self, rounds: int = 1000, seed: int = 1) -> tuple[float, float]:
        """95 percent interval from resampling whole documents (names in one document are
        correlated, so this is wider than the Wilson interval)."""
        rows = [r for r in self.name_per_doc if r[1]]
        if not rows:
            return (0.0, 1.0)
        rng = random.Random(seed)  # noqa: S311
        vals: list[float] = []
        for _ in range(rounds):
            pick = [rows[rng.randrange(len(rows))] for _ in rows]
            vals.append(sum(h for h, _ in pick) / sum(t for _, t in pick))
        vals.sort()
        return (vals[int(0.025 * rounds)], vals[int(0.975 * rounds) - 1])

    def qualification(
        self, pipeline: RedactionPipeline, docs: Sequence[LDoc], seed: int
    ) -> Qualification:
        return Qualification(
            pipeline=pipeline.fingerprint(),
            components=tuple(pipeline.describe()),
            corpus_version=CORPUS_VERSION,
            corpus_seed=seed,
            split=self.split,
            corpus_sha256=corpus_sha256(docs),
            docs=self.docs,
            recall={k: (t.hits, t.total) for k, t in self.covered.items() if ":" not in k},
            measured_at=now_iso(),
        )

    def summary(self) -> dict[str, Any]:
        lat = sorted(self.latency_ms)
        blo, bhi = self.bootstrap_name_recall()
        return {
            "name": self.name,
            "split": self.split,
            "docs": self.docs,
            "recall": {k: t.as_dict() for k, t in sorted(self.covered.items())},
            "overlap_recall": {
                k: t.as_dict() for k, t in sorted(self.touched.items()) if ":" not in k
            },
            "precision": {k: t.as_dict() for k, t in sorted(self.useful.items())},
            "over_redaction": {k: t.as_dict() for k, t in sorted(self.distractor.items())},
            "collateral_words": self.collateral.as_dict(),
            "residual_leak": {k: t.as_dict() for k, t in sorted(self.leak.items())},
            "name_recall_doc_bootstrap_ci95": [round(blo, 4), round(bhi, 4)],
            "latency_ms": {
                "median": round(statistics.median(lat), 2) if lat else 0.0,
                "p95": round(lat[int(0.95 * (len(lat) - 1))], 2) if lat else 0.0,
            },
        }


_WORDS = re.compile(r"[A-Za-z]{3,}")


def _intervals(dets: Sequence[Detection]) -> list[tuple[int, int]]:
    return [(d.start, d.end) for d in dets]


def _covered(span: LSpan, ivs: Sequence[tuple[int, int]], text: str) -> bool:
    for i in range(span.start, span.end):
        if text[i].isalnum() and not any(a <= i < b for a, b in ivs):
            return False
    return True


def _touched(a0: int, a1: int, ivs: Sequence[tuple[int, int]]) -> bool:
    return any(min(a1, b) - max(a0, s) > 0 for s, b in ivs)


def _half_overlap(a0: int, a1: int, b0: int, b1: int) -> bool:
    inter = min(a1, b1) - max(a0, b0)
    return inter > 0 and inter * 2 >= min(a1 - a0, b1 - b0)


def _word_leaked(span: LSpan, ivs: Sequence[tuple[int, int]], text: str) -> bool:
    """Some word of three or more letters in the span has a character outside every detection."""
    i = span.start
    while i < span.end:
        if text[i].isalpha():
            j = i
            while j < span.end and text[j].isalpha():
                j += 1
            if j - i >= 3 and any(not any(a <= k < b for a, b in ivs) for k in range(i, j)):
                return True
            i = j
        else:
            i += 1
    return False


def _keys(s: LSpan) -> list[str]:
    ks = [s.kind]
    if s.kind == "NAME":
        ks += [f"NAME:style={s.style}", f"NAME:pool={s.pool}"]
    return ks


def measure(
    name: str,
    spans_of: Callable[[str], list[Detection]],
    docs: Sequence[LDoc],
    split: Split,
) -> Measurement:
    m = Measurement(name, split, len(docs))
    for d in docs:
        t0 = time.perf_counter()
        dets = spans_of(d.text)
        m.latency_ms.append((time.perf_counter() - t0) * 1000)
        ivs = _intervals(dets)
        hit = tot = 0
        for s in d.spans:
            if s.kind == "DISTRACTOR":
                for k in ("ALL", f"style={s.style}"):
                    m.distractor[k].add(_touched(s.start, s.end, ivs))
                continue
            ok = _covered(s, ivs, d.text)
            near = _touched(s.start, s.end, ivs)
            for k in [*_keys(s), "ALL"]:
                m.covered[k].add(ok)
                m.touched[k].add(near)
            if s.kind == "NAME":
                tot += 1
                hit += ok
        m.name_per_doc.append((hit, tot))
        for w in _WORDS.finditer(d.text):
            if not any(
                s.kind != "DISTRACTOR" and min(w.end(), s.end) - max(w.start(), s.start) > 0
                for s in d.spans
            ):
                m.collateral.add(_touched(w.start(), w.end(), ivs))
        for x in dets:
            useful = any(
                s.kind != "DISTRACTOR" and _half_overlap(x.start, x.end, s.start, s.end)
                for s in d.spans
            )
            m.useful[x.kind].add(useful)
            m.useful["ALL"].add(useful)
    return m


def residual_leak(
    pipeline: RedactionPipeline, docs: Sequence[LDoc], workdir: Path, m: Measurement
) -> None:
    """The full path: the case's known values are replaced first, then the pipeline's spans.
    A name leaks if any word of three letters or more of it is still in the output."""
    kid, key = parse_kek(_secret(new_kek_secret("eval")))
    vault = Vault(
        workdir / f"ft-{uuid.uuid4().hex}.sqlite",
        LocalKeyProvider.from_keys({kid: key}, kid),
        durable=False,
    )
    for i, d in enumerate(docs):
        case = vault.case(f"ft-{i}")
        for kind, raw in d.known_values:
            case.token(kind, raw)
        staged = case.scrub(d.text)
        out, _ = pipeline.apply(staged, _minter(case))
        out_words = {w for w, _, _ in words(fold(out)[0])}
        for s in d.spans:
            if s.kind != "NAME":
                continue
            ws = [w for w, _, _ in words(fold(s.value)[0]) if len(w) >= 3]
            leaked = any(w in out_words for w in ws) if ws else False
            cls = "known" if s.known else "unknown"
            for k in (f"{cls}:NAME", f"{cls}:pool={s.pool}", f"{cls}:style={s.style}"):
                m.leak[k].add(leaked)
            if not s.known and s.pool in ("curated", "invented", "script"):
                m.leak["unknown:uncommon"].add(leaked)
    vault.evict()


def _minter(case: Any) -> Callable[[str, str], str]:
    def mint(kind: str, raw: str) -> str:
        return str(case.token(kind, raw))

    return mint


def _secret(v: str) -> Any:
    from ella_connector_sdk.secretrefs import Secret

    return Secret(v)


def evaluate(
    name: str,
    pipeline: RedactionPipeline,
    docs: Sequence[LDoc],
    split: Split,
    workdir: Path,
) -> Measurement:
    m = measure(name, pipeline.spans, docs, split)
    residual_leak(pipeline, docs, workdir, m)
    return m


def qualify(
    pipeline: RedactionPipeline,
    *,
    seed: int = DEFAULT_SEED,
    n: int = DEFAULT_N,
    docs: Sequence[LDoc] | None = None,
    split: Split = "heldout",
) -> Qualification:
    """Measure the pipeline on the held-out split. The result is data; whether it qualifies is
    decided by `Qualification.meets(gate)`, which refuses any split but held-out. `docs` and
    `split` are for a deployment's own labelled sample; the corpus hash is recorded so a reader
    can tell which corpus was used."""
    held = list(docs) if docs is not None else build_corpus(seed, n, split)
    m = measure(pipeline.name, pipeline.spans, held, split)
    return m.qualification(pipeline, held, seed)


# ---- registry of the pipelines this module reports --------------------------------------------
def build_pipelines(
    ner_models: Sequence[str] = (), presidio: Sequence[str] = ()
) -> dict[str, RedactionPipeline]:
    pat, strict, script, caps = (
        PatternRedactor(), PatternRedactor(strict=True), ScriptRedactor(), CapsWordRedactor()
    )  # fmt: skip
    out: dict[str, RedactionPipeline] = {
        "patterns": RedactionPipeline([pat]),
        "patterns-strict": RedactionPipeline([strict]),
        "script": RedactionPipeline([script]),
        "caps-words": RedactionPipeline([caps]),
        "patterns+script": RedactionPipeline([pat, script]),
        "patterns-strict+script": RedactionPipeline([strict, script]),
        "patterns+script+caps": RedactionPipeline([pat, script, caps]),
    }
    if ner_models or presidio:
        from .redact_ner import NerRedactor

        for model in ner_models:
            ner = NerRedactor(model)
            out[ner.name] = RedactionPipeline([ner])
            out[f"patterns+script+{ner.name}"] = RedactionPipeline([pat, script, ner])
            out[f"patterns-strict+script+{ner.name}"] = RedactionPipeline([strict, script, ner])
            out[f"patterns+script+caps+{ner.name}"] = RedactionPipeline([pat, script, caps, ner])
            org = NerRedactor(model, entities=("PERSON", "ORG"))
            out[org.name] = RedactionPipeline([org])
            out[f"patterns+script+caps+{org.name}"] = RedactionPipeline([pat, script, caps, org])
        for model in presidio:
            pr = NerRedactor(model, engine="presidio")
            out[pr.name] = RedactionPipeline([pr])
            out[f"patterns+script+{pr.name}"] = RedactionPipeline([pat, script, pr])
    return out


def _line(label: str, t: dict[str, Any]) -> str:
    return f"{label:34s} {t['hits']:5d}/{t['total']:5d}  {t['rate']:.3f}  [{t['ci95'][0]:.3f}, {t['ci95'][1]:.3f}]"


def render(summaries: list[dict[str, Any]]) -> str:
    out: list[str] = []
    for s in summaries:
        out.append(f"\n== {s['name']}  ({s['split']}, {s['docs']} docs)")
        rec = s["recall"]
        for k in (
            "NAME",
            "ADDRESS",
            "PHONE",
            "EMAIL",
            "IBAN",
            "CARD",
            "NATIONAL_ID",
            "DOB",
            "POSTCODE",
            "IP",
            "ACCOUNT_FRAGMENT",
            "ALL",
        ):
            if k in rec:
                out.append("  recall " + _line(k, rec[k]))
        lo, hi = s["name_recall_doc_bootstrap_ci95"]
        out.append(f"  name recall, document bootstrap 95% interval [{lo:.3f}, {hi:.3f}]")
        for k, t in rec.items():
            if k.startswith("NAME:pool="):
                out.append("    " + _line(k, t))
        for k, t in rec.items():
            if k.startswith("NAME:style="):
                out.append("    " + _line(k, t))
        p = s["precision"].get("ALL")
        if p:
            out.append("  precision (spans touching labelled personal data) " + _line("ALL", p))
        out.append(
            "  words not in any labelled span that were redacted "
            + _line("words", s["collateral_words"])
        )
        for k, t in s["over_redaction"].items():
            out.append("  over-redaction " + _line(k, t))
        for k, t in s["residual_leak"].items():
            out.append("  residual leak  " + _line(k, t))
        lat = s["latency_ms"]
        out.append(f"  latency per document: median {lat['median']} ms, p95 {lat['p95']} ms")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED)
    ap.add_argument("--n", type=int, default=DEFAULT_N, help="documents per split")
    ap.add_argument("--ner", action="append", default=[], help="spaCy model to evaluate")
    ap.add_argument("--presidio", action="append", default=[], help="spaCy model through Presidio")
    ap.add_argument("--only", action="append", default=[], help="pipeline names to report")
    ap.add_argument("--splits", default="dev,heldout")
    ap.add_argument("--json", action="store_true")
    ap.add_argument(
        "--qualify", metavar="OUT", help="write the held-out qualification of --pipeline"
    )
    ap.add_argument("--pipeline", default="patterns+script")
    a = ap.parse_args()
    pipes = build_pipelines(a.ner, a.presidio)
    if a.qualify:
        q = qualify(pipes[a.pipeline], seed=a.seed, n=a.n)
        q.save(a.qualify)
        point, lo, hi, n = q.rate("NAME")
        print(
            f"{a.pipeline}: NAME recall {point:.3f} [{lo:.3f}, {hi:.3f}] over {n} spans -> {a.qualify}"
        )
        return
    todo = {k: v for k, v in pipes.items() if not a.only or k in a.only}
    summaries: list[dict[str, Any]] = []
    for split in a.splits.split(","):  # "dev" or "heldout"
        docs = build_corpus(a.seed, a.n, split)
        with tempfile.TemporaryDirectory() as t:
            for name, pipe in todo.items():
                summaries.append(evaluate(name, pipe, docs, split, Path(t)).summary())
    if a.json:
        print(json.dumps(summaries, indent=1, ensure_ascii=False))
    else:
        print(render(summaries))


if __name__ == "__main__":
    main()

_ = (Redactor, RedactorError)
