"""Run the admission suites against a configured deployment and store the signed report.

    python -m ella_llm.admission --config llm.toml --deployment reasoner \\
        --store ./data/admission --run-by alice [--quick] [--repeats 3]

The signing key comes from the secret reference in ELLA_ADMISSION_KEY_REF (default
env://ELLA_ADMISSION_KEY). The provider key comes from the reference in the config. Neither
is ever printed. The report is stored but the deployment is NOT enabled: a named approver
signs it off (`AdmissionRegistry.approve`) and then `enable` is called.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from ..budget import Budget
from ..gateway import build_model, load_config
from .harness import HarnessConfig, run_admission
from .registry import AdmissionRegistry


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ella_llm.admission")
    ap.add_argument("--config", required=True)
    ap.add_argument("--deployment", required=True)
    ap.add_argument("--store", required=True)
    ap.add_argument("--run-by", required=True)
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--repeats", type=int, default=3)
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    model, dep = build_model(cfg, a.deployment)
    store = Path(a.store)
    store.mkdir(parents=True, exist_ok=True)
    budget = Budget(store / "budget.sqlite", cfg.budget) if cfg.budget else None
    d = cfg.deployments[a.deployment]
    body = run_admission(
        model,
        HarnessConfig(deployment=dep, repeats=a.repeats, profile="quick" if a.quick else "full",
                      run_by=a.run_by, budget=budget, pricing=d.pricing),
    )  # fmt: skip
    reg = AdmissionRegistry.from_ref(
        store / "admission.sqlite",
        os.environ.get("ELLA_ADMISSION_KEY_REF", "env://ELLA_ADMISSION_KEY"),
    )
    rep = reg.store(body, run_by=a.run_by)
    print(json.dumps({"report_id": rep.report_id, "passed": rep.passed, "usage": body["usage"],
                      "gates": {s: {k: v["ok"] for k, v in x["gates"].items()} for s, x in body["suites"].items()}}, indent=2))  # fmt: skip
    return 0 if rep.passed else 1


if __name__ == "__main__":
    sys.exit(main())
