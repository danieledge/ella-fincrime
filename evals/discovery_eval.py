"""Self-discovery evaluation on synthetic sources with renamed and obfuscated fields.

For each variant (a SQL database and an OpenSearch-style fake, with different naming schemes)
discovery runs with no model, and every field's proposal is compared with the truth kept by
the generator. Reported, per split and in total:

  * mapping top-1 and top-3 accuracy on fields that have a canonical target;
  * how many fields with no canonical target were wrongly mapped;
  * calibration: expected calibration error and a reliability table of confidence against
    observed accuracy;
  * the share of wrong mappings that carry the "needs you" flag;
  * the false auto-accept rate: of the mappings a bulk accept would take (not critical, not
    flagged, validated, confidence at or above the floor), how many are wrong.

Calibration is fitted on `dev` variants (`--fit`) and measured on `held` variants, whose
field names share nothing with the dev ones. The name pools were written by the same person
as the synonym lists, so the numbers are optimistic about real schemas; the `hard` profile,
where about a third of the names are positional (f01, f02), shows how far the values alone get.

    uv run python evals/discovery_eval.py            # measure with the committed calibration
    uv run python evals/discovery_eval.py --fit      # refit on dev, then measure
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Any

from ella_discovery import calibration
from ella_discovery.canonical import BY_ID, is_critical
from ella_discovery.model import FieldProposal, RunResult, ScopeSpec
from ella_discovery.pipeline import PipelineInput, run_pipeline
from ella_discovery.testing import (
    Variant,
    make_variant,
    read_world,
    search_connector,
    sql_connector,
    write_sqlite,
)
from ella_domain import MemoryAudit
from ella_synth import generate

PROFILES = ("clean", "mixed", "hard")
BULK_FLOOR = 0.9
BINS = ((0.0, 0.5), (0.5, 0.7), (0.7, 0.85), (0.85, 0.95), (0.95, 1.01))


def run_variant(v: Variant, tmp: Path) -> RunResult:
    audit = MemoryAudit()
    if v.kind == "sql":
        path = tmp / f"v-{v.split}-{v.seed}-{v.profile}.sqlite"
        path.unlink(missing_ok=True)
        write_sqlite(v, path)
        conn = sql_connector(v, audit)
    else:
        conn, _ = search_connector(v, audit, attest_read_only=True)
    return run_pipeline(
        PipelineInput(conn, f"{v.kind}-{v.seed}", ScopeSpec(datasets=v.scope, as_of="2026-06-30"))
    )


def primary(v: Variant, res: RunResult) -> list[FieldProposal]:
    return [p for p in res.proposals if p.entity == v.entity_of[p.object] and "@" not in p.key]


def collect(variants: list[tuple[Variant, RunResult]]) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    ent_ok = ent_n = 0
    for v, res in variants:
        for e in res.entities:
            ent_n += 1
            ent_ok += e.entity == v.entity_of[e.object]
        for p in primary(v, res):
            truth = v.truth[p.object].get(p.source_field)
            top3 = ([p.target] if p.target else []) + [a.target for a in p.alternatives if a.target]
            eligible = bool(
                p.target
                and not p.critical
                and not p.needs_you
                and p.confidence >= BULK_FLOOR
                and (p.validation is None or p.validation.ok)
            )
            rows.append(
                {
                    "kind": v.kind,
                    "profile": v.profile,
                    "split": v.split,
                    "hard": (p.object, p.source_field) in v.hard_fields,
                    "truth": truth,
                    "target": p.target,
                    "conf": p.confidence,
                    "raw": p.raw_score,
                    "needs_you": p.needs_you,
                    "top1": p.target == truth,
                    "top3": truth in top3[:3] if truth else p.target is None,
                    "eligible": eligible,
                    "critical": bool(truth and is_critical(BY_ID[truth])),
                }
            )
    return {"rows": rows, "entity_accuracy": [ent_ok, ent_n]}


def pct(a: int, b: int) -> str:
    return f"{100 * a / b:.1f}% ({a}/{b})" if b else "n/a"


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    mappable = [r for r in rows if r["truth"]]
    none = [r for r in rows if not r["truth"]]
    mapped = [r for r in rows if r["target"]]
    wrong = [r for r in mapped if not r["top1"]]
    elig = [r for r in rows if r["eligible"]]
    out: dict[str, Any] = {
        "fields": len(rows),
        "mappable": len(mappable),
        "top1": [sum(r["top1"] for r in mappable), len(mappable)],
        "top3": [sum(r["top3"] for r in mappable), len(mappable)],
        "unmapped_correct": [sum(r["target"] is None for r in none), len(none)],
        "wrong_mappings": len(wrong),
        "wrong_flagged": [sum(r["needs_you"] for r in wrong), len(wrong)],
        "missed_flagged": [
            sum(r["needs_you"] for r in mappable if r["target"] is None),
            sum(r["target"] is None for r in mappable),
        ],
        "bulk_eligible": len(elig),
        "false_auto_accept": [sum(not r["top1"] for r in elig), len(elig)],
        "flagged_share": [sum(r["needs_you"] for r in rows), len(rows)],
    }
    # calibration over mapped proposals
    n = len(mapped)
    ece = 0.0
    table = []
    for lo, hi in BINS:
        b = [r for r in mapped if lo <= r["conf"] < hi]
        if not b:
            continue
        acc = sum(r["top1"] for r in b) / len(b)
        mean = sum(r["conf"] for r in b) / len(b)
        ece += len(b) / n * abs(acc - mean)
        table.append(
            {
                "bin": f"{lo:.2f}-{min(hi, 1):.2f}",
                "n": len(b),
                "mean_confidence": round(mean, 3),
                "observed": round(acc, 3),
            }
        )
    out["ece"] = round(ece, 4) if n else None
    out["brier"] = round(sum((r["conf"] - r["top1"]) ** 2 for r in mapped) / n, 4) if n else None
    out["reliability"] = table
    return out


def show(title: str, s: dict[str, Any]) -> None:
    print(f"\n{title}")
    print(f"  fields {s['fields']}, with a canonical target {s['mappable']}")
    print(f"  top-1 accuracy        {pct(*s['top1'])}")
    print(f"  top-3 accuracy        {pct(*s['top3'])}")
    print(f"  no-target left alone  {pct(*s['unmapped_correct'])}")
    print(f"  wrong mappings flagged needs-you  {pct(*s['wrong_flagged'])}")
    print(f"  missed fields flagged needs-you   {pct(*s['missed_flagged'])}")
    print(
        f"  false auto-accept     {pct(*s['false_auto_accept'])} of {s['bulk_eligible']} bulk-eligible"
    )
    print(f"  review burden         {pct(*s['flagged_share'])} of fields flagged")
    print(f"  calibration           ECE {s['ece']}, Brier {s['brier']}")
    for t in s["reliability"]:
        print(
            f"      confidence {t['bin']}: n={t['n']:3d} mean {t['mean_confidence']:.3f} observed {t['observed']:.3f}"
        )


def build(world: Any, seeds: range, split: str, kinds: tuple[str, ...]) -> list[Variant]:
    out = []
    for s in seeds:
        for k in kinds:
            profile = PROFILES[s % 3]
            out.append(make_variant(world, s, k, split, profile, multi_currency=s % 4 == 3))  # type: ignore[arg-type]
    return out


def measure(variants: list[Variant], tmp: Path) -> list[tuple[Variant, RunResult]]:
    return [(v, run_variant(v, tmp)) for v in variants]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dev", type=int, default=12, help="dev seeds")
    ap.add_argument("--held", type=int, default=12, help="held-out seeds")
    ap.add_argument("--fit", action="store_true", help="refit calibration on dev and save it")
    ap.add_argument("--json", type=Path, help="also write the numbers here")
    a = ap.parse_args(argv)
    t0 = time.time()
    tmp = Path(tempfile.mkdtemp(prefix="discovery-eval-"))
    world = read_world(generate(tmp / "world", seed=7).warehouse)
    kinds = ("sql", "search")
    dev_v = build(world, range(100, 100 + a.dev), "dev", kinds)
    held_v = build(world, range(500, 500 + a.held), "held", kinds)
    if a.fit:
        first = collect(measure(dev_v, tmp))["rows"]
        samples = [(r["raw"], bool(r["top1"])) for r in first if r["target"]]
        knots = calibration.fit_knots(samples)
        calibration.save_knots(knots)
        print(f"fitted calibration on {len(samples)} dev proposals: {knots}")
    dev = collect(measure(dev_v, tmp))
    held = collect(measure(held_v, tmp))
    res: dict[str, Any] = {
        "calibration_knots": [list(k) for k in calibration.load_knots()],
        "dev": summarise(dev["rows"]),
        "held": summarise(held["rows"]),
        "entity_accuracy": {"dev": dev["entity_accuracy"], "held": held["entity_accuracy"]},
    }
    show("DEV variants (calibration fitted here, so these are in-sample)", res["dev"])
    show("HELD-OUT variants (names share nothing with dev)", res["held"])
    for label, pick in (
        ("held-out, hard profile only", lambda r: r["profile"] == "hard"),
        ("held-out, positional field names only", lambda r: r["hard"]),
        ("held-out, SQL source", lambda r: r["kind"] == "sql"),
        ("held-out, OpenSearch-style source", lambda r: r["kind"] == "search"),
    ):
        sub = [r for r in held["rows"] if pick(r)]
        res[label] = summarise(sub)
        show(label, res[label])
    print(
        f"\nentity-type inference: dev {pct(*dev['entity_accuracy'])}, held-out {pct(*held['entity_accuracy'])}"
    )
    kinds_c = Counter(r["profile"] for r in held["rows"])
    print(f"held-out fields by profile: {dict(kinds_c)}; {time.time() - t0:.0f}s")
    if a.json:
        a.json.write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
