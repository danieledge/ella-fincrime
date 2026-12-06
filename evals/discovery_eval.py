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
    uv run python evals/discovery_eval.py --real     # also run on real OpenSearch and SQL Server

`--real` renders the same generator's variants on real servers in docker (ELLA_IT_REUSE=1 attaches
to ella-it-os and ella-it-mssql if they are running) and scores them with the same code. What
changes against the in-process run is the source, not the generator: aliases, index generations,
nested documents, a denormalised customer copy (OpenSearch); a view, a synonym, other schemas and
typed columns (SQL Server). The numbers are therefore still on synthetic data whose name pools
were written alongside the synonym lists, and the two runs differ in more than the backend.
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
    COPY_STYLES,
    Variant,
    add_customer_copy,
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
    # every proposal of the primary pass, whatever entity the object was given: a field of an
    # object that was taken for the wrong entity is scored like any other, and is wrong
    return [p for p in res.proposals if "@" not in p.key]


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
                    "adv": v.adversarial.get((p.object, p.source_field.rsplit(".", 1)[-1]), ""),
                    "obj_field": f"{p.object}.{p.source_field}",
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


def show_traps(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The adversarial rows by kind of trap: how many fields, how many were mapped to something
    other than the truth, and how many of those a bulk accept would have taken."""
    out: dict[str, Any] = {}
    for cat in ("look-alike", "constant", "mixed", "decoy"):
        sub = [r for r in rows if r["adv"] == cat]
        wrong = [r for r in sub if r["target"] and not r["top1"]]
        out[cat] = {
            "fields": len(sub),
            "wrong_mappings": len(wrong),
            "wrong_unflagged": sum(not r["needs_you"] for r in wrong),
            "false_auto_accept": sum(r["eligible"] and not r["top1"] for r in sub),
            "bulk_eligible": sum(r["eligible"] for r in sub),
            "top1": sum(r["top1"] for r in sub),
        }
        o = out[cat]
        print(
            f"      trap {cat:10s} fields {o['fields']:3d}  top-1 {o['top1']:3d}  wrong {o['wrong_mappings']:3d}"
            f"  wrong and unflagged {o['wrong_unflagged']:3d}  false auto-accept {o['false_auto_accept']} of {o['bulk_eligible']}"
        )
    return out


def build(
    world: Any, seeds: range, split: str, kinds: tuple[str, ...], *,
    adversarial: bool = False, denormalised: bool = False,
) -> list[Variant]:  # fmt: skip
    """`denormalised` copies the customer into every search transaction, in the shape the seed
    picks (testing.COPY_STYLES). `adversarial` adds the traps of testing._adversarial."""
    out = []
    for s in seeds:
        for k in kinds:
            profile = PROFILES[s % 3]
            v = make_variant(
                world, s, k, split, profile,  # type: ignore[arg-type]
                multi_currency=s % 4 == 3, adversarial=adversarial,
            )  # fmt: skip
            if denormalised and k == "search":
                add_customer_copy(v, COPY_STYLES[s % 3])  # type: ignore[arg-type]
            out.append(v)
    return out


def measure(variants: list[Variant], tmp: Path) -> list[tuple[Variant, RunResult]]:
    return [(v, run_variant(v, tmp)) for v in variants]


def _real_runs(world: Any, dev: int, held: int) -> dict[str, list[tuple[Variant, RunResult]]]:
    """The generator's variants on real servers: {backend: [(variant, result)]}.

    `opensearch` and `sql server` are the runs the first real-server evaluation made (customer
    copy in the `ref` shape, no traps), so their numbers compare with it. The two runs after them
    use the held-out seeds only, with the three copy shapes (OpenSearch) and the adversarial
    traps on both servers."""
    import os

    from ella_connector_sdk import EnvFileSecretResolver
    from ella_connector_search_index import create_connector as os_connector
    from ella_connector_sql_server import create_connector as ms_connector
    from ella_discovery.realsources import MssqlServer, OpenSearchServer, docker_available
    from ella_discovery.realworld import DB, mssql_dataset_config, shape_mssql, shape_opensearch

    if not docker_available():
        print("docker is not available; skipping the real-backend evaluation")
        return {}
    reuse = os.environ.get("ELLA_IT_REUSE") == "1"
    plan = [(s, "dev") for s in range(100, 100 + dev)] + [
        (s, "held") for s in range(500, 500 + held)
    ]
    held_plan = [(s, sp) for s, sp in plan if sp == "held"]
    out: dict[str, list[tuple[Variant, RunResult]]] = {
        "opensearch": [], "sql server": [], "opensearch, copy shapes and traps": [],
        "sql server, traps": [],
    }  # fmt: skip

    def os_pass(osrv: Any, label: str, seeds: list[tuple[int, str]], **kw: Any) -> None:
        for seed, split in seeds:
            extra = dict(kw)
            if kw.get("adversarial"):
                extra["copy_style"] = COPY_STYLES[seed % 3]
            sh = shape_opensearch(
                world, seed, split=split, profile=PROFILES[seed % 3], explicit_minor=False,  # type: ignore[arg-type]
                multi_currency=seed % 4 == 3, **extra,
            )  # fmt: skip
            osrv.admin.delete("/*,-.*,-security-*")
            sh.load(osrv)
            role = {
                "cluster_permissions": ["cluster_composite_ops_ro", "cluster:monitor/main"],
                "index_permissions": [{
                    "index_patterns": sh.index_scope,
                    "allowed_actions": ["read", "indices:admin/mappings/get", "indices:admin/get",
                                        "indices:admin/aliases/get", "indices:monitor/stats"],
                }],
            }  # fmt: skip
            acct = osrv.make_account("ella_ro", "ella_reader", role)
            conn = os_connector(
                {"base_url": osrv.url, "indices": sh.index_scope, "verify_tls": False,
                 "allow_loopback": True, "role_definitions": {"ella_reader": role},
                 "auth": {"mode": "basic", "username": acct.user, "password_ref": "env://EVAL_PW"}},
                audit=MemoryAudit(), resolver=EnvFileSecretResolver({"EVAL_PW": acct.password}),
            )  # fmt: skip
            res = run_pipeline(
                PipelineInput(
                    conn,
                    f"os-{seed}",
                    ScopeSpec(datasets=sh.scope, kinds=sh.kinds, as_of="2026-06-30"),
                )
            )
            conn.dispose()
            out[label].append((sh.variant, res))

    def ms_pass(msrv: Any, label: str, seeds: list[tuple[int, str]], **kw: Any) -> None:
        for seed, split in seeds:
            msrv.attach(DB)  # drops the database and the eval login of the last variant
            sh = shape_mssql(
                world, seed, split=split, profile=PROFILES[seed % 3], explicit_minor=False,  # type: ignore[arg-type]
                multi_currency=seed % 4 == 3, **kw,
            )  # fmt: skip
            sh.load(msrv)
            cfg = mssql_dataset_config(sh)
            grants = [
                f"GRANT SELECT ON OBJECT::{d['schema']}.{d['table']} TO [ella_ro]"
                for d in cfg.values()
            ]
            acct_name = next(n for n in cfg if sh.kinds.get(n) == "synonym")
            grants.append(f"GRANT SELECT ON OBJECT::ledger.{acct_name}_t TO [ella_ro]")
            pw = msrv.make_login(DB, "ella_ro", grants)
            conn = ms_connector(
                {"host": "127.0.0.1", "port": msrv.port, "database": DB, "username": "ella_ro",
                 "password_ref": "env://EVAL_PW", "allow_plaintext": True, "datasets": cfg},
                audit=MemoryAudit(), resolver=EnvFileSecretResolver({"EVAL_PW": pw}),
            )  # fmt: skip
            res = run_pipeline(
                PipelineInput(
                    conn,
                    f"ms-{seed}",
                    ScopeSpec(datasets=sh.scope, kinds=sh.kinds, as_of="2026-06-30"),
                )
            )
            conn.dispose()
            out[label].append((sh.variant, res))

    osrv = OpenSearchServer()
    if not (reuse and osrv.attach()):
        osrv.start()
    try:
        os_pass(osrv, "opensearch", plan)
        os_pass(osrv, "opensearch, copy shapes and traps", held_plan, adversarial=True)
    finally:
        if not reuse:
            osrv.stop()

    msrv = MssqlServer()
    if not (reuse and msrv.attach(DB)):
        msrv.start()
    try:
        ms_pass(msrv, "sql server", plan)
        ms_pass(msrv, "sql server, traps", held_plan, adversarial=True)
    finally:
        if not reuse:
            msrv.stop()
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dev", type=int, default=12, help="dev seeds")
    ap.add_argument("--held", type=int, default=12, help="held-out seeds")
    ap.add_argument("--fit", action="store_true", help="refit calibration on dev and save it")
    ap.add_argument("--json", type=Path, help="also write the numbers here")
    ap.add_argument(
        "--real", action="store_true", help="also run on real OpenSearch and SQL Server"
    )
    ap.add_argument("--real-dev", type=int, default=6, help="dev seeds on the real servers")
    ap.add_argument("--real-held", type=int, default=6, help="held-out seeds on the real servers")
    a = ap.parse_args(argv)
    t0 = time.time()
    tmp = Path(tempfile.mkdtemp(prefix="discovery-eval-"))
    world = read_world(generate(tmp / "world", seed=7).warehouse)
    kinds = ("sql", "search")
    dev_v = build(world, range(100, 100 + a.dev), "dev", kinds)
    held_v = build(world, range(500, 500 + a.held), "held", kinds)
    # the extra sets: a customer copied into every search transaction, and the adversarial traps
    extra: dict[str, tuple[list[Variant], list[Variant]]] = {
        "denormalised search": (
            build(world, range(100, 100 + a.dev), "dev", ("search",), denormalised=True),
            build(world, range(500, 500 + a.held), "held", ("search",), denormalised=True),
        ),
        "adversarial": (
            build(world, range(100, 100 + a.dev), "dev", kinds, adversarial=True),
            build(world, range(500, 500 + a.held), "held", kinds, adversarial=True),
        ),
    }
    if a.fit:
        fit_v = [*dev_v, *(v for d, _ in extra.values() for v in d)]
        first = collect(measure(fit_v, tmp))["rows"]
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
    res["extra"] = {}
    for name, (d_v, h_v) in extra.items():
        for split, vs in (("dev", d_v), ("held-out", h_v)):
            rows = collect(measure(vs, tmp))["rows"]
            res["extra"][f"{name}, {split}"] = summarise(rows)
            show(f"{name.upper()}, {split} ({len(vs)} variants)", res["extra"][f"{name}, {split}"])
            if name == "adversarial":
                cats = show_traps(rows)
                res["extra"][f"{name}, {split}"]["traps"] = cats
    print(
        f"\nentity-type inference: dev {pct(*dev['entity_accuracy'])}, held-out {pct(*held['entity_accuracy'])}"
    )
    kinds_c = Counter(r["profile"] for r in held["rows"])
    print(f"held-out fields by profile: {dict(kinds_c)}; {time.time() - t0:.0f}s")
    if a.real:
        real = _real_runs(world, a.real_dev, a.real_held)
        # the in-process control: the same seeds, same generator, no real server
        ctl_dev = collect(measure(build(world, range(100, 100 + a.real_dev), "dev", kinds), tmp))[
            "rows"
        ]
        ctl_held = collect(
            measure(build(world, range(500, 500 + a.real_held), "held", kinds), tmp)
        )["rows"]
        res["real"] = {}
        for backend, pairs in real.items():
            rows = collect(pairs)["rows"]
            held_rows = [r for r in rows if r["split"] == "held"]
            res["real"][backend] = {"all": summarise(rows), "held": summarise(held_rows)}
            show(
                f"REAL {backend.upper()}, held-out names ({len(pairs)} variants in total)",
                res["real"][backend]["held"],
            )
            if "traps" in backend:
                res["real"][backend]["held"]["traps"] = show_traps(held_rows)
                continue
            show(
                f"REAL {backend.upper()}, dev and held-out names together",
                res["real"][backend]["all"],
            )
        same = {"opensearch": "search", "sql server": "sql"}
        for backend, kind in same.items():
            sub = [r for r in ctl_held if r["kind"] == kind]
            res["real"][backend + " in-process control, held-out"] = summarise(sub)
            show(
                f"CONTROL in-process {kind}, the same held-out seeds",
                res["real"][backend + " in-process control, held-out"],
            )
        del ctl_dev
    if a.json:
        a.json.write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
