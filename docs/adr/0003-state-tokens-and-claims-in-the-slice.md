# 0003. Graph state, placeholder tokenisation and claim rules in the slice

Status: accepted, 2026-12-06

## Context

docs/agent-graphs.md says graph state holds no raw identifiers, that `langchain-core` is used
for interfaces, and that inference claims cite premises rather than evidence. The privacy
document puts tokenisation in a gateway with a vault service. The slice needs a working version
of each without building that service.

## Decision

- State is a plain `TypedDict`. `langchain-core` is not imported anywhere; LangGraph brings it in
  as a dependency and nothing here uses it. A test fails on any `langchain*` import and on any
  `langgraph` import outside `ella-orchestration`, and limits that package to
  `langgraph.graph` and `langgraph.runtime`.
- Per-run dependencies (tool runtime, model port, audit sink, token vault) travel as LangGraph
  runtime context, so they are never checkpointed.
- State holds surrogate keys (`customer_id`, `account_id`, window dates) because the next tool
  call needs them. It holds no names and no alert narrative. The design says no raw
  identifiers; these keys are the exception, and the model never sees them.
- Tokenisation is a known-value scrub. Values of classified fields (names, ids) are registered
  in a fixed order, so token numbers repeat on every run, and every string bound for the model is
  scrubbed of all registered values. A pattern backstop rejects id-shaped strings that were never
  registered. Any hit raises `LeakError` before the model is called. This is a stand-in for the
  gateway and is not a privacy control by itself: free text with an unregistered name passes.
- Every claim, including an inference claim, must carry evidence ids. An inference claim also
  lists premises and passes only if all of them passed. This is stricter than the design and
  makes "100% of claims carry evidence ids" checkable without exceptions.
- The citation checker implements stages A and B only (structure, tokens, numbers against
  deterministic indicator metrics). Stage C, the verifier model, is not built.
