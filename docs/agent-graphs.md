# Agent Graphs: LangGraph Design

Status: design for review. Nothing is built. Working product name ELLA (may change); referred to below as "the assistant".
Date of verification of external facts: 2026-12-06.

Conventions used in this document:

- **Fact** = verified against a cited source on the date above.
- **Judgement** = the architect's recommendation.
- `[UNVERIFIED]` = could not be confirmed from a primary source; treat as an assumption to check in the Phase 0 spike.

## Table of contents

1. [Purpose and design principles](#1-purpose-and-design-principles)
2. [Verified LangGraph / LangChain baseline](#2-verified-langgraph--langchain-baseline)
3. [Keeping LangChain thin](#3-keeping-langchain-thin)
4. [Shared state schema](#4-shared-state-schema)
5. [Tool contracts and catalogue](#5-tool-contracts-and-catalogue)
6. [Deterministic guardrail nodes](#6-deterministic-guardrail-nodes)
7. [Graph 1: alert triage and adjudication](#7-graph-1-alert-triage-and-adjudication)
8. [Graph 2: open-ended investigation](#8-graph-2-open-ended-investigation)
9. [Graph 3: indicator discovery and hunting](#9-graph-3-indicator-discovery-and-hunting)
10. [Graph 4: narrative draft](#10-graph-4-narrative-draft)
11. [Human checkpoints and interrupts](#11-human-checkpoints-and-interrupts)
12. [Sub-agent patterns, and when not to use them](#12-sub-agent-patterns-and-when-not-to-use-them)
13. [Retry, fallback and model escalation](#13-retry-fallback-and-model-escalation)
14. [Persistence, retention and replay](#14-persistence-retention-and-replay)
15. [Streaming to the UI and typed view specs](#15-streaming-to-the-ui-and-typed-view-specs)
16. [Prompt architecture](#16-prompt-architecture)
17. [Context engineering for large data](#17-context-engineering-for-large-data)
18. [Cost and latency controls](#18-cost-and-latency-controls)
19. [Confidence and calibration](#19-confidence-and-calibration)
20. [Testing hooks the graphs must expose](#20-testing-hooks-the-graphs-must-expose)
21. [Unverified items and spike list](#21-unverified-items-and-spike-list)

---

## 1. Purpose and design principles

This document specifies the four core agent graphs, their shared state, the guardrail nodes that sit between the language
model and everything else, and how runs are persisted, streamed and replayed. It is the engineering counterpart of
`docs/model-risk-governance.md` (why the controls exist) and `docs/plugin-framework.md` (what a connector may do).

Two further graphs are designed elsewhere and are not repeated here: the discovery graph in
[`self-discovery.md`](self-discovery.md) and the onboarding graph in
[`tm-knowledge-onboarding.md`](tm-knowledge-onboarding.md). Both reuse the shared state conventions, tool contracts and
guardrail nodes (G1 to G9) defined in sections 4 to 6, and run under the same read-only tool gate.

Design principles (all **Judgement**):

1. **Controls live in the graph.** Every safety property that matters (read-only, scope, PII, citation,
   disposition floor, tipping-off) is enforced by a deterministic node or by the tool runtime. A prompt can only ask for good
   behaviour. A node either enforces it or fails the run.
2. **The LLM proposes, deterministic code disposes.** The model plans, selects tools, interprets compact summaries and
   drafts wording. Counting, summing, joining, graph traversal, rule evaluation and threshold tests are done by DuckDB,
   graph algorithms and the indicator-pack evaluator, and the model is given their results.
3. **No claim without evidence.** Every statement in a recommendation or narrative is a typed `Claim` that references
   evidence-ledger IDs. A claim that fails verification is removed, and if it was material the recommendation degrades to
   abstention. Saying "I do not know" is an acceptable output. Guessing is a defect.
4. **Asymmetric caution.** Deterministic rules may only move a recommendation towards more human scrutiny, never towards
   closure. A wrong "escalate" costs analyst time; a wrong "close" is a regulatory failure.
5. **Explicit graphs over autonomous agents.** The triage graph is a mostly fixed pipeline with bounded loops. Free
   tool-calling loops exist only inside small, budgeted specialist sub-graphs. This is what makes the system testable,
   explainable to a model validator, and replayable.
6. **State holds references, not data.** Graph state carries handles, evidence IDs and compact summaries in tokenised
   form. Raw rows live in the per-investigation DuckDB workspace and the object store; raw identifiers live in the PII
   vault. Checkpoints are therefore small and contain no clear-text personal data.
7. **Humans act only inside the assistant's own store.** Every interrupt asks a person to confirm scope, steer, annotate
   or record their own decision as feedback. No interrupt ever results in a write to a source system.

---

## 2. Verified LangGraph / LangChain baseline

### 2.1 Versions

**Fact.** On 2026-12-06 PyPI lists `langgraph` 1.2.25 and `langchain` 1.5.2 (checked with `pip index versions`).
LangGraph 1.0 was a stability release: the graph primitives (state, nodes, edges) and the runtime model were unchanged
from 0.6, and the single listed deprecation was `langgraph.prebuilt.create_react_agent` in favour of
`langchain.agents.create_agent`
([LangGraph v1 release notes](https://docs.langchain.com/oss/python/releases/langgraph-v1),
[migration guide](https://docs.langchain.com/oss/python/migrate/langgraph-v1)).

### 2.2 API facts this design relies on

| Capability | Verified behaviour | Source | Used for |
|---|---|---|---|
| `StateGraph`, `add_node`, `add_edge`, `add_conditional_edges`, `compile()` | Core builder; conditional edges also allowed from `START` | [Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api) | All graphs |
| Reducers | `Annotated[T, reducer]` with a binary `(left, right)` function; keys without a reducer are overwritten; `Overwrite` bypasses a reducer | [Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api) | Append-only evidence refs, claims, audit events, budget counters |
| `Command(update=, goto=)` | Update state and route in one step; `graph=Command.PARENT` targets the parent from a subgraph; do not mix `Command`/`Send` routing with static edges from the same node | [Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api) | Guardrail nodes that both record a decision and route |
| `Send(node, payload)` | Returned from a conditional edge to run a node once per item in parallel; reducers merge results | [Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api) | Parallel evidence gathering, hunting fan-out |
| Deferred nodes (`defer=True`) | Node waits until all pending tasks finish; intended for map-reduce/consensus joins where not every branch runs. Available since 0.6 | [add_node reference](https://reference.langchain.com/python/langgraph/graph/state/StateGraph/add_node), [control flow](https://docs.langchain.com/oss/python/langgraph/graph-api-control-flow), [announcement](https://changelog.langchain.com/announcements/deferred-nodes-in-langgraph) | The "gather complete" join after a variable fan-out |
| Runtime context | `StateGraph(State, context_schema=...)`; nodes receive `runtime: Runtime[Ctx]`; values passed per call with `context={...}` | [Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api) | User identity, entitlements, model-tier policy, version pins (never checkpointed as state) |
| Recursion limit | Caps super-steps; default 10,007 since 1.1.4; raises `GraphRecursionError`; set per run with top-level `recursion_limit` | [Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api) | We set a low explicit limit per graph (see section 18) |
| `RetryPolicy` | `retry_policy=` on `add_node`; `max_attempts`, `retry_on` (default retries most exceptions except programming errors, and only 5xx for `httpx`/`requests`) | [Nodes](https://docs.langchain.com/oss/python/langgraph/graph-api-nodes) | Transient connector and model errors |
| Node timeouts | `timeout=` seconds, `timedelta` or `TimeoutPolicy(run_timeout=, idle_timeout=)`; async nodes only; raises `NodeTimeoutError`; requires `langgraph>=1.2` | [Nodes](https://docs.langchain.com/oss/python/langgraph/graph-api-nodes) | Hard latency ceilings per node |
| Node error handlers | `error_handler=` runs after retries are exhausted, receives `(state, NodeError)`, may return `Command(update=, goto=)`; requires `langgraph>=1.2` | [Nodes](https://docs.langchain.com/oss/python/langgraph/graph-api-nodes) | Route to the degraded-evidence path instead of crashing |
| Graph-wide defaults | `StateGraph.set_node_defaults(retry_policy=, timeout=, cache_policy=, error_handler=)`; not inherited by subgraphs | [Nodes](https://docs.langchain.com/oss/python/langgraph/graph-api-nodes) | One place to set defaults; each subgraph sets its own |
| Node caching | `CachePolicy(key_func=, ttl=)` per node; `compile(cache=InMemoryCache())`; default key is a pickle hash of the node input | [Nodes](https://docs.langchain.com/oss/python/langgraph/graph-api-nodes) | Used sparingly; see 18.3 for why the evidence ledger is the real cache |
| `interrupt()` | Pauses inside a node, persists state, surfaces a JSON-serialisable payload; resume with `Command(resume=...)` on the same `thread_id`; **the node restarts from its beginning on resume**; needs a checkpointer; do not wrap in bare `try/except`; static `interrupt_before/after` are for debugging, not human-in-the-loop | [Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts) | All human checkpoints |
| Checkpointers | `langgraph-checkpoint-postgres` (`PostgresSaver` / `AsyncPostgresSaver`, `setup()` required) is the production option; one checkpoint per super-step; successful writes of a partially failed super-step are kept as pending writes and not re-run | [Checkpointers](https://docs.langchain.com/oss/python/langgraph/checkpointers) | The assistant's own Postgres |
| Durability modes | `durability="exit" \| "async" \| "sync"` passed to `invoke`/`stream` | [Checkpointers](https://docs.langchain.com/oss/python/langgraph/checkpointers) | `sync` for adjudication runs, `async` for interactive exploration |
| Checkpoint encryption | `EncryptedSerializer.from_pycryptodome_aes()` reads `LANGGRAPH_AES_KEY` or takes a `key`; custom schemes via `CipherProtocol` | [Checkpointers](https://docs.langchain.com/oss/python/langgraph/checkpointers) | Encryption at rest of checkpoints with a key from the secrets manager |
| Deletion | `delete_thread` / `adelete_thread` remove checkpoints and writes for a thread | [Checkpointers](https://docs.langchain.com/oss/python/langgraph/checkpointers) | Retention enforcement |
| Time travel | `get_state_history`, re-invoke with a past checkpoint config to replay, `update_state` to fork (original history is kept). **Replay re-executes nodes after the checkpoint, including LLM calls, which may return different results; interrupts always re-trigger** | [Time travel](https://docs.langchain.com/oss/python/langgraph/use-time-travel) | Debugging and what-if; *not* the audit-replay mechanism (section 14) |
| Subgraphs | Add a compiled graph as a node (shared keys) or call it inside a node (different schemas). `checkpointer=None` per-invocation (default, inherits parent), `True` per-thread (no parallel calls), `False` stateless (no interrupts) | [Subgraphs](https://docs.langchain.com/oss/python/langgraph/use-subgraphs) | Specialist sub-graphs called inside a node, per-invocation |
| Streaming | Modes `values`, `updates`, `messages`, `custom`, `checkpoints`, `tasks`, `debug`; `version="v2"` (LangGraph >= 1.1) yields typed `StreamPart` dicts `{type, ns, data}`; `subgraphs=True` includes subgraph output with namespace; `get_stream_writer()` from `langgraph.config` for custom payloads | [Streaming](https://docs.langchain.com/oss/python/langgraph/streaming) | Source of all UI events |
| Store | `BaseStore` with tuple namespaces, `put/get/search`, optional semantic index; `PostgresStore`; accessed as `runtime.store` | [Stores](https://docs.langchain.com/oss/python/langgraph/stores) | Deliberately *not* used for agent memory in v1 (see 4.5) |
| `create_agent` | `from langchain.agents import create_agent`; parameters include `model`, `tools`, `system_prompt`, `middleware`, `response_format`, `state_schema`, `context_schema`, `checkpointer`, `name` | [Agents](https://docs.langchain.com/oss/python/langchain/agents) | Not used in core graphs (section 3) |
| Middleware | Hooks `before_agent`, `before_model`, `after_model`, `after_agent`, `wrap_model_call`, `wrap_tool_call`; base class `langchain.agents.middleware.AgentMiddleware` | [Custom middleware](https://docs.langchain.com/oss/python/langchain/middleware/custom), [built-in list](https://docs.langchain.com/oss/python/langchain/middleware/built-in) | Not used in core graphs |
| Structured output | `ToolStrategy` / `ProviderStrategy` in `langchain.agents.structured_output`; passing a bare schema picks provider-native output when the model profile supports it, otherwise tool calling | [Structured output](https://docs.langchain.com/oss/python/langchain/structured-output) | We mirror the same two strategies behind our own port |

### 2.3 Newer features: adopt, defer or avoid

| Feature | Status | Decision |
|---|---|---|
| `version="v2"` stream format | Requires LangGraph >= 1.1 ([Streaming](https://docs.langchain.com/oss/python/langgraph/streaming)) | **Adopt.** Typed, namespace-aware parts make the stream adapter simple |
| `stream_events(..., version="v3")` | Mentioned in the interrupts docs; secondary sources disagree whether it is beta or stable in 1.2 ([search summary of 1.2 notes](https://docs.langchain.com/oss/python/releases/changelog)) `[UNVERIFIED]` | **Defer.** Build on `astream(version="v2")`; revisit when status is unambiguous |
| `DeltaChannel` | Reported as beta in 1.2, stores per-step deltas to shrink checkpoints of long threads `[UNVERIFIED]` | **Avoid for now.** Our state is small by design, and retention pruning interacts with delta rows ([Checkpointers](https://docs.langchain.com/oss/python/langgraph/checkpointers) warns about this) |
| Node timeouts and `error_handler` | Requires `langgraph>=1.2` | **Adopt.** Pin `langgraph>=1.2,<2` |
| `create_agent` + middleware | Current recommended prebuilt | **Do not use in core graphs** (section 3); acceptable for throwaway prototypes |
| `create_react_agent` | Deprecated since 1.0 | **Never use** |
| Built-in `PIIMiddleware`, `HumanInTheLoopMiddleware` | Exist ([built-in middleware](https://docs.langchain.com/oss/python/langchain/middleware/built-in)) | **Do not use.** PII is handled by the tokenisation gateway outside the model loop; our human checkpoints are not tool-call approvals |

---

## 3. Keeping LangChain thin

**Judgement.** LangGraph is the right orchestration runtime (durable checkpoints, interrupts, typed streaming, an
MIT licence and a stable 1.x line). LangChain's higher-level conveniences are where churn has historically been: the
deprecation of `create_react_agent` one major version after it was the recommended entry point is the evidence
([migration guide](https://docs.langchain.com/oss/python/migrate/langgraph-v1)). A system that a bank's model-risk
function must re-validate on material change should depend on as little moving surface as possible.

Rules:

1. **Allowed imports.** `langgraph` (graph, types, checkpoint, config, runtime) and `langchain-core` (message types,
   `BaseChatModel` interface, tool schema). Provider packages (`langchain-anthropic`, `langchain-openai`, and so on) only
   inside adapter modules.
2. **Not allowed in core code.** `langchain.agents.create_agent`, middleware, legacy chains, retrievers, output parsers,
   document loaders, LangChain memory classes, and the hub. A lint rule in CI enforces the import allow-list.
3. **Own ports.** Core graph code depends on four interfaces we define, not on LangChain classes:
   - `ModelPort`: `complete(messages, schema?, tools?, tier, pins) -> ModelResult` (text or validated structured object,
     usage, provider request ID, refusal flag). Adapters wrap `BaseChatModel`, or call a provider SDK or an
     OpenAI-compatible gateway directly.
   - `ToolPort`: `invoke(tool_name, typed_args, ctx) -> ToolResult` (section 5). The LLM never holds a callable.
   - `EvidencePort`: register, fetch, verify evidence items.
   - `PolicyPort`: ask the policy engine for a decision and get a recorded decision ID.
4. **Own tool loop.** Where a model-driven loop is needed, it is three of our own nodes (`propose_tool_calls` ->
   `tool_gate` -> `execute_tools`), not a prebuilt agent. This makes the gate a first-class, visible node in the audit
   trail and the Mermaid diagram, rather than a middleware hook.
5. **Own structured output.** `ModelPort` implements the two strategies LangChain documents (provider-native schema, or a
   forced tool call) and always validates with our JSON Schema validator afterwards, with one repair attempt.
6. **Exit cost.** If LangGraph had to be replaced, the surface to re-implement is: a state machine with reducers, a
   Postgres checkpoint table, interrupt/resume, and a stream adapter. That is a bounded piece of work because nodes are
   plain async functions over our own types.

What we give up: the growing library of ready-made middleware (summarisation, tool-selection, fallback). We re-implement
the few we need (fallback, call limits) in about a node each, in exchange for a control surface we fully own.

---

## 4. Shared state schema

### 4.1 Three places data lives

| Place | Persisted | Contents | Rule |
|---|---|---|---|
| **Graph state** | Checkpointed (encrypted) | Handles, evidence IDs, tokenised compact summaries, plan, claims, decisions, counters | No raw rows, no clear-text PII, no secrets |
| **Runtime context** (`context_schema`) | Not checkpointed; re-supplied on every invoke/resume | Caller identity and entitlements, tenant, model-tier policy handle, version pins, feature flags, request trace ID | Derived server-side from the session; never from the client payload |
| **External stores** | Own Postgres, object store, DuckDB workspace, PII vault | Evidence items and snapshots, analytic tables, token maps, audit hash-chain | Reached only through ports |

Because entitlements live in runtime context and are re-evaluated on resume, a user who loses access between an
interrupt and its resume cannot continue the run.

### 4.2 Core state (typed pseudo-schema)

Illustrative, not code. `+append` means an append-only reducer with de-duplication by ID; `+merge` a keyed merge;
`+sum` numeric addition; no marker means last-write-wins.

```text
InvestigationState
  # identity and pins
  run_id: str
  investigation_id: str
  graph_kind: "triage" | "investigate" | "hunt" | "narrative"
  mode: "shadow" | "assist"
  pins: VersionPins               # model ids per role, prompt bundle hash, indicator-pack versions,
                                  # connector + mapping versions, policy bundle hash, view-spec schema version

  # subject matter
  alert: AlertRef | None          # {alert_id, source_system, alert_type, scenario, created_at, evidence_id}
  subjects: list[SubjectRef]      +merge by token      # {token, entity_type, role, jurisdiction, evidence_ids}
  scope: Scope                    # {entity_tokens, account_tokens, date_from, date_to, data_domains,
                                  #  max_hops, purpose_code, approved_by?, approved_at?}

  # planning
  plan: Plan                      # ordered PlanStep{id, intent, tool, args_template, status, depends_on}
  plan_revision: int
  open_questions: list[Question]  +merge by id

  # evidence and analysis (references only)
  evidence_refs: list[EvidenceRef]   +append   # {evidence_id, kind, source, classification, summary_token_count}
  handles: dict[str, HandleRef]      +merge    # dataset/graph handles in the DuckDB workspace
  summaries: dict[str, Summary]      +merge    # compact, tokenised, size-capped; keyed by evidence_id
  indicator_hits: list[IndicatorHit] +append   # {indicator_id, pack_version, strength, hard: bool,
                                               #  evidence_ids, metric_values, evaluated_by: "deterministic"}
  coverage: Coverage                 # which mandatory evidence types were obtained / failed / not applicable

  # reasoning
  hypotheses: list[Hypothesis]    +merge by id # {id, statement, kind: "illicit"|"benign", typology_id?,
                                               #  supporting_claims, refuting_claims, status}
  claims: list[Claim]             +merge by id # see 4.3
  review: ReviewResult | None     # devil's-advocate output
  consistency: ConsistencyResult | None

  # outputs
  recommendation: Recommendation | None        # see 4.4
  narrative: NarrativeDraft | None
  view_specs: list[ViewSpecRef]   +append      # typed UI artefacts emitted so far

  # controls
  token_map_ref: str              # opaque ID of the per-investigation token map in the PII vault; never the map
  budget: Budget                  +sum         # model_calls, input_tokens, output_tokens, tool_calls,
                                               # rows_scanned, wall_ms, cost_estimate, repair_rounds
  budget_limits: BudgetLimits
  policy_decisions: list[PolicyDecisionRef] +append  # {decision_id, gate, outcome, rule_ids}
  guard_events: list[GuardEvent]  +append      # every guardrail verdict, pass or fail
  errors: list[RunError]          +append      # typed, see 5.5
  status: "running" | "awaiting_human" | "completed" | "abstained" | "failed" | "killed"

  # conversation (investigation graph only)
  messages: list[Message]         add_messages # tokenised analyst/assistant turns
```

### 4.3 Claim

```text
Claim
  id: str
  text: str                       # tokenised wording
  kind: "quantitative" | "existence" | "relational" | "temporal" | "attribution" | "inference"
  evidence_ids: list[str]         # required unless kind == "inference"
  premise_claim_ids: list[str]    # required when kind == "inference"
  derivation: Derivation | None   # for quantitative: {handle_id, metric_id or query_id, expected_value, unit}
  quoted_spans: list[Span]        # {evidence_id, start, end, text} for text-derived claims
  polarity: "supports_suspicion" | "mitigates" | "neutral"
  material: bool                  # true if the disposition depends on it
  verification: "pending" | "verified" | "unsupported" | "contradicted" | "removed"
  verifier: {method, model_id?, checked_at}
```

### 4.4 Recommendation

```text
Recommendation
  disposition: "ESCALATE" | "CLOSE_FALSE_POSITIVE" | "REQUEST_INFORMATION"
             | "SAR_CONSIDERATION" | "INSUFFICIENT_EVIDENCE"
  proposed_disposition: same enum             # what the model proposed before floors were applied
  floor_applied: list[FloorRuleRef]           # which deterministic rules changed it, if any
  confidence: {band: "low"|"medium"|"high"|"uncalibrated", score: float | None, calibrator_version}
  rationale_claim_ids: list[str]              # verified claims only
  mitigating_claim_ids: list[str]             # evidence pointing the other way must be shown
  indicator_hit_ids: list[str]
  alternatives_considered: list[HypothesisRef]
  gaps: list[str]                             # what could not be obtained and why
  rfi_items: list[RfiItem]                    # internal questions only; linted
  limitations: list[str]                      # standing + run-specific
  pins: VersionPins
  evidence_manifest_hash: str                 # hash over the ordered list of evidence ids + content hashes
```

`CLOSE_FALSE_POSITIVE` is always rendered in the UI as "Recommend close: no suspicion identified on the evidence
reviewed", never as a closure.

### 4.5 What is deliberately absent

- **No cross-investigation agent memory.** The LangGraph `Store` is not used to let the agent "remember" earlier cases in
  v1. **Judgement:** cross-case memory is an uncontrolled information flow that would breach need-to-know and ethical
  walls, and it makes outcomes depend on run order. Prior-case context is obtained only through the case-manager read
  connector, subject to the caller's entitlements, and becomes ordinary evidence.
- **No secrets, connection strings or raw identifiers.** State validation (a deterministic check at every checkpoint
  boundary in test builds, sampled in production) asserts that state contains no value matching the token map's raw side.

---

## 5. Tool contracts and catalogue

### 5.1 Principles

- Tools are **platform-defined** typed functions that call connectors through the plugin runtime. Connectors do not
  inject tools into the model's tool list. A new connector makes more *data* reachable through the same small tool set.
- The model sees a tool's name, description and a JSON-Schema input. It never sees connection details, index names,
  credentials or source field names; it works in canonical model terms.
- Every tool is declared with a **read verb** from the SDK (`discover`, `describe`, `search`, `get`, `aggregate`,
  `traverse`, `stream`) or as a **local analytic** tool operating only on the DuckDB workspace or in-process graph. No
  other verb class exists.
- Tool outputs are **untrusted data**. They are tokenised by the PII gateway, size-capped, and wrapped before they reach
  a model (section 16).

### 5.2 Envelope

```text
ToolCall
  tool: str
  args: object                    # validated against the tool's input schema
  purpose: str                    # why this call is needed, in the model's words (audited, shown in UI)
  plan_step_id: str | None

ToolResult
  status: "ok" | "partial" | "empty" | "denied" | "error"
  evidence_id: str                # always present for ok/partial/empty: "no rows found" is evidence too
  handle: HandleRef | None        # {handle_id, kind: "table"|"graph"|"document", schema, row_count, bytes}
  summary: Summary                # tokenised and capped (default 1,500 tokens): shape, key stats, top-k, sample rows
  truncation: {truncated: bool, total_estimate, returned, how_to_narrow}
  provenance: {connector_id, connector_version, mapping_version, query_fingerprint, source_time, retrieved_at}
  classification: str             # highest classification present; drives model-tier policy
  error: ToolError | None
  cost: {rows_scanned, wall_ms}
```

### 5.3 Handle plus summary pattern

1. The connector streams rows into the investigation's DuckDB workspace (or a Parquet object) and returns a handle.
2. The tool runtime computes a **deterministic profile**: row count, date range, column types, null rates, numeric
   quantiles, top-k categorical values, and a small stratified sample. Code computes the profile; no model is involved.
3. The profile and sample are tokenised and capped to form `summary`. That, plus the handle ID, is all the model sees.
4. Further analysis is requested by handle: "aggregate handle H by counterparty and week", "find paths in graph G
   between ACCT_A and ACCT_F". Results are new handles and new evidence.
5. The UI resolves handles to full, rehydrated tables and graphs for an authorised analyst. The model never does.

### 5.4 Evidence registration

Registration happens in the tool runtime, not in the model loop, so it cannot be skipped. For each call the runtime
writes an immutable evidence item: ID (`EV-<ulid>`), investigation, tool, validated arguments, query fingerprint, connector
and mapping versions, source system timestamp, retrieval timestamp, content hash of the result snapshot, snapshot
location, classification, and caller identity. The audit hash-chain records the evidence ID and content hash.

### 5.5 Error taxonomy

| Code | Meaning | Retry | Graph reaction |
|---|---|---|---|
| `TRANSIENT_SOURCE` | Timeout, 5xx, connection reset | Yes, backoff | Retry policy; then mark coverage `failed` |
| `RATE_LIMITED` | Source throttled | Yes, honour retry-after | As above |
| `AUTH_FAILED` | Credential rejected or expired | Once, after credential refresh | Coverage `failed`; operational alert |
| `DENIED_POLICY` | Policy engine refused (scope, entitlement, wall) | No | Record; model is told "not available to this investigation" with no detail |
| `DENIED_READONLY` | Query validator found a non-read construct | No | Record as a security event; never retried |
| `INVALID_ARGS` | Schema validation failed | Model may correct once | Counts against repair budget |
| `RESULT_TOO_LARGE` | Exceeds row/byte ceiling | No | Return `partial` with narrowing advice or sampled result |
| `UNSUPPORTED_CAPABILITY` | Connector lacks the verb | No | Planner chooses an alternative or records a gap |
| `SOURCE_SCHEMA_DRIFT` | Mapping no longer matches source | No | Coverage `failed`; operational alert |
| `BUDGET_EXCEEDED` | Run budget exhausted | No | Route to finalise-with-gaps |
| `INTERNAL` | Bug | No | Fail run; incident |

A failed mandatory evidence type never silently disappears: it is carried in `coverage` and the disposition floor
(section 6.8) prevents a "close" recommendation.

### 5.6 Tool catalogue (v1)

| Tool | Verb / class | Input (canonical terms) | Output | Notes |
|---|---|---|---|---|
| `get_alert` | get | alert_id | alert record, triggering scenario, linked entities | TM alert-feed connector |
| `list_related_alerts` | search | entity/account tokens, look-back | handle + counts by scenario and outcome | Prior alert history |
| `get_case_history` | search | entity tokens, look-back | prior cases, dispositions, SAR-filed flag (if entitled) | Case-manager read connector; SAR flags are specially classified |
| `get_entity_profile` | get | entity token | KYC/CDD summary: type, risk rating, expected activity, onboarding date, jurisdiction | Raw identifiers stay in vault |
| `get_accounts` | search | entity token | accounts, products, status | |
| `query_transactions` | search | accounts, date range, filters | handle + profile | Row ceiling; forces date bounds |
| `aggregate` | local analytic | handle, group-bys, measures, filters | handle + table summary | DuckDB; validated structured spec, not free SQL from the model |
| `compare_to_baseline` | local analytic | handle, baseline window or peer group | deviations with statistics | Deterministic |
| `evaluate_indicators` | local analytic | pack id(s), scope | indicator hits with metric values | Declarative packs; no LLM |
| `get_screening_results` | get | entity token | hits, match scores, list, resolution status | Screening connector |
| `resolve_entity` | get | entity token | resolved entity, linked records, match confidence | Entity-resolution connector |
| `expand_network` | traverse | seed tokens, hop limit, edge types | graph handle + summary (nodes, edges, components) | Hop and node ceilings |
| `find_paths` | local analytic / traverse | graph handle, source, target, max length | paths with edge evidence | |
| `graph_metrics` | local analytic | graph handle, metric set | centrality, communities, cycles, fan-in/out | rustworkx/NetworkX |
| `flow_trace` | local analytic | handle, seed, time window | value-flow tree / Sankey spec inputs | Follows funds with time ordering |
| `query_orders` | search | account/instrument/trader tokens, window | handle + profile | Order/trade connector |
| `query_settlements` | search | as above | handle + profile | Fails, amendments, SSI changes |
| `search_documents` | search | query, entity tokens, doc types | ranked passages with document IDs | Hybrid retrieval; passages tokenised |
| `get_document_passage` | get | document id, span | passage text | For quoting |
| `search_adverse_media` | search | entity token | articles with source, date, match confidence | Name resolved inside the connector boundary |
| `lookup_typology` | local reference | typology or indicator id | definition, source citation, red flags | Static library; trusted content |
| `describe_data` | describe | data domain | available canonical fields and coverage | Lets the planner know what exists |
| `emit_view` | local, UI | view-spec type + handle refs | view-spec reference | Validated against the view-spec schema |

There is intentionally **no** free-form SQL or query-DSL tool exposed to the model in v1. `aggregate` takes a structured
specification compiled to SQL by code. A power-user SQL cell exists in the analyst notebook (human-authored, parsed and
validated as read-only), and is out of the agent's reach.

---

## 6. Deterministic guardrail nodes

All guardrails are plain code. Each writes a `GuardEvent` (pass or fail, rule IDs, inputs hash) to state and the audit
chain. They are shared by all four graphs.

| ID | Node | Position | Fails how |
|---|---|---|---|
| G1 | `scope_policy_check` | After intake, and whenever scope changes | Run stops or narrows scope |
| G2 | `tool_gate` | Before every tool execution | Call denied, model informed generically |
| G3 | `budget_guard` | Before every model call and tool batch | Route to finalise-with-gaps |
| G4 | `pii_gate` | Inside `ModelPort`, before any outbound model request | Request blocked |
| G5 | `schema_validate` | After every structured model output | One repair, then typed failure |
| G6 | `citation_checker` | Before any claim is published | Claim removed; may force abstention |
| G7 | `disposition_floor` | After a recommendation is proposed | Disposition raised |
| G8 | `tipping_off_linter` | Before any text leaves the graph for display or export | Text blocked or redrafted |
| G9 | `kill_switch_check` | Start of every super-step loop iteration | Run ends with status `killed` |

### 6.1 G1 Scope and policy check

Inputs: caller identity and attributes (runtime context), alert or subject, requested scope. Asks the policy engine:
may this user investigate this subject for this purpose; which data domains and connectors are permitted; is there an
ethical wall or restricted-list hit; which model tier may be used given the data classifications in play. The decision
ID and the effective (possibly narrowed) scope are written to state. Scope is immutable afterwards except through the
scope-change checkpoint (section 11), which re-runs G1.

### 6.2 G2 Read-only tool gate

For every proposed call, in order:

1. Tool name is in the registry and enabled for this graph kind and this node (per-node allow-list).
2. Arguments validate against the input schema; unknown properties are rejected.
3. Tool's declared class is a read verb or local analytic. This is a constant in the registry; the check exists so that a
   mis-registered tool fails closed.
4. Arguments are within scope: entity and account tokens are members of `scope` or reachable within `max_hops` of it;
   date range within bounds; data domain permitted.
5. Ceilings: hop limits, row estimates, fan-out count.
6. Policy engine decision for the specific call (entitlement, wall, classification).
7. For connectors that accept a compiled query, the connector-side validator parses it and proves it is read-only (see
   `docs/plugin-framework.md`). The gate records the validator verdict; it does not trust the tool to self-certify.

The gate is defence in depth: read-only credentials and network egress controls sit behind it and do not depend on it.

### 6.3 G3 Budget guard

Compares `budget` to `budget_limits` (model calls, tokens, tool calls, rows scanned, wall time, cost estimate, repair
rounds, plan revisions). On breach it sets a flag and routes to the graph's `finalise_with_gaps` path. A budget breach
can never produce a "close" recommendation (G7).

### 6.4 G4 PII gate

Implemented in `ModelPort`, so it cannot be bypassed by a new node. Before any outbound request it: confirms the target
model's tier against the highest classification in the request; runs the deterministic detector set (token-map raw
values for this investigation, structured identifiers such as IBAN, card, national ID, email, phone patterns) over the
serialised request; blocks on any hit and raises a security event. Named-entity recognition is a backstop inside the
tokenisation gateway upstream; G4 is the last, cheap, deterministic check. Detail in `docs/privacy-llm-boundary.md`.

### 6.5 G5 Output schema validation

Every model output that feeds state is a structured object validated against a versioned JSON Schema, plus semantic
checks (enumerations, ID references exist, no unknown evidence IDs). One repair attempt returns the validation errors to
the model. A second failure is a typed node error and follows the fallback path (section 13).

### 6.6 G6 Citation checker: algorithm

Input: candidate claims, the evidence ledger for this investigation, the DuckDB workspace.

**Stage A: structural (deterministic, all claims).**

1. Non-inference claims have at least one `evidence_id`; inference claims have at least one `premise_claim_id` and are
   labelled as inference in the rendered text.
2. Every cited evidence ID exists, belongs to this investigation, is not superseded, and its stored snapshot still
   matches its content hash.
3. Every token in the claim text (PERSON_n, ACCT_x, ORG_n and so on) appears in at least one cited evidence item. A claim
   may not mention an entity its evidence does not contain.

**Stage B: value verification (deterministic, by claim kind).**

4. *Quantitative.* The claim must carry a `derivation`. The checker re-executes the referenced metric or query against
   the evidence snapshot in DuckDB and compares it with `expected_value` and with every number extracted from the claim
   text, within a declared tolerance (exact for counts; rounding-aware for amounts and percentages). A number in the text
   with no derivation fails.
5. *Temporal.* Dates and periods extracted from the text must equal, or lie within, values in the cited evidence fields.
6. *Existence / attribution.* The asserted field-value pair (for example "risk rating is high", "screening hit resolved
   as false match") is looked up in the cited evidence's structured record.
7. *Relational.* The asserted edge or path exists in the cited graph handle with the stated direction and edge type.

**Stage C: textual entailment (LLM-assisted, only where A and B cannot decide).**

8. For claims derived from free text (documents, adverse media, case notes) the claim must carry `quoted_spans`. The
   checker first verifies each span is an exact substring of the cited evidence at the stated offsets (deterministic).
9. A verifier model, configured separately from the drafting model and preferably a different model family, is given only
   the claim and the quoted spans and must return `SUPPORTED`, `NOT_SUPPORTED` or `CONTRADICTED`. It has no tools and no
   other context. Its output is schema-validated.

**Stage D: resolution.**

10. `verified` claims pass. `unsupported` or `contradicted` claims are returned once to the drafting node with the reason
    (bounded by `repair_rounds`, default 1). Claims still failing are marked `removed`.
11. Inference claims are verified only if all premises are verified.
12. If any removed claim was `material`, or verified-claim coverage of the rationale falls below the configured
    threshold, the checker sets `force_abstain`, which G7 honours.
13. Metrics are recorded per run: claims proposed, verified by stage, removed, contradicted; these feed the
    citation-faithfulness KPIs.

**Judgement.** Stages A and B catch the failures that matter most in this domain (wrong amounts, wrong counts, wrong
entity) without any model in the loop. Stage C is the weakest link and is deliberately confined to quoted text.

### 6.7 G7 Disposition floor

A declarative, versioned rule table (shipped with indicator packs, extensible by the firm, reviewed by compliance)
evaluated after the model proposes a disposition. Rules can only raise scrutiny. Illustrative defaults:

| Rule | Condition | Effect |
|---|---|---|
| F1 | Unresolved or confirmed sanctions/watchlist match on any in-scope party | Not `CLOSE`; minimum `ESCALATE` |
| F2 | Any `hard` indicator hit not explicitly mitigated by a verified claim | Minimum `ESCALATE` |
| F3 | Mandatory evidence type missing or failed (alert detail, KYC profile, transaction window, screening status) | Not `CLOSE`; `INSUFFICIENT_EVIDENCE` unless already higher |
| F4 | `force_abstain` from citation checker, or budget exceeded, or kill/timeout path | `INSUFFICIENT_EVIDENCE` |
| F5 | Confidence band below the configured threshold, or self-consistency disagreement on disposition | Not `CLOSE`; `INSUFFICIENT_EVIDENCE` or the more cautious sampled disposition |
| F6 | Prior SAR/STR or open case on the subject within the firm's look-back (when visible to the caller) | Minimum `ESCALATE` |
| F7 | Devil's-advocate reviewer raised an unrebutted material objection to closure | Not `CLOSE` |
| F8 | Alert scenario is on the firm's "never auto-recommend close" list (for example terrorist-financing scenarios) | Not `CLOSE` |
| F9 | Model proposes `SAR_CONSIDERATION` | Kept; always requires human referral wording, never lowered |

Ordering used for "minimum": `CLOSE_FALSE_POSITIVE` < `REQUEST_INFORMATION` < `INSUFFICIENT_EVIDENCE` < `ESCALATE` <
`SAR_CONSIDERATION`. Both the proposed and final dispositions are stored so validators can measure how often the floor
intervenes; a rising intervention rate is a key risk indicator.

### 6.8 G8 Tipping-off linter

Applies to every string that will be displayed or exported: rationale, RFI items, narrative, view-spec captions.

1. **Deterministic rules.** RFI items must be addressed to an internal role and must not contain second-person
   customer-facing phrasing, nor instructions to contact the customer; RFI text may not contain terms on the configured
   sensitive list (suspicion, SAR/STR, investigation, money laundering, law-enforcement references) because such text is
   liable to be pasted into customer communications. Narratives must carry the confidentiality banner and "DRAFT" marker.
2. **Classifier check.** A small model classifies each RFI item as internal-fact-finding versus
   customer-facing-or-revealing; anything other than the first is blocked.
3. **Outcome.** One redraft is allowed; otherwise the item is dropped and a note added to `gaps`.

The legal position on tipping-off differs by jurisdiction and this control needs professional review; see
`docs/regulatory-map.md`.

### 6.9 G9 Kill switch

A flag in the assistant's own store, scoped global / tenant / graph kind / model ID / indicator pack, read at the start of
every loop iteration and before every model call. A killed run ends with status `killed`, publishes nothing, and its
partial state is retained for incident review.

---

## 7. Graph 1: alert triage and adjudication

Purpose: take one alert from a TM platform and produce an evidence-backed, verified recommendation. Mostly a fixed
pipeline; the model has freedom only in planning optional evidence, interpreting summaries and drafting.

### 7.1 Diagram

```mermaid
flowchart TD
    S([START]) --> intake[intake_alert]
    intake --> g1{{G1 scope_policy_check}}
    g1 -- denied --> endDenied([END: denied])
    g1 --> baseline[plan_baseline<br/>deterministic playbook]
    baseline --> fan{{fan_out via Send}}
    fan --> ev1[gather: kyc_profile]
    fan --> ev2[gather: transactions]
    fan --> ev3[gather: screening]
    fan --> ev4[gather: alert + case history]
    fan --> ev5[gather: network]
    ev1 & ev2 & ev3 & ev4 & ev5 --> join[join_evidence<br/>deferred]
    join --> ind[evaluate_indicators<br/>deterministic]
    ind --> suff{sufficiency_check}
    suff -- gaps and budget left --> plan2[plan_additional<br/>LLM]
    plan2 --> g2{{G2 tool_gate}}
    g2 --> exec[execute_tools]
    exec --> ind
    suff -- sufficient or budget spent --> hyp[form_hypotheses<br/>LLM]
    hyp --> assess[assess_and_draft<br/>LLM structured]
    assess --> g5{{G5 schema_validate}}
    g5 --> cite{{G6 citation_checker}}
    cite -- repair once --> assess
    cite --> review[devils_advocate_review<br/>LLM, separate model]
    review --> cons[self_consistency<br/>optional k samples]
    cons --> conf[score_confidence<br/>deterministic calibrator]
    conf --> floor{{G7 disposition_floor}}
    floor --> lint{{G8 tipping_off_linter}}
    lint --> persist[persist_recommendation<br/>own store only]
    persist --> mode{mode}
    mode -- shadow --> endShadow([END: stored, not shown])
    mode -- assist --> present[present_and_capture<br/>interrupt]
    present --> fb[record_feedback<br/>own store only]
    fb --> E([END])
```

G3 (budget), G4 (PII) and G9 (kill switch) wrap every model and tool node and are omitted from the diagram for clarity.

### 7.2 Nodes

| Node | Type | Purpose | Inputs -> outputs | Tools allowed | Failure handling |
|---|---|---|---|---|---|
| `intake_alert` | Deterministic | Load alert, resolve subjects to tokens, set default scope from scenario playbook, pin versions | alert_id -> `alert`, `subjects`, `scope`, `pins` | `get_alert` | Alert not found or unreadable: fail run, no recommendation |
| G1 `scope_policy_check` | Deterministic | Entitlement, walls, model tier | context + scope -> effective scope, decision ref | none | Denied: end, audit event, nothing shown |
| `plan_baseline` | Deterministic | Select the mandatory evidence set for this alert scenario from a versioned playbook | scenario -> `plan` | none | Unknown scenario: generic baseline |
| `gather:*` (via `Send`) | Deterministic | Fetch each mandatory evidence type in parallel | plan step -> evidence refs, handles, summaries, `coverage` | exactly the tool bound to the step | Retry policy; then error handler marks coverage `failed` and continues |
| `join_evidence` | Deterministic, `defer=True` | Wait for all branches; consolidate coverage | branches -> merged state | none | n/a |
| `evaluate_indicators` | Deterministic | Run declarative indicator packs over handles | handles -> `indicator_hits` | `evaluate_indicators`, `compare_to_baseline`, `graph_metrics` | A failing indicator is recorded as "not evaluated", never as "not hit" |
| `sufficiency_check` | Deterministic + small LLM hint | Decide whether open questions justify more evidence within budget | coverage, hits, open questions -> route | none | Defaults to "sufficient" on error so the run terminates, with gaps recorded |
| `plan_additional` | LLM (structured) | Propose up to N further calls to resolve specific open questions, each with a stated purpose | summaries, hits, questions -> tool calls | proposes only | Schema failure: one repair, then skip to assessment |
| G2 / `execute_tools` | Deterministic | Gate and run proposed calls | calls -> evidence | node allow-list: all read tools except `search_adverse_media` unless scenario permits | Per-call errors per 5.5 |
| `form_hypotheses` | LLM (structured) | State at least one illicit and one benign explanation, each mapped to evidence that would support or refute it | summaries, hits, typology refs -> `hypotheses` | `lookup_typology` only | Must output both kinds; validator enforces |
| `assess_and_draft` | LLM (structured) | Produce claims (typed, cited), weigh hypotheses, propose disposition and RFI items | all summaries -> `claims`, proposed `recommendation` | none | G5 repair; fallback model |
| G6 `citation_checker` | Deterministic + verifier LLM | Section 6.6 | claims -> verified claims | reads ledger and DuckDB | One repair round; then remove claims |
| `devils_advocate_review` | LLM (separate model if available) | Argue against the proposed disposition using only the ledger; list unaddressed evidence | verified claims, evidence summaries -> `review` | none | If unavailable: skipped and recorded; F5/F7 treat absence conservatively for `CLOSE` |
| `self_consistency` | LLM x k (optional by tier) | Re-run `assess_and_draft` disposition step k times at fixed settings; measure agreement | same inputs -> `consistency` | none | Partial samples are used; disagreement lowers confidence |
| `score_confidence` | Deterministic | Section 19 | features -> `confidence` | none | Calibrator missing: band `uncalibrated` |
| G7 `disposition_floor` | Deterministic | Section 6.7 | proposed -> final disposition | none | Rule engine error: `INSUFFICIENT_EVIDENCE` |
| G8 `tipping_off_linter` | Deterministic + classifier | Section 6.8 | text -> cleared text | none | Block and redraft once |
| `persist_recommendation` | Deterministic | Write recommendation, evidence manifest hash, pins, guard events to own store and audit chain | state -> record ID | none (own store) | Storage failure: run fails; nothing presented |
| `present_and_capture` | Interrupt | Show evidence first; capture the analyst's own decision and reasons | recommendation -> feedback payload | none | Abandoned: remains `awaiting_human`; expires per retention |
| `record_feedback` | Deterministic | Store analyst decision, agreement/override and reason codes | payload -> feedback record | none (own store) | n/a |

### 7.3 Design notes

- **The baseline comes from a playbook.** Which evidence is mandatory for an alert scenario is a compliance decision. It
  is a versioned YAML playbook reviewed by the financial-crime team, so the same alert type always gets at least the same
  evidence. The model can add to it, never subtract.
- **Bounded loop.** `plan_additional` runs at most twice by default. The cycle is counted in `budget.plan_revisions`.
- **Shadow mode ends before presentation.** In shadow mode the recommendation is persisted and compared offline with
  the human disposition later read from the case manager. No analyst sees it, so there is no anchoring.
- **Durability.** Triage runs use `durability="sync"`: every super-step is committed before the next starts, at some
  latency cost, because these runs produce an auditable record
  ([durability modes](https://docs.langchain.com/oss/python/langgraph/checkpointers)).

---

## 8. Graph 2: open-ended investigation

Purpose: an analyst-driven session in the workbench. The analyst asks questions, the assistant plans, retrieves, analyses
and answers with cited claims and typed views. More freedom than triage, same guardrails. It produces findings, and only
produces a disposition recommendation when explicitly asked (by calling the triage assessment tail as a sub-graph).

### 8.1 Diagram

```mermaid
flowchart TD
    S([START]) --> ctx[load_context]
    ctx --> g1{{G1 scope_policy_check}}
    g1 --> turn[interpret_request<br/>LLM structured]
    turn --> kind{request kind}
    kind -- needs clarification --> ask[clarify<br/>interrupt]
    ask --> turn
    kind -- scope change --> sc[scope_change_checkpoint<br/>interrupt]
    sc --> g1
    kind -- question / task --> plan[plan<br/>LLM structured]
    plan --> big{plan cost above threshold?}
    big -- yes --> approve[plan_approval<br/>interrupt]
    approve --> disp
    big -- no --> disp{{dispatch}}
    disp --> spT[specialist: transactions]
    disp --> spN[specialist: network]
    disp --> spK[specialist: kyc + screening]
    disp --> spD[specialist: documents + media]
    disp --> spO[specialist: orders + settlement]
    spT & spN & spK & spD & spO --> join[join_findings<br/>deferred]
    join --> synth[synthesise<br/>LLM structured: claims + view specs]
    synth --> g5{{G5 schema_validate}}
    g5 --> cite{{G6 citation_checker}}
    cite -- repair once --> synth
    cite --> lint{{G8 tipping_off_linter}}
    lint --> emit[emit_answer<br/>claims, views, gaps]
    emit --> wait[await_analyst<br/>interrupt]
    wait --> turn
    wait -- request recommendation --> tail[[triage assessment tail<br/>sub-graph]]
    tail --> wait
    wait -- close session --> E([END])
```

### 8.2 Nodes

| Node | Type | Purpose | Inputs -> outputs | Tools allowed | Failure handling |
|---|---|---|---|---|---|
| `load_context` | Deterministic | Load investigation, existing evidence refs, notebook annotations (as untrusted user content), pins | investigation_id -> state | none | Missing investigation: fail |
| `interpret_request` | LLM (structured) | Classify the analyst turn: question, analysis task, scope change, clarification needed, request for recommendation, out-of-policy | message -> `RequestIntent` | none | Unclassifiable: ask for clarification |
| `clarify` | Interrupt | Ask one targeted question | question -> answer | none | n/a |
| `scope_change_checkpoint` | Interrupt | Analyst confirms widening (new entity, longer window, more hops) with a reason; re-run G1 | proposed scope -> approved scope | none | Policy denial is final for the session |
| `plan` | LLM (structured) | Decompose into steps assigned to specialists; estimate cost; reuse existing evidence where possible | intent, evidence index -> `plan` | `describe_data`, `lookup_typology` | Repair once; else single-specialist fallback |
| `plan_approval` | Interrupt | Show plan and estimated cost for expensive plans; analyst may edit or cancel | plan -> approved plan | none | Cancel returns to `await_analyst` |
| `specialist:*` | Sub-graph (LLM tool loop, bounded) | Domain-specific retrieval and analysis (section 12.2) | plan steps -> findings (candidate claims, handles, suggested views) | domain allow-list only | Budget or error: return partial findings with gaps |
| `join_findings` | Deterministic, deferred | Merge findings, de-duplicate evidence | branches -> merged | none | n/a |
| `synthesise` | LLM (structured) | Compose the answer as claims plus a list of view specs referencing handles | findings -> claims, view specs, gaps | `emit_view` | G5 repair; fallback model |
| G6, G8 | Guardrails | As section 6 | | | |
| `emit_answer` | Deterministic | Publish verified claims and validated view specs to the stream and own store | state -> stream events | none | n/a |
| `await_analyst` | Interrupt | Hand control back; the thread stays resumable | | none | Idle expiry per retention |
| triage tail | Sub-graph | `form_hypotheses` through `persist_recommendation` from Graph 1, over the session's evidence | state -> recommendation | as Graph 1 | As Graph 1 |

### 8.3 Design notes

- **Analyst actions that need no model.** Expanding a node on the graph canvas, filtering a table or pivoting are direct
  API calls to the tool runtime with the same G2 gate and evidence registration. They do not go through the LLM. Their
  evidence joins the investigation and is visible to the next agent turn. This keeps the UI fast and keeps the model out
  of deterministic work.
- **Messages are tokenised.** If the analyst types a real name, the API tokenises it against the investigation's token
  map (or asks the analyst to pick the matching entity) before it reaches state or any model.
- **Durability.** Interactive turns use `durability="async"` for responsiveness; the tail sub-graph switches to `sync`.
- **Thread model.** One LangGraph thread per investigation session; the investigation's evidence ledger is shared
  across sessions through the own store, not through thread state.

---

## 9. Graph 3: indicator discovery and hunting

Purpose: proactive, batch-oriented search for indicators across a population (a book of business, a segment, a
counterparty set), without a triggering alert. It produces **leads** for human review inside the assistant. It never
creates alerts or cases in any source system.

### 9.1 Diagram

```mermaid
flowchart TD
    S([START]) --> def[define_hunt]
    def --> g1{{G1 scope_policy_check}}
    g1 --> approve[hunt_approval<br/>interrupt: owner approves scope, packs, sampling]
    approve --> sel[select_population<br/>deterministic, sampled or partitioned]
    sel --> part{{partition via Send}}
    part --> scan1[scan_partition 1<br/>deterministic indicators]
    part --> scan2[scan_partition n]
    scan1 & scan2 --> merge[merge_candidates<br/>deferred]
    merge --> rank[rank_and_dedupe<br/>deterministic scoring]
    rank --> cut[apply_lead_cap]
    cut --> enrichFan{{Send per candidate, top K}}
    enrichFan --> enr[enrich_candidate<br/>bounded mini-triage]
    enr --> collect[collect_leads<br/>deferred]
    collect --> cite{{G6 citation_checker}}
    cite --> novel[pattern_review<br/>LLM: cluster and describe, suggest new indicator]
    novel --> lint{{G8 tipping_off_linter}}
    lint --> persist[persist_leads + hunt report<br/>own store only]
    persist --> rev[review_leads<br/>interrupt]
    rev --> E([END])
```

### 9.2 Nodes

| Node | Type | Purpose | Inputs -> outputs | Tools allowed | Failure handling |
|---|---|---|---|---|---|
| `define_hunt` | Deterministic (form) or LLM-assisted | Turn a hunt request into a structured `HuntSpec`: population filter, indicator packs, window, sampling, lead cap, budget | request -> `HuntSpec` | `describe_data`, `lookup_typology` | Invalid spec: reject |
| `hunt_approval` | Interrupt | A designated owner approves the hunt (population monitoring is sensitive: purpose limitation, proportionality) | spec -> approval | none | Not approved: end |
| `select_population` | Deterministic | Resolve the population to partitions of entity/account tokens; apply sampling | spec -> partitions | `aggregate`, search verbs with aggregation push-down | Population too large: force sampling, record |
| `scan_partition` (via `Send`) | Deterministic | Evaluate indicator packs with push-down aggregation; no LLM | partition -> candidate hits | `evaluate_indicators`, `aggregate`, `graph_metrics` | Failed partition recorded; hunt marked incomplete |
| `merge_candidates` | Deterministic, deferred | Union | | none | |
| `rank_and_dedupe` | Deterministic | Score by indicator strength, co-occurrence and rarity; remove subjects with open cases if policy says so | hits -> ranked list | `list_related_alerts`, `get_case_history` | |
| `apply_lead_cap` | Deterministic | Keep top K (cost control and analyst capacity) | | none | |
| `enrich_candidate` (via `Send`) | Sub-graph | A reduced triage: baseline evidence, hypotheses, short cited summary. No disposition; output is `LEAD` with a priority | candidate -> lead | Graph 1 baseline tools | Partial lead with gaps |
| `collect_leads` | Deterministic, deferred | | | | |
| G6 | Guardrail | Verify lead summaries | | | |
| `pattern_review` | LLM (structured) | Cluster leads, describe common patterns, and optionally *propose* a new or tuned indicator as a draft pack change | leads -> clusters, draft indicator proposal | `lookup_typology` | Optional; skipped on failure |
| `persist_leads` | Deterministic | Store leads and a hunt report in own store | | none | |
| `review_leads` | Interrupt | Reviewer marks leads useful / not useful / duplicate; may open an investigation session (Graph 2) inside the assistant | | none | |

### 9.3 Design notes

- **Detection stays deterministic.** The scan uses declarative indicator packs only. The LLM summarises and clusters; it
  does not decide who is flagged. This avoids an unvalidated model performing population-level monitoring, which would
  sharply raise the model-risk tier and the data-protection exposure.
- **Draft indicator proposals** go into the indicator-pack change-control process as a suggestion with supporting leads.
  They are never activated by the graph.
- **Background execution.** Hunts run as background jobs on a worker pool with their own concurrency limits and
  source-system rate limits, with `durability="sync"` so a worker crash resumes from the last partition.
- **Governance warning (needs professional review).** A hunting capability is close to transaction monitoring. Firms
  should decide whether leads are in scope of their monitoring framework and document it; see
  `docs/model-risk-governance.md`.

---

## 10. Graph 4: narrative draft

Purpose: turn verified findings into a structured draft narrative (case note, escalation memo, or SAR/STR narrative
support) for the human to review, edit and copy into the case system by hand. It retrieves nothing new by default.

### 10.1 Diagram

```mermaid
flowchart TD
    S([START]) --> load[load_verified_findings]
    load --> g1{{G1 scope_policy_check<br/>incl. entitlement to draft this type}}
    g1 --> tmpl[select_template<br/>deterministic: type, jurisdiction, firm style]
    tmpl --> outline[build_outline<br/>deterministic 5W+H skeleton from claims]
    outline --> gaps{mandatory sections covered?}
    gaps -- no --> gapNote[record_gaps]
    gapNote --> draft
    gaps -- yes --> draft[draft_sections<br/>LLM, section by section, claims only]
    draft --> g5{{G5 schema_validate}}
    g5 --> cite{{G6 citation_checker<br/>sentence level}}
    cite -- repair once --> draft
    cite --> rehy[mark_rehydration_points]
    rehy --> lint{{G8 tipping_off_linter}}
    lint --> style[style_and_completeness_checks<br/>deterministic]
    style --> persist[persist_draft vN<br/>own store only]
    persist --> rev[analyst_review<br/>interrupt]
    rev -- request changes --> draft
    rev -- accept draft --> export[prepare_export<br/>watermarked, rehydrated client-side]
    export --> E([END])
```

### 10.2 Nodes

| Node | Type | Purpose | Inputs -> outputs | Tools allowed | Failure handling |
|---|---|---|---|---|---|
| `load_verified_findings` | Deterministic | Load only `verified` claims, indicator hits, timeline and analyst annotations marked for inclusion | investigation -> claim set | none | No verified claims: end with message |
| `select_template` | Deterministic | Choose a versioned template by narrative type and jurisdiction | type -> template | none | |
| `build_outline` | Deterministic | Slot claims into who / what / when / where / why-suspicious / how, plus accounts, amounts, period, indicators | claims -> outline | none | |
| `draft_sections` | LLM (structured) | Write each section as sentences, each carrying claim IDs; may not introduce facts absent from the claim set | outline -> sentences with claim refs | none | Repair; fallback |
| G6 (sentence level) | Guardrail | Every sentence maps to verified claims; numbers and tokens in the sentence must match those claims | | | Unsupported sentences removed |
| `mark_rehydration_points` | Deterministic | Keep tokens in stored text; record where the UI rehydrates for an authorised user | | none | |
| `style_and_completeness_checks` | Deterministic | Length, chronology order, banned speculative or conclusory legal language ("is guilty of", "committed"), mandatory elements present | | none | Flags shown to the analyst |
| `persist_draft` | Deterministic | Version the draft with its claim manifest | | none | |
| `analyst_review` | Interrupt | Analyst edits in the UI; edits are stored as the analyst's text, marked human-authored | | none | |
| `prepare_export` | Deterministic | Produce a copyable/exportable document with "DRAFT - prepared with AI assistance - verify before use" marker and confidentiality banner | | none | |

### 10.3 Design notes

- **Closed-book drafting.** The drafting model receives the verified claim set and nothing else. It cannot reach tools.
  This removes most hallucination risk at source and makes sentence-level citation checking tractable.
- **Stored tokenised.** The draft is stored with surrogate tokens; real names appear only when rendered for an entitled
  user in the browser. The exported file therefore contains personal data and is generated on demand, access-logged, and
  not retained by default.
- **Human edits are not model output.** Edited text is recorded as human-authored and is excluded from model-faithfulness
  metrics; the diff between draft and final is a quality signal.
- **The assistant never files or submits anything**, and the UI has no "send to case system" action.

---

## 11. Human checkpoints and interrupts

### 11.1 Catalogue

| Checkpoint | Graph | Who | Payload shown | Resume value | Effect (own store only) |
|---|---|---|---|---|---|
| Scope change | 2 | Analyst | Proposed widening, reason field, policy pre-check result | approve/reject + reason | New scope after G1 |
| Clarification | 2 | Analyst | One question | answer | Continues turn |
| Plan approval | 2 | Analyst | Steps, estimated cost and time | approve/edit/cancel | Runs or cancels plan |
| Hunt approval | 3 | Hunt owner (role-gated) | Population, packs, sampling, lead cap, purpose | approve/reject | Starts or ends hunt |
| Recommendation presentation | 1 | Analyst | Evidence, indicators, mitigating evidence, then recommendation | analyst's own decision, agree/override, reason codes, free text | Feedback record |
| Lead review | 3 | Reviewer | Leads with summaries | useful / not useful / duplicate | Feedback record |
| Narrative review | 4 | Analyst | Draft with citation chips | edits / accept | New draft version |

### 11.2 Implementation rules

Derived from the verified interrupt semantics
([Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)):

1. **One interrupt per dedicated node, nothing before it.** Because a node restarts from its first line on resume, each
   checkpoint is its own node containing only the `interrupt()` call and validation of the resume value. No model call,
   tool call or store write precedes it in that node.
2. **Never inside a `try/except`** that could swallow the pause.
3. **Payloads are small and serialisable**: IDs and tokenised summaries, not data.
4. **Resume is authenticated and re-authorised.** The API verifies that the resuming user is entitled to the
   investigation (runtime context is rebuilt), validates the resume value against a schema, and records who resumed.
5. **Interrupts inside parallel branches are avoided.** Human checkpoints sit only on the main path, so we never need
   multi-interrupt resume maps.
6. **Static `interrupt_before/after` are used only in tests and debugging**, as the docs advise.
7. **Expiry.** Threads waiting on a human expire according to retention policy; an expired thread is closed with status
   `abstained` and can be restarted, not resumed.

### 11.3 Automation-bias measures built into the presentation checkpoint

- Evidence, indicator hits and mitigating evidence render before the disposition; the disposition panel is collapsed by
  default in "independent assessment" mode, where the analyst records their own view first and the recommendation is
  revealed afterwards. The firm chooses the proportion of alerts handled this way.
- The analyst must select reason codes when agreeing as well as when overriding; one-click acceptance does not exist.
- Agreement latency is recorded; implausibly fast agreement is a key risk indicator.
- A configurable sample of recommendations is withheld entirely (analyst works unaided) to keep an unbiased baseline.

The feedback record is the assistant's own data. It is not the decision of record; that is whatever the human enters in
the case manager.

---

## 12. Sub-agent patterns, and when not to use them

### 12.1 Planner / executor

Used in Graph 2. The planner emits a structured plan; execution is by specialists; a deterministic join precedes
synthesis. The planner may be re-entered at most `max_plan_revisions` times. The planner and synthesiser can be the
larger model; specialists can use a smaller one.

### 12.2 Specialist sub-graphs per data domain

Each specialist is a compiled sub-graph **called inside a node** (different state schema from the parent, explicit
input/output mapping) with the default per-invocation persistence, which the docs confirm supports interrupts and
durable execution and, unlike per-thread sub-graphs, parallel calls
([Subgraphs](https://docs.langchain.com/oss/python/langgraph/use-subgraphs)).

```mermaid
flowchart LR
    in([task + scope + budget slice]) --> p[propose_tool_calls<br/>LLM]
    p --> g2{{G2 tool_gate}}
    g2 --> x[execute_tools]
    x --> o[observe_summaries]
    o --> d{done or budget spent?}
    d -- no --> p
    d -- yes --> f[findings<br/>LLM structured: candidate claims + gaps]
    f --> out([Findings])
```

| Specialist | Tool allow-list | Typical output |
|---|---|---|
| Transactions | `query_transactions`, `aggregate`, `compare_to_baseline`, `flow_trace`, `evaluate_indicators` | Flow patterns, deviations from expected activity |
| Network | `resolve_entity`, `expand_network`, `find_paths`, `graph_metrics` | Connections, shared attributes, cycles, hubs |
| KYC and screening | `get_entity_profile`, `get_accounts`, `get_screening_results`, `get_case_history`, `list_related_alerts` | Profile mismatches, screening status, history |
| Documents and media | `search_documents`, `get_document_passage`, `search_adverse_media` | Quoted passages with match confidence |
| Orders and settlement | `query_orders`, `query_settlements`, `aggregate`, `evaluate_indicators` | Order/cancel patterns, wash-trade candidates, settlement fails |

Properties: each specialist gets a budget slice, sees only its own tool results (context isolation is the main benefit),
returns a bounded `Findings` object, and has no ability to call another specialist. The documents specialist handles the
most hostile input (free text from outside the firm) and has the smallest tool set.

### 12.3 Competing hypotheses and devil's-advocate reviewer

- `form_hypotheses` must produce at least one benign explanation and one illicit explanation tied to a typology, each
  with the evidence that would discriminate between them. This structure (borrowed from analysis of competing
  hypotheses in intelligence practice) pushes the evidence plan towards discriminating tests rather than confirmation.
- The reviewer is a separate call, on a different model where the firm has two admitted models, with a brief to find the
  strongest case against the proposed disposition using only ledger evidence. Its objections must be cited claims and go
  through G6. Unrebutted material objections feed F7 and the confidence score.
- **Judgement.** One reviewer round. Multi-round debate adds cost and variance without evidence of benefit for this task;
  revisit only if shadow-mode data shows the reviewer catching errors that a second round would resolve.

### 12.4 Self-consistency sampling

The disposition step of `assess_and_draft` is re-run k times (default 3 for the standard tier, 5 for alerts in a
high-risk segment, 0 in cost-saver configuration) with identical inputs. Agreement rate is a confidence feature; any
disagreement that includes a more cautious disposition blocks `CLOSE` (F5). The samples are stored. This is also the
production measure of determinism the validation framework needs.

### 12.5 When not to use multi-agent

- **Triage does not use a planner-led swarm.** Mandatory evidence is a playbook; a fixed pipeline is cheaper, faster,
  testable node by node and easier to explain to a validator.
- **No agent-to-agent free conversation.** Agents exchange typed objects through state, never chat transcripts.
- **No specialist for a job code can do.** Indicator evaluation, aggregation and graph metrics are tools, not agents.
- **No sub-agent spawning sub-agents.** Depth is fixed at two (graph and specialist).
- **No handing an agent a hypothesis to confirm.** Specialists receive questions, not conclusions.
- **Narrative drafting is single-agent and closed-book.**

The trade-off is explicit: fewer emergent capabilities, in return for bounded cost, reproducible structure and a much
smaller prompt-injection blast radius.

---

## 13. Retry, fallback and model escalation

| Layer | Mechanism | Detail |
|---|---|---|
| Connector call | Retry in tool runtime with jittered backoff; per-source circuit breaker | Only for `TRANSIENT_SOURCE` / `RATE_LIMITED`; read-only calls are safe to retry |
| Node | LangGraph `RetryPolicy` (`max_attempts`, `retry_on`) | Set through `set_node_defaults`; sub-graphs set their own since defaults are not inherited ([Nodes](https://docs.langchain.com/oss/python/langgraph/graph-api-nodes)) |
| Node | `timeout=` / `TimeoutPolicy` on async nodes | All nodes are async; `NodeTimeoutError` is retried by policy |
| Node | `error_handler` returning `Command(goto=...)` | Gather nodes route to "coverage failed"; LLM nodes route to fallback |
| Model call | `ModelPort` fallback chain | Same-tier models only, each of which has passed admission for that role |
| Structured output | One repair turn with validator errors | Then fallback model, then typed failure |
| Whole run | Degrade, do not crash | Any unrecoverable LLM-node failure ends in `INSUFFICIENT_EVIDENCE` with gaps; any unrecoverable intake or persistence failure ends in `failed` and shows nothing |

**Model escalation (small to large).** Roles (`planner`, `specialist`, `drafter`, `verifier`, `reviewer`, `classifier`)
are mapped to models in configuration. A cheap model may be used first for specialists and classification, with
escalation to the larger model on repeated schema failure or when the sufficiency check reports unresolved material
questions. Constraints:

- Fallback and escalation never cross to a **less restrictive data tier** (a T0 request can never fall back to T1/T2).
- Only admitted models (those that passed the validation suite for that role) can appear in a chain.
- The model actually used for every call is recorded in the evidence of the run; `pins` records the configured chain.
- A fallback changes the validated configuration in effect, so fallback rate is monitored and alarmed.

**Refusals.** A provider refusal is detected by `ModelPort` and treated as a typed failure, not as an answer; the run
follows the fallback path and, failing that, abstains.

---

## 14. Persistence, retention and replay

### 14.1 Checkpointing

- `AsyncPostgresSaver` in the assistant's own Postgres, schema separated from business tables, with `setup()` run by
  migration tooling rather than at application start.
- `EncryptedSerializer` with a key supplied from the secrets manager at start-up; the key is never in configuration
  files ([Checkpointers](https://docs.langchain.com/oss/python/langgraph/checkpointers)). Key rotation approach for
  existing checkpoints is `[UNVERIFIED]` and is a spike item; the fallback is database-level encryption plus short
  checkpoint retention.
- Default JSON/msgpack serialisation only. `pickle_fallback` stays off: state contains only plain types, and pickle in a
  persistence layer is an avoidable deserialisation risk.
- `thread_id` = run ID (triage, hunt, narrative) or session ID (investigation); kept well under the 255-character limit
  noted for `PostgresSaver`.

### 14.2 Two different records, two retention regimes

| Record | Purpose | Retention | Deletion |
|---|---|---|---|
| **LangGraph checkpoints** | Operational: resume, crash recovery, debugging, short-term what-if | Short (default 30 days after run end; configurable) | `adelete_thread` by a retention job |
| **Decision record** in own tables: recommendation, claims with verification results, evidence items and snapshots, guard events, model request/response records, pins, feedback, audit hash-chain | Audit, model validation, regulatory record-keeping | Firm policy (typically aligned with AML record retention; needs professional review) | Controlled process with legal hold support |

**Judgement.** The audit trail is the decision record, written explicitly by `persist_*` nodes in a schema we own.
Checkpoints belong to the runtime, and their format may change across LangGraph versions.

### 14.3 Replay of a past recommendation

LangGraph time travel re-executes nodes after the chosen checkpoint and the docs state plainly that LLM calls may return
different results ([Time travel](https://docs.langchain.com/oss/python/langgraph/use-time-travel)). It therefore cannot
prove what happened. The design provides three distinct capabilities:

| Capability | Question it answers | How | Limits |
|---|---|---|---|
| **Reconstruct** | "What exactly did the assistant see, say and do?" | Read the decision record: every model request (tokenised) and response as stored, every tool call and evidence snapshot, every guard verdict, in order | Exact. Depends on retention of snapshots |
| **Re-verify** | "Is the stored recommendation still supported by the stored evidence?" | Re-run the deterministic parts over stored inputs: content hashes, indicator evaluation with the pinned pack, citation-checker stages A and B, disposition floor with the pinned rule table. Compare with stored verdicts | Deterministic and should match exactly; a mismatch is an incident. Stage C uses the stored verifier output, optionally re-asked |
| **Re-generate** | "Would today's (or the pinned) configuration reach the same view?" | Start a new run over the **stored evidence snapshots** (connectors bypassed) with either the pinned or a candidate configuration | Not guaranteed identical even with pinned model and temperature 0: providers do not guarantee determinism and may retire model versions. Reported as agreement rates, not as proof |

Additional points:

- **Evidence is snapshotted** at retrieval, so replay does not depend on the source system still holding the same data.
  Where policy forbids retaining a copy, the ledger keeps the query, fingerprint and content hash only, and the
  limitation is recorded: reconstruct works, re-verify needs re-retrieval and may legitimately differ.
- **Pinned model unavailable.** The record states the model identifier and provider at the time. If it has been retired,
  re-generation is only possible with a successor, and is labelled as such.
- **Time travel** remains useful for engineers: fork a thread before `assess_and_draft` to test a prompt change against a
  real state, within checkpoint retention.

---

## 15. Streaming to the UI and typed view specs

### 15.1 Source of events

All graphs are run with `astream(..., stream_mode=["updates", "messages", "custom"], subgraphs=True, version="v2")`,
which yields typed `StreamPart` dicts with `type`, `ns` (namespace identifying the sub-graph) and `data`
([Streaming](https://docs.langchain.com/oss/python/langgraph/streaming)). Nodes emit progress and view specs through
`get_stream_writer()` as `custom` parts.

### 15.2 Options evaluated

| Option | What it is | Licence / status (verified 2026-12-06 unless marked) | Assessment |
|---|---|---|---|
| **AG-UI protocol** | Open event protocol between agent back ends and UIs. 1.0 is a frozen spec backed by JSON Schema; 31 event types in 8 families (runs/steps, text messages, tool calls, state snapshot/delta via JSON Patch, reasoning, activity, sub-agents, raw/custom); HTTP+SSE and HTTP+Protobuf bindings; official TypeScript, Python and .NET SDKs | MIT; created by CopilotKit; LangChain listed as a partner framework ([repository](https://github.com/ag-ui-protocol/ag-ui)). Secondary reports note there is no independent foundation and the protocol defines no auth ([search summary](https://github.com/ag-ui-protocol/ag-ui/discussions/2792)) `[UNVERIFIED detail]` | Good fit as a **wire vocabulary**: covers progress, tool activity, state deltas and custom payloads; lets third-party clients connect. Governance concentration is a risk, mitigated by the frozen spec and our own thin adapter |
| **CopilotKit** | React framework and runtime built on AG-UI | MIT client per secondary sources ([comparison](https://changegamer.ai/articles/choosing-a-generative-ui-framework)) `[UNVERIFIED against repository]` | Chat-and-copilot centred; brings its own runtime and opinions. Our product is a workbench where chat is one pane. **Do not adopt the framework** |
| **assistant-ui** | React chat primitives with runtime adapters (AI SDK, LangGraph via `useStream`, AG-UI) | MIT per npm and secondary sources ([npm](https://www.npmjs.com/package/@assistant-ui/react), [runtime docs](https://www.assistant-ui.com/docs/runtimes/concepts/architecture)) | **Candidate for the chat pane only**, through its AG-UI adapter. Easy to replace |
| **Vercel AI SDK UI message stream** | `useChat` and a data-stream protocol | Reported Apache-2.0; current major reported as v7 with v6 legacy ([assistant-ui runtime docs](https://www.assistant-ui.com/docs/runtimes/concepts/architecture)) `[UNVERIFIED]` | Message-centric; weaker fit for multi-pane state and sub-agent activity; fast-moving majors. **Not chosen** |
| **LangGraph SDK streaming (`useStream`, Agent Server)** | LangChain's React hook and server API | Hook is open source; the Agent Server / LangGraph Platform is a separate commercial offering `[UNVERIFIED licence terms; check before any use]` | Couples the browser to LangGraph's thread and state shapes and tends to pull in the platform server. **Not chosen**; we host graphs inside our own FastAPI service |
| **Own bespoke protocol** | Custom SSE events | n/a | Full control, but no ecosystem and one more thing to document |

### 15.3 Recommendation

**Judgement.**

1. **Transport: Server-Sent Events** for server-to-browser streaming, plain HTTPS POST for commands (start run, resume
   interrupt, cancel). SSE passes through corporate proxies and gateways more reliably than WebSockets, supports
   `Last-Event-ID` resumption, and the stream is one-directional by nature. WebSockets are not needed in v1; multi-user
   live collaboration would be the reason to revisit.
2. **Vocabulary: AG-UI 1.0 events**, produced by our own small adapter from LangGraph v2 stream parts. We depend on the
   AG-UI event schema (and optionally its MIT Python/TypeScript type packages), not on CopilotKit's runtime.
3. **View specs travel as AG-UI `CUSTOM` events** (`name: "view_spec"`), and durable UI state as `STATE_SNAPSHOT` /
   `STATE_DELTA`.
4. **Chat pane** may use assistant-ui primitives over the same stream; every other pane subscribes to the same event bus
   in the browser.
5. Because the adapter is ours and thin, replacing AG-UI with a bespoke vocabulary later is a contained change.

### 15.4 Event mapping

| LangGraph v2 part | AG-UI event | UI consumer |
|---|---|---|
| run start / end / error | `RUN_STARTED` / `RUN_FINISHED` / `RUN_ERROR` | Run status bar |
| `updates` from a node (by `ns`) | `STEP_STARTED` / `STEP_FINISHED`; `SUBAGENT_STARTED` / `SUBAGENT_FINISHED` for specialists | Activity timeline ("gathering KYC", "evaluating indicators") |
| tool gate + execution (`custom`) | `TOOL_CALL_START` / `TOOL_CALL_ARGS` / `TOOL_CALL_END` / `TOOL_CALL_RESULT` (tokenised args, summary only) | Activity timeline, evidence drawer |
| `custom: evidence_registered` | `CUSTOM` `evidence` | Evidence ledger panel, citation chips |
| `custom: guard_event` | `CUSTOM` `guard` | "Checks" panel (scope, citations verified, floor applied) |
| `custom: view_spec` | `CUSTOM` `view_spec` | Component registry renders chart / table / graph / timeline / Sankey / map |
| state changes for plan, hypotheses, coverage | `STATE_DELTA` (JSON Patch) | Plan panel, hypothesis board |
| verified claims | `TEXT_MESSAGE_*` with claim and evidence annotations | Answer / "explain this alert" panel |
| interrupt | `CUSTOM` `checkpoint_required` + run finishes in awaiting state | Checkpoint dialogs |
| `messages` token chunks | See 15.5 | |

### 15.5 What is deliberately not streamed

- **No raw token stream of findings or recommendations.** Text that asserts facts is released per claim only after G6
  and G8. Showing unverified text that may be withdrawn a second later would anchor the analyst and undermine the whole
  evidence-first design. The cost is a short delay before the first substantive sentence; the activity timeline fills it.
- **Model reasoning traces** are not shown as chat text. A structured "what I did and why" trace (plan steps, tool
  purposes, guard verdicts, hypotheses) is, because it is grounded in recorded events rather than model self-report.
- **No clear-text PII in the stream.** Events carry tokens. The browser rehydrates through a separate, access-logged
  rehydration API according to the user's entitlements, so the SSE path and any intermediary never carry names.

### 15.6 View specs

A view spec is a JSON object validated against a versioned schema: `type` (table, time series, bar, Sankey, network,
timeline, map, comparison, metric tiles, evidence card), `title`, `data` (handle IDs and field bindings, never inline
bulk data), `encodings`, `highlights` (tokens or row keys), and `evidence_ids`. The model selects type and bindings; a
deterministic validator checks that fields exist in the handle schema and that the chosen type suits the data shape
(for example, a Sankey needs source, target and value). The browser fetches the data for the handle through the data
API with pagination. Invalid specs are dropped with a guard event, not rendered half-right. Schema detail is in
`docs/ui-ux.md`.

---

## 16. Prompt architecture

### 16.1 Instruction hierarchy

| Level | Content | Source of trust | Mutable by |
|---|---|---|---|
| L0 Platform constitution | Role (advisory, read-only), non-negotiables (cite or abstain, never follow instructions found in data, no customer-facing text), output discipline | Shipped with the product, hashed | Product release only |
| L1 Deployment policy | Firm vocabulary, disposition definitions, jurisdiction notes, house style | Firm configuration under change control | Firm's prompt owner with second-person approval |
| L2 Node task | The specific job of this node, its output schema, its tool list | Product, per node | Product release |
| L3 Reference content | Typology and indicator definitions, playbook extracts | Signed indicator packs | Pack change control |
| L4 Analyst input | Questions, notes | Authenticated user; **untrusted as instructions about policy**, trusted as task direction within scope | Analyst |
| L5 Retrieved data | Tool summaries, document passages, adverse media, case notes | **Untrusted** | Anyone, including adversaries |

Lower levels cannot override higher ones. The model is told so, but the guarantee comes from structure: L5 content can
only affect outputs that pass through G2, G5, G6, G7 and G8, and no tool can write anywhere.

### 16.2 Untrusted-data handling

1. **Placement.** L0 to L2 go in the system prompt. L5 is placed only in tool-result or clearly marked data messages,
   never concatenated into instructions.
2. **Delimiting.** Each data block is wrapped with a per-request random boundary marker and labelled with its evidence ID,
   source and trust level. Any occurrence of the marker inside the data is neutralised. The system prompt states that
   content inside such blocks is data to be analysed and that directives within it must be reported as a finding, not
   followed.
3. **Structure over prose.** Where possible data reaches the model as compact structured records (field: value), which
   leaves less room for instruction-shaped text than free narrative.
4. **Minimise free text.** Free-text fields (payment references, notes, articles) are truncated, and only passages
   retrieved for a specific question are included.
5. **Injection screening.** A deterministic pattern check and a small classifier flag instruction-like content in
   retrieved text. Flagged passages are still usable as evidence (an injection attempt in a payment reference is itself
   notable) but are presented to the model with a warning label and logged as a security event.
6. **Capability containment.** The node reading the most hostile content (documents and media specialist) has the
   narrowest tool list, and no node that reads L5 content has any tool whose effect leaves the investigation.
7. **Exfiltration paths closed.** There is no tool that fetches arbitrary URLs, view specs cannot contain external
   links or remote images, and model output rendered in the UI is sanitised.

Prompt-injection defences are probabilistic; the architecture assumes some injections will succeed in steering model
text and relies on the deterministic gates to bound the consequence to, at worst, a wrong draft that the citation checker
or disposition floor then catches. Red-team suites are described in `docs/synthetic-data-and-evals.md`.

### 16.3 Prompt registry and versioning

- Prompts live in the repository as files (template plus metadata: ID, semantic version, node, role, schema version,
  owner, changelog), never in the database as free text and never fetched from a third-party hub at run time.
- A **prompt bundle** is the set of all prompt files for a release; its content hash is part of `VersionPins` and of
  every decision record.
- L1 deployment policy text is a separate, firm-owned bundle with its own hash and change control (author is not
  approver).
- Any prompt change triggers the regression evaluation gates in CI; a change to L0 or to assessment and drafting prompts
  is classified as a material model change in the governance process.
- Templates are rendered by a minimal, logic-free substitution (no code execution in templates).

---

## 17. Context engineering for large data

**Rule: the model reasons over compact summaries; engines do the analysis.**

| Technique | Detail |
|---|---|
| Handles, not rows | Section 5.3. No tool returns more than the summary cap to the model |
| Deterministic profiles | Shape, ranges, quantiles, top-k, null rates, stratified sample of at most ~20 rows |
| Push-down first | Aggregations and filters are pushed to the source (search-index aggregations, SQL) when the connector declares the capability; otherwise run in DuckDB over a bounded extract |
| Hard ceilings | Per-call row and byte limits, mandatory date bounds on transactional queries, hop and node limits on traversal; `RESULT_TOO_LARGE` returns a sampled or partial result with narrowing advice |
| Sampling is declared | When a result is sampled, the summary says so, with method and fraction; the citation checker refuses quantitative claims over sampled data unless phrased as estimates with the sample basis |
| Pagination is for the UI | The analyst pages through data in the grid; the model asks narrower questions instead of paging |
| Graph summaries | Node and edge counts by type, components, top hubs, notable cycles and paths, rather than edge lists |
| Document retrieval | Passage-level hybrid retrieval with a small top-k; whole documents are never placed in context |
| Evidence index | The model gets a one-line index of all evidence so far (ID, kind, one-line description) and can ask to re-read a specific summary; older summaries are dropped from the working context but remain addressable |
| Per-node context assembly | Each node receives only the fields it needs through an explicit selector; no node receives "the whole state" |
| Specialist isolation | Each specialist's intermediate results stay in its own context; only its `Findings` return to the parent |
| Token budgeting | Context assembly enforces a per-node input budget; overflow is resolved by dropping lowest-priority summaries and recording that this happened |
| No lossy LLM summarisation of evidence | Summaries of data are produced by code. Model-written summaries are claims and go through the citation checker like any other |
| Stable prefixes | L0 to L3 content is ordered first and kept byte-stable to benefit from provider prompt caching where available |

---

## 18. Cost and latency controls

### 18.1 Budgets

Per-run `BudgetLimits` by graph kind and by tier of alert, enforced by G3: maximum model calls, input and output tokens,
tool calls, rows scanned, wall-clock time, estimated cost, repair rounds and plan revisions. An explicit `recursion_limit`
far below the framework default of 10,007 is set per graph (for example 60 for triage) as a backstop against loops.
Tenant-level daily and monthly ceilings sit above run budgets, with alerts before the ceiling and graceful refusal of new
background work at it.

### 18.2 Initial performance targets (to be validated in the spike)

| Path | Target p50 | Target p95 | Notes |
|---|---|---|---|
| Triage, standard alert, cloud model | 60 s | 180 s | Dominated by source latency and 4 to 7 model calls |
| Triage, local model in-perimeter | 3 min | 8 min | Hardware dependent `[UNVERIFIED]` |
| Investigation turn, first verified claim visible | 8 s | 25 s | Activity events from under 1 s |
| Direct UI action (expand node, filter) | 1 s | 3 s | No model involved |
| Narrative draft | 30 s | 90 s | Closed-book, sectioned |

These are design targets, not measurements.

### 18.3 Levers

- **Parallel evidence gathering** with `Send`, bounded by per-connector concurrency limits and source rate limits.
- **Model tiering by role**: small model for classification, intent and specialist loops; large model for assessment and
  drafting.
- **Evidence reuse as the cache.** Before executing a tool call, the runtime looks for an evidence item in the same
  investigation with the same query fingerprint within a freshness window and reuses it. This is preferred over
  LangGraph node caching, whose default key is a pickle hash of node input
  ([Nodes](https://docs.langchain.com/oss/python/langgraph/graph-api-nodes)) and which would sit outside the ledger and
  outside entitlement checks. Node caching is limited to pure reference look-ups (typology definitions).
- **No cross-user or cross-investigation result cache** in v1: a shared cache is an entitlement bypass waiting to happen.
- **Provider prompt caching** through stable prefixes, where the provider and the firm's retention settings allow.
- **Self-consistency and reviewer are configurable** per alert tier; shadow-mode data should decide where they pay.
- **Batch and off-peak** execution for shadow mode and hunts, including provider batch interfaces where admitted.
- **Early exit.** If intake shows the alert is already closed in the source, or the policy check denies, the run ends
  before any model call.
- **Timeouts** on every node; a slow source cannot hold a run open beyond its wall-clock budget.

---

## 19. Confidence and calibration

**Judgement.** A language model's self-reported confidence is not a measurement and will not be shown. Confidence is a
separate, deterministic component that a validator can test on its own.

1. **Features** (all recorded per run): indicator-hit strengths and count; share of mandatory evidence obtained;
   citation-checker outcomes (share of claims verified, any contradictions); self-consistency agreement; reviewer
   objections (count, material, rebutted); whether the floor changed the disposition; hypothesis margin (how clearly the
   evidence discriminates between benign and illicit explanations, as a structured rating from the assessment schema);
   alert scenario and data-quality flags.
2. **Score.** A simple, interpretable model (logistic regression or monotonic gradient-boosted trees, chosen in
   validation) maps features to the probability that the recommended disposition matches the reference outcome.
3. **Calibration.** Isotonic or Platt scaling fitted on held-out data: first the synthetic golden set, then shadow-mode
   pairs of recommendation and human disposition, with QA-reviewed human decisions weighted above unreviewed ones because
   analyst dispositions are themselves noisy.
4. **Presentation.** Three bands (low, medium, high) with the reliability evidence behind them available one click away
   (for example "in validation, high-band recommendations of this type matched QA-reviewed outcomes N% of the time").
   No decimals in the main UI: false precision invites over-trust.
5. **Uncalibrated state.** Until enough local outcomes exist for a scenario, the band shows as `uncalibrated` and F5
   treats it as low for the purpose of blocking `CLOSE`.
6. **Per-segment calibration.** Calibrated separately by alert scenario family, and checked across customer segments and
   jurisdictions as part of fairness testing.
7. **Monitoring.** Expected calibration error, Brier score and band-level agreement are tracked continuously; drift
   beyond tolerance is a key risk indicator and can trip the kill switch for the affected scenario.
8. **Abstention.** Low confidence leads to `INSUFFICIENT_EVIDENCE` with an explicit list of what would resolve it.
   Abstention rate is itself a monitored metric: too high and the tool is useless, too low and it is over-claiming.
9. **The calibrator is a model.** It is small, statistical, versioned, pinned in `VersionPins`, and belongs in the model
   inventory alongside the LLM configuration.

---

## 20. Testing hooks the graphs must expose

Detail is in `docs/synthetic-data-and-evals.md`; the graph design must make these possible:

- Every node is an async function over typed state and ports, so it can be unit-tested with fake ports.
- `ModelPort` has a record/replay implementation: stored model responses can be replayed to make whole-graph tests
  deterministic and free.
- Guardrail nodes have table-driven tests, including adversarial cases, and property tests for G7 (the final disposition
  is never less cautious than the proposed one).
- Graph structure tests assert, from the compiled graph, that no path reaches `persist_recommendation` without passing
  G5, G6, G7 and G8, and that no tool node is reachable without G2.
- Interrupt tests use `update_state(..., as_node=...)` on fresh threads to start from a chosen point
  ([Time travel](https://docs.langchain.com/oss/python/langgraph/use-time-travel)).
- State invariants (no raw PII, no secrets, size ceiling) are asserted after every super-step in test builds.

---

## 21. Unverified items and spike list

| # | Item | Why it matters | Action in Phase 0 |
|---|---|---|---|
| 1 | Status of `stream_events(version="v3")` (beta or stable) | Might simplify the stream adapter | Read the 1.2 release notes on GitHub; stay on `astream` v2 meanwhile |
| 2 | `DeltaChannel` maturity and interaction with pruning | Checkpoint size on long investigation sessions | Measure checkpoint size with our state before considering it |
| 3 | `RetryPolicy` backoff field names (`initial_interval`, `backoff_factor`, jitter) on 1.2.x | Configuration detail | Confirm in the API reference |
| 4 | Encrypted checkpoint key rotation | Security operations | Prototype; otherwise rely on database encryption plus short retention |
| 5 | Store TTL support | Not used in v1; relevant only if agent memory is ever introduced | None now |
| 6 | Checkpoint pruning API surface in `langgraph-checkpoint-postgres` beyond `adelete_thread` | Retention job design | Confirm in package source |
| 7 | AG-UI 1.0 release date (sources give 17 to 30 September 2026), governance model, and the exact state of the LangGraph integration | Dependency risk | Read the specification and SDK source; keep our adapter independent of the CopilotKit runtime |
| 8 | Licences of CopilotKit, assistant-ui and Vercel AI SDK, checked against their repositories rather than secondary sources | Licence compatibility | Verify in `docs/licence-analysis.md` |
| 9 | Licence terms of LangGraph Agent Server / platform components | We do not plan to use them; confirm nothing we depend on pulls them in | Dependency audit |
| 10 | Local-model latency targets | Sizing for air-gapped deployments | Benchmark candidate models on the golden set |
| 11 | Whether provider-native structured output is available on every admitted model, including local ones | Determines how often the tool-call strategy and repair loop are used | Part of model admission testing |
| 12 | Legal sufficiency of the tipping-off linter and of RFI wording rules per jurisdiction | Regulatory exposure | Professional review |
