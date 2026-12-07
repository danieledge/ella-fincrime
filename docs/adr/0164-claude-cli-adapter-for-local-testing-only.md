# 0164. A Claude CLI adapter for local testing, off by default

Status: proposed, 2026-12-07

## Context

Scripted models show that the plumbing and the controls work. They say nothing about how a real model
behaves on an unfamiliar schema. A developer should be able to watch that without an API key or a
provider contract, on synthetic data.

## Decision

1. `ella_explore.dev.claude_cli.ClaudeCliChatModel` implements `ChatModelPort` by calling `claude -p`. The
   child environment has every `ANTHROPIC_*` variable removed so a call cannot bill an API account. The
   command runs from an empty temporary directory with the CLI's own tools off, no slash commands, no MCP
   servers, no setting sources and no saved session.
2. The adapter is off unless `enabled=True` or `ELLA_DEV_CLAUDE_CLI=1`. It is not registered as a provider,
   not in the router and has no budget or cost accounting; the loop's own token and turn budgets still
   apply.
3. It sends only what the loop passes it. The loop scans every outgoing message first, and that scan
   stays on.
4. `evals/explore_real_run.py` drives it on synthetic data. Transcripts are written under `logs/`, which
   is git-ignored.

## Consequences

- Runs are slow and one-shot: the conversation is resent each turn. That is acceptable for a handful of
  runs and is not a design for use.
- A handful of runs is a smoke test. It is reported as that.
- Nothing here changes what a deployment does. A deployment uses an ella-llm provider.
