# 0160. Exploration is a plain bounded loop over generic read-only tools

Status: proposed, 2026-12-07

## Context

The ask path turns a question into a typed query spec, which a planner checks against a semantic model
and approved concepts. That is the right way to produce a governed answer. It cannot be the way ELLA
meets a source nobody has modelled: there is no semantic model, no concepts and no field list to plan
against. The owner's requirement (ADR 0150) is that a user can point ELLA at such a source and say
"figure this out", and the model's general ability is used.

## Decision

1. Exploration is a separate loop in `packages/ella-explore`: a model turn, its tool calls, the wrapped
   results, repeat. It is a plain function over `ChatModelPort`, not a LangGraph graph. The loop has no
   branching that a graph would show, and keeping LangGraph out lets the package be used and tested
   without it.
2. The model gets a few generic tools: list, describe, run a read-only statement, run code, keep notes
   and a plan, spawn bounded subtasks, emit a view, record a finding. Statements are SQL or a search
   body written by the model. The closed query IR is not in the way.
3. Whatever the model writes passes the existing validators and connectors before it reaches a source.
   No new path to a source exists. The tools return handles from the existing handle store, so views,
   the citation checks and the evidence ledger work on exploratory results as they do on governed ones.
4. Identifying columns are found from sampled values and tokenised, not chosen from column names, because
   unmodelled sources have obscure names. The default for an unclassifiable column is to tokenise it.
5. The loop is bounded by budgets for turns, tool calls, queries, rows, bytes, tokens, seconds, cost, code
   runs and subtasks, enforced in code.

## Consequences

- Exploration works on a schema nobody has seen, as tested on an obfuscated synthetic database whose
  table and column names are meaningless.
- The model can be wrong about what a column means. The scratchpad records the assumptions, and every
  output is labelled exploratory (ADR 0163).
- Some governed protections become less specific. A single check cannot know what a column "is" without
  the sample, so the masking rests on sampling quality. A small or unlucky sample can misclassify a
  column; the strict default limits the damage and the outbound scan is the second net.
- A new source kind needs an `ExploreSource`. Two exist: SQLite and the search connector.
