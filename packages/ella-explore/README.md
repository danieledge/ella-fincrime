# ella-explore

Open exploration for ELLA. A user points the assistant at a database or search index nobody has
modelled and asks it to work out what is there. The model gets a small set of generic read-only
tools and a bounded loop. It does not get a bigger query language, and it does not get to decide
what it may do. Design, threat model and limits are in `docs/exploration.md`; the decisions are
ADRs 0160 to 0177. The SQL it accepts is a short list, in `src/ella_explore/subset.py`.

Every result in this package is exploratory. It cannot feed a recommendation, an indicator, an
export or an evidence pack. A finding can be turned into a concept draft for a person to review.
Nothing here approves anything.

## Tools the model has

| Tool | What it does |
|---|---|
| `list_sources`, `describe` | Objects, row counts, column classes (number, date, category, token, text), value shapes, ranges, category values, masked sample rows, likely joins |
| `run_query` | One read-only statement: SQL for a SQL source, a JSON search body for an index. Stored as a handle; the model sees a masked summary |
| `show_rows` | Masked rows from a handle, a page at a time |
| `run_code` | Python over handles in a sandbox (pandas, numpy, networkx, the standard library). No network, no source access, scratch directory only |
| `scratchpad`, `plan` | Notes and plans the user can read |
| `spawn_subtasks` | Up to three parallel lines of inquiry, one level deep, each with a slice of the budget |
| `emit_view` | A view spec from the existing catalogue that names handles |
| `record_finding` | A finding that cites handles and query ids; figures are checked against the cited results |

Governed mode swaps the free tools for `run_governed_query`, which takes the typed query spec over
approved concepts only.

## Controls that do not depend on the model

Read-only validation before the wire, an accepted-SQL list that refuses every other shape with the rewrite to use, a driver-level read-only connection, a scan-cost estimate,
row and byte caps and a timeout. Per-run budgets for turns, tool calls, queries, rows, bytes,
tokens, seconds and cost. Small-count suppression on the result, with a per-run limit on near-duplicate
statements. A rule for what a statement may do with an identifying column, and a keyed order for results
nobody ordered. Denied columns refused by resolved name and filtered again after the source answers, and a
profile cache keyed by what each caller may read. Vault tokenisation of identifying columns, chosen
from the values and not from column names. An outbound scan over everything sent to the model, which
fails closed. Tool results wrapped and labelled as data. Per-user entitlements. A hash-chained audit
event for every call. A run record that can be replayed.

## Use

```python
from ella_explore import (
    ExploreLoop,
    Entitlements,
    ExploreConfig,
    Shared,
    SqliteExploreSource,
    SchemaCache,
    Sandbox,
)

source = SqliteExploreSource("wh", "/path/to/readonly.sqlite", audit=audit)
shared = Shared({"wh": source}, vault, handles, audit, SchemaCache(), runner=Sandbox())
loop = ExploreLoop(
    model=model,
    shared=shared,
    entitlements=Entitlements("ann"),
    config=ExploreConfig(),
    emit=send_to_sse,
    store=RunStore("runs"),
)
result = loop.run("Work out what this database holds")
```

`model` is anything with the `ChatModelPort` interface from ella-llm. In a deployment that is the
guarded model behind the router and budget. Events passed to `emit` have the shape the ask stream
already uses: `{"event", "seq", "run_id", ...}` with `run_started`, `tool_call`, `tool_result`,
`query`, `finding`, `view`, `scratchpad`, `run_finished`.

## Sandbox

`run_code` needs bubblewrap (`bwrap`) with user namespaces. Without it, `Sandbox()` raises and the
tool is not offered; `Sandbox(allow_weak=True)` gives a plain subprocess with resource limits and an
import guard, for development only. See `docs/exploration.md` for what the sandbox does and does not
isolate. It has no seccomp filter and no cgroup limits.

## Tests and eval

```
uv run pytest packages/ella-explore
python -m evals.explore_eval
```

The model in both is a script, so the completion figure measures plumbing. The attack figures
(read-only escapes, sandbox escapes, leakage, injection) measure the controls.

## Local testing with a real model

`ella_explore.dev.claude_cli.ClaudeCliChatModel` calls `claude -p` with no API key in the child
environment, from an empty directory, with the CLI's own tools off. It is for developers on synthetic
data, is off unless `ELLA_DEV_CLAUDE_CLI=1`, and is not a provider. `python -m evals.explore_real_run`
drives it and writes transcripts to `logs/` (git-ignored).
