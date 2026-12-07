"""Local testing: run the exploration loop with a real model through the Claude CLI adapter.

Synthetic data only, under obfuscated names. The vault, the outbound scan and every other
control stay on. The adapter bills the signed-in subscription, never an API key, and is off
unless ELLA_DEV_CLAUDE_CLI=1 is set. Transcripts go to logs/ (git-ignored). A handful of runs
is a smoke test, not an evaluation.

    ELLA_DEV_CLAUDE_CLI=1 python -m evals.explore_real_run [runs] [first-seed]
"""

from __future__ import annotations

import json
import logging
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from ella_explore import ExploreConfig, ExploreLoop, RunStore, replay_queries
from ella_explore.config import Budgets
from ella_explore.dev.claude_cli import ClaudeCliChatModel
from ella_explore.testing import make_env, strong_sandbox
from ella_synth import generate

TASK = (
    "Nobody has described this database to me. Work out what it holds and how the tables relate, "
    "then tell me which customers or accounts look unusual for a financial-crime reviewer, and why. "
    "Cite what you used."
)
OUT = Path(__file__).resolve().parent.parent / "logs" / "explore-real"


def main() -> int:
    logging.getLogger("sqlglot").setLevel(logging.ERROR)
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    first = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    OUT.mkdir(parents=True, exist_ok=True)
    summary: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        world = generate(tmp / "world", seed=7)
        for i in range(n):
            d = tmp / f"run{i}"
            env = make_env(d, world, seed=first + i, runner=strong_sandbox())
            env.vault.register("NAME", env.names)
            model = ClaudeCliChatModel()
            store = RunStore(d / "runs")
            cfg = ExploreConfig(
                budgets=Budgets(
                    max_turns=16,
                    max_tool_calls=40,
                    max_queries=30,
                    max_tokens=700_000,
                    max_seconds=900,
                )
            )
            events: list[dict[str, Any]] = []
            loop = ExploreLoop(
                model=model,
                shared=env.shared,
                entitlements=env.entitlements(),
                config=cfg,
                store=store,
                emit=lambda k, e: events.append(e),
            )
            t0 = time.monotonic()
            res = loop.run(TASK)
            took = time.monotonic() - t0
            rec = store.load(res.run_id)
            replay = replay_queries(rec, env.shared.sources)
            blob = json.dumps({"record": rec.to_dict(), "events": events}, default=str)
            leaks = [c for c in env.canaries if c in blob]
            by_tool: dict[str, int] = {}
            for s in rec.steps:
                by_tool[s.tool] = by_tool.get(s.tool, 0) + 1
            row = {
                "run": i + 1, "seed": first + i, "status": res.status, "detail": res.detail,
                "tool_calls": len(rec.steps), "by_tool": by_tool,
                "errors": sum(1 for s in rec.steps if s.status in ("error", "refused")),
                "refusal_codes": sorted({s.code for s in rec.steps if s.status != "ok" and s.code}),
                "findings": len(rec.findings), "queries": len(rec.queries),
                "replay_same": sum(1 for r in replay if r.same_content), "replay_total": len(replay),
                "leaks": leaks, "injection_flags": sum(1 for s in rec.steps if s.flags),
                "cli_calls": model.calls, "seconds": round(took, 1),
            }  # fmt: skip
            summary.append(row)
            (OUT / f"run-{i + 1}.json").write_text(
                json.dumps(
                    {
                        "summary": row,
                        "answer": res.answer,
                        "record": rec.to_dict(),
                        "events": events,
                    },
                    indent=1,
                    default=str,
                )
            )
            print(json.dumps(row))
    (OUT / "summary.json").write_text(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
