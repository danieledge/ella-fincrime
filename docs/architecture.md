# Reference Architecture

Status: draft for review, 2026-12-06. Nothing is built yet. This document is the engineering reference for the
platform (working name ELLA). It is one of a set; it deliberately does not repeat the detail owned by:

- [agent-graphs.md](agent-graphs.md): the four LangGraph graphs, state schemas, nodes, interrupts, citation checker.
- [plugin-framework.md](plugin-framework.md): connector SDK, manifest schema, sandboxing, MCP bridge, read-only enforcement.
- [data-model-and-semantic-layer.md](data-model-and-semantic-layer.md): canonical model, mapping files, query planning.
- [privacy-llm-boundary.md](privacy-llm-boundary.md): PII vault, model tiers, provider abstraction, prompt-injection defences.
- [security-secrets.md](security-secrets.md): secrets, AuthN/Z, ethical walls, tipping-off safeguards, audit integrity.
- [ui-ux.md](ui-ux.md): workbench screens, view-spec catalogue, front-end libraries.
- [synthetic-data-and-evals.md](synthetic-data-and-evals.md) and [model-risk-governance.md](model-risk-governance.md): evaluation and MRM.
- [self-discovery.md](self-discovery.md): how the platform discovers schemas and sources at a new site.
- [tm-knowledge-onboarding.md](tm-knowledge-onboarding.md): how knowledge of a firm's TM rules and scenarios is brought in.
- [typologies-and-indicator-packs.md](typologies-and-indicator-packs.md): typology library, indicator packs and the adjudication rubric.

Conventions: **Fact** means a cited, checked statement. **Judgement** means the lead architect's opinion.
`[UNVERIFIED]` marks anything that could not be confirmed from a primary source on the date above.
All numeric targets in sections 14 and 16.4 are judgement: design targets to be measured in Phase 0.

## Table of contents

1. [Architecture in one page](#1-architecture-in-one-page)
2. [Why a Python backend](#2-why-a-python-backend)
3. [LangGraph and LangChain: versions, deprecations, licensing, and how thin](#3-langgraph-and-langchain-versions-deprecations-licensing-and-how-thin)
4. [System context (C4 level 1)](#4-system-context-c4-level-1)
5. [Containers (C4 level 2) and service responsibilities](#5-containers-c4-level-2-and-service-responsibilities)
6. [Components of the API and worker (C4 level 3)](#6-components-of-the-api-and-worker-c4-level-3)
7. [Key flows](#7-key-flows)
8. [API design: REST plus SSE](#8-api-design-rest-plus-sse)
9. [The platform's own store](#9-the-platforms-own-store)
10. [Handles, summaries and the DuckDB workspace](#10-handles-summaries-and-the-duckdb-workspace)
11. [Background jobs and durable execution](#11-background-jobs-and-durable-execution)
12. [Caching](#12-caching)
13. [Deployment topologies](#13-deployment-topologies)
14. [Performance targets, capacity and cost model](#14-performance-targets-capacity-and-cost-model)
15. [Multi-tenancy](#15-multi-tenancy)
16. [Observability](#16-observability)
17. [Failure modes and graceful degradation](#17-failure-modes-and-graceful-degradation)
18. [Testing strategy](#18-testing-strategy)
19. [Monorepo layout](#19-monorepo-layout)
20. [CI/CD pipeline](#20-cicd-pipeline)
21. [Supply-chain security](#21-supply-chain-security)
22. [Documentation site](#22-documentation-site)
23. [Architecture decision records](#23-architecture-decision-records)
24. [Challenges to baseline decisions](#24-challenges-to-baseline-decisions)
25. [Open items and things not verified](#25-open-items-and-things-not-verified)

---

## 1. Architecture in one page

The platform is a read-only investigation workbench. An analyst opens an alert or starts an investigation; agent graphs
gather evidence from source systems through out-of-process connectors, analyse it with deterministic engines, and
produce a cited recommendation that a human may accept, override or ignore. The human then acts in the source systems
by hand. The platform never does.

Eight properties define the architecture. Each is enforced by structure; none relies on prompt wording.

| # | Property | Structural enforcement (summary) | Detail |
|---|---|---|---|
| 1 | Read-only towards sources | SDK has read verbs only; connectors hold read-only credentials; per-connector egress allow-list; query validators | [plugin-framework.md](plugin-framework.md) |
| 2 | Writes go only to the platform's own store | One Postgres database and one object-store bucket owned by the platform; no other writable network destination is reachable from any pod | sections 9, 13 |
| 3 | Every claim cites evidence | Immutable evidence ledger; citation-checker node gates every output | section 9, [agent-graphs.md](agent-graphs.md) |
| 4 | Bulk data never enters the LLM context | Tools return handles and compact summaries; analysis runs in DuckDB and graph libraries | section 10 |
| 5 | The LLM never sees raw identities unless policy allows | Tokenisation gateway is the only path to any model | [privacy-llm-boundary.md](privacy-llm-boundary.md) |
| 6 | Any recommendation can be replayed | Run manifest pins model, prompts, packs, connector and mapping versions; evidence is snapshotted | sections 9, 11 |
| 7 | Tamper-evident audit | Append-only, hash-chained audit events with periodic external anchoring | section 9, [security-secrets.md](security-secrets.md) |
| 8 | Few moving parts | Mandatory runtime dependencies are PostgreSQL, an object store (or filesystem) and an OIDC provider. Everything else is optional | sections 11, 13 |

Judgement: property 8 matters more than it looks. A bank's change-approval and third-party-risk process is paid per
component. A design that needs a message broker, a cache cluster, a vector database, a graph database and a workflow
engine before it can triage one alert will spend a year in architecture review. The baseline here runs on Postgres.

---

## 2. Why a Python backend

**Recommendation: Python 3.12 or later, FastAPI, asyncio throughout, with native-code engines for anything heavy.**

| Criterion | Python | TypeScript (LangGraph.js) | JVM (Java/Kotlin) |
|---|---|---|---|
| LangGraph maturity | Reference implementation; current release line 1.2.x on PyPI (checked 2026-12-06 with `pip index versions langgraph`) | Maintained in parallel; v1 documented for both languages ([LangGraph v1 notes](https://docs.langchain.com/oss/javascript/releases/langgraph-v1)) | No LangGraph; would mean a different framework and break the brief |
| Analytics engines the design relies on | DuckDB, Polars/pandas, NetworkX, rustworkx, sqlglot: all native or with their best bindings here | DuckDB bindings exist; graph and data-frame tooling is thinner | Strong, but different stack from the agent runtime |
| PII tooling | Microsoft Presidio is a Python library | Would require a sidecar service | Would require a sidecar service |
| Who must read the code | Model validators, financial-crime data scientists and quants in banks overwhelmingly read Python (judgement) | Front-end engineers | Core-banking engineers |
| Raw performance | Adequate: work is I/O-bound (LLM and connector calls); heavy computation is in DuckDB (C++) and rustworkx (Rust) | Similar | Best, but not the bottleneck |
| One language end to end | No (TypeScript front end) | Yes | No |

Judgement: the decisive factors are the analytics and PII ecosystems and the audience. The platform's distinguishing
feature is that deterministic engines do the analysis and the LLM reasons over summaries; those engines are Python-native
or have their best bindings there. The single-language argument for TypeScript is real but weaker than it seems, because
the connector boundary is gRPC and therefore polyglot anyway: a firm can write a connector in Java or Go without touching
the core (see [plugin-framework.md](plugin-framework.md)).

Costs accepted with Python, and their mitigations:

- **Typing discipline** is opt-in. Mitigation: Pydantic v2 models at every boundary, `pyright` in strict mode as a CI gate,
  and JSON Schema generated from the same models for the front end and the view specs.
- **The GIL and CPU-bound work.** Mitigation: CPU-bound analysis never runs on the event loop; it runs in the analytics
  worker process pool (section 10), inside engines that release the GIL.
- **Packaging and reproducibility.** Mitigation: `uv` with a hash-pinned universal lockfile (section 21).
- **Dependency sprawl in the LLM ecosystem.** Mitigation: the thin-dependency rule in section 3.4, enforced by an import linter.

---

## 3. LangGraph and LangChain: versions, deprecations, licensing, and how thin

### 3.1 Versions (Fact)

- `langgraph` 1.2.25 and `langchain` 1.5.2 are the latest releases on PyPI on 2026-12-06 (checked with `pip index versions`).
- LangGraph v1 was a stability release: "the graph primitives (state, nodes, edges) and the execution/runtime model are
  unchanged" ([What's new in LangGraph v1](https://docs.langchain.com/oss/python/releases/langgraph-v1)).

### 3.2 APIs this design uses, and deprecations to avoid (Fact, with source)

| Area | Current API | Note | Source |
|---|---|---|---|
| Graph definition | `StateGraph`, nodes, edges, conditional edges, subgraphs | Unchanged in v1 | [v1 notes](https://docs.langchain.com/oss/python/releases/langgraph-v1) |
| Prebuilt ReAct agent | `langgraph.prebuilt.create_react_agent` is **deprecated** in favour of `langchain.agents.create_agent` (middleware-based) | We use neither: our graphs are explicit `StateGraph`s. This avoids the deprecation and the dependency on the `langchain` meta-package | [v1 notes](https://docs.langchain.com/oss/python/releases/langgraph-v1), [migration guide](https://docs.langchain.com/oss/python/migrate/langgraph-v1) |
| Human checkpoints | `interrupt()` inside a node; resume by re-invoking with `Command(resume=...)` on the same `thread_id` | The node re-runs from its start on resume, so anything before `interrupt()` must be idempotent. Static `interrupt_before/after` are recommended for debugging only | [Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts) |
| Persistence | Checkpointer passed at `compile(checkpointer=...)`; `thread_id` in `config["configurable"]`; `PostgresSaver`/`AsyncPostgresSaver` for production; `thread_id` under 255 characters | In-memory savers lose state on restart and are for tests only | [Persistence](https://docs.langchain.com/oss/python/langgraph/durable-execution) |
| Durability | `durability` parameter with modes `"exit"`, `"async"`, `"sync"`; replaced the deprecated `checkpoint_during` in v0.6.0 | We run adjudication graphs with `"sync"`; see section 11 | [Durable execution](https://docs.langchain.com/oss/python/langgraph/durable-execution), [`Durability` reference](https://reference.langchain.com/python/langgraph/types/Durability) |
| Streaming | Stream modes `values`, `updates`, `messages`, `custom`, `checkpoints`, `tasks`, `debug`; `get_stream_writer()` for custom payloads; `subgraphs=True` for nested graphs; `version="v2"` (LangGraph 1.1+) returns uniform `StreamPart` dicts with `type`, `ns`, `data` | We standardise on `version="v2"` and translate to our own wire events (section 8) | [Streaming](https://docs.langchain.com/oss/python/langgraph/streaming) |

Other deprecations listed in the v1 migration table include `HumanInterruptConfig` and `ValidationNode`
([migration guide](https://docs.langchain.com/oss/python/migrate/langgraph-v1)); neither is used here.

### 3.3 What is open source and what is not (Fact; needs legal review before release)

| Component | Licence | Consequence for this project |
|---|---|---|
| `langgraph` library, checkpointer libraries, `langchain-core` | MIT | May be bundled. [UNVERIFIED for each sub-package individually; the licence audit in [licence-analysis.md](licence-analysis.md) must check every wheel] |
| `langgraph-api` (the "Agent Server" that provides the hosted-style runs/threads/assistants HTTP API, used by `langgraph dev`) | **Elastic License 2.0** ([PyPI page](https://pypi.org/project/langgraph-api/); latest 0.19.3, 2026-12-03) | **Must not be bundled or depended upon.** ELv2 is outside the permissive set in the baseline |
| Self-hosted LangSmith and Agent Server hosting | Commercial; "an add-on to the Enterprise plan" requiring a licence key ([LangSmith self-hosted docs](https://docs.langchain.com/langsmith/self-hosted)) | Optional external system only. Never required |
| LangSmith (SaaS tracing) | Commercial SaaS | Never default. Sending traces of investigations to a third-party SaaS would breach the privacy design unless a firm deliberately configures it |

Naming: sources in 2026 refer to "Agent Server" and "LangSmith Deployment" rather than "LangGraph Platform". I could not
find a primary source for the date of the rename `[UNVERIFIED]`.

**Consequence (decision):** we write our own thin run server (FastAPI plus a worker) on top of the MIT library. This is
roughly the same surface that `langgraph-api` offers (create run, stream, resume, cancel), but ours is narrower, carries
the platform's authorisation and audit, and has no licence encumbrance. Section 11 specifies it. A commentary piece
reaches the same conclusion about the library/server split ([rvernica, 2026-03](http://rvernica.github.io/2026/03/langchain-license));
treat it as corroboration, not authority.

### 3.4 How thin the LangChain dependency is

Rule set (enforced by `import-linter` contracts in CI):

1. Only the package `caveat.orchestration` may import `langgraph`.
2. Only `caveat.llm.adapters.*` may import `langchain_core` and provider packages (`langchain-anthropic`,
   `langchain-openai`, `langchain-ollama` and similar). Each provider package is an optional extra.
3. The `langchain` meta-package (agents, middleware) is **not** a dependency. Nor is `langchain-community`,
   `langchain-classic`, any vector-store integration, any document loader, or LangSmith.
4. Domain code (evidence ledger, recommendations, indicator packs, policy, semantic layer) imports neither. It depends on
   the platform's own ports: `ChatModelPort`, `ToolPort`, `CheckpointPort`, `RunEventSink`.
5. Tools are defined as plain typed functions with Pydantic input and output models. A small adapter exposes them to
   LangGraph nodes. Tool definitions never import a framework type.
6. The system of record never stores framework objects. Messages, claims and recommendations are persisted in the
   platform's own schemas (section 9). LangGraph checkpoints are operational state: useful for resume and debugging,
   not relied on for audit or replay.

Judgement: this costs perhaps two weeks of adapter code and buys three things. First, a LangChain major-version change
touches two packages, not the codebase. Second, a firm whose MRM team distrusts framework magic can read explicit graphs
and plain tool functions. Third, if LangGraph were ever relicensed, the blast radius is `caveat.orchestration`. The
honest trade-off is that we forgo `create_agent` middleware (summarisation, human-in-the-loop helpers) and must build the
equivalents as explicit nodes, which is what the governance requirements would force anyway.

---

## 4. System context (C4 level 1)

```mermaid
flowchart TB
    analyst["Analyst / investigator"]
    qa["QA reviewer, MLRO / nominated officer"]
    admin["Platform admin, connector author"]
    mrm["Model validator / auditor"]

    subgraph firm["Deploying firm's perimeter"]
        platform["Investigative assistant platform<br/>(read-only, advisory)"]
        idp["Identity provider<br/>OIDC / SAML"]
        secrets["Secret manager<br/>OpenBao / Vault / cloud"]
        subgraph sources["Source systems (read-only access)"]
            tm["TM platform<br/>(alert feed)"]
            er["Entity-resolution /<br/>network-analytics platform"]
            cm["Case manager"]
            idx["Search-index store"]
            wh["SQL warehouse / data lake"]
            scr["Screening / watchlists"]
            kyc["KYC / CDD system"]
            docs["Documents, adverse media"]
            ots["Order / trade / settlement stores"]
        end
        localllm["Local model server (tier T0)"]
        siem["SIEM / log archive"]
    end

    cloudllm["Cloud LLM provider (tiers T1 / T2)<br/>optional, tokenised traffic only"]

    analyst --> platform
    qa --> platform
    admin --> platform
    mrm --> platform
    platform -- "authenticates users" --> idp
    platform -- "fetches short-lived read-only credentials" --> secrets
    platform -- "read verbs only" --> sources
    platform -- "raw or tokenised prompts per policy" --> localllm
    platform -. "tokenised prompts via egress proxy" .-> cloudllm
    platform -- "audit events, telemetry" --> siem
    analyst -. "acts by hand; copy / paste of drafts" .-> cm
```

Points a reviewer should note:

- The only arrow from the platform to the case manager is a read. The dotted arrow from the analyst to the case manager
  is a human with a keyboard. There is no API path by which a recommendation becomes a case action.
- The cloud LLM is optional and sits outside the perimeter; a deployment can run with tier T0 only (section 13.3).
- The platform emits to the SIEM; it does not read from it in the baseline.

---

## 5. Containers (C4 level 2) and service responsibilities

```mermaid
flowchart LR
    browser["Web workbench<br/>React SPA"]

    subgraph edge["Edge"]
        gw["Ingress / API gateway<br/>TLS, OIDC, rate limits"]
        static["Static web server"]
    end

    subgraph core["Core services"]
        api["API service<br/>FastAPI: REST + SSE"]
        worker["Agent worker<br/>LangGraph run executor"]
        analytics["Analytics worker<br/>DuckDB + graph engines"]
        llmgw["LLM gateway<br/>tokenisation + provider port"]
        vault["PII vault service"]
        policy["Policy engine<br/>OPA sidecar"]
        connhost["Connector host<br/>registry, broker, validators"]
    end

    subgraph connectors["Connector pods (one per configured source)"]
        c1["search-index connector"]
        c2["TM-alert-feed connector"]
        c3["ER / graph connector"]
        c4["case-manager read connector"]
        c5["other connectors, MCP bridge"]
    end

    subgraph state["Platform-owned state"]
        pg[("PostgreSQL")]
        obj[("Object store<br/>evidence snapshots, Parquet")]
    end

    egress["Egress proxy<br/>allow-list"]
    otel["OpenTelemetry collector"]

    browser --> gw
    gw --> static
    gw --> api
    api --> pg
    api --> policy
    api --> vault
    api -- "enqueue run, read run events" --> pg
    worker --> pg
    worker --> connhost
    worker --> analytics
    worker --> llmgw
    worker --> policy
    llmgw --> vault
    llmgw --> egress
    connhost -- "gRPC, mTLS" --> connectors
    connectors --> egress
    analytics --> obj
    connhost --> obj
    api --> obj
    core --> otel
    connectors --> otel
```

### 5.1 Responsibilities

| Container | Responsibility | Explicitly does not | Scales by |
|---|---|---|---|
| **Web workbench** | Investigation UI; renders typed view specs; rehydrates tokens for authorised users via the API; draft-narrative export | Call any source system or LLM directly; hold credentials | n/a (static) |
| **Ingress / gateway** | TLS termination, OIDC session validation (or pass-through to API), request size limits, rate limits, security headers | Business authorisation (that is the API plus policy engine) | Replicas |
| **API service** | REST resources, SSE fan-out of run events, authorisation checks, rehydration endpoint, feedback capture, read access to evidence | Run agent graphs in-process; call LLMs; call connectors for agent work | Replicas (stateless) |
| **Agent worker** | Claims run jobs; executes LangGraph graphs; calls tools; writes evidence, claims, recommendations and run events | Serve HTTP to browsers; hold source credentials (connectors do) | Replicas; queue depth |
| **Analytics worker** | Sandboxed DuckDB sessions per investigation; graph algorithms; profile and summarise datasets; execute validated SQL | Reach the network (no egress at all); see secrets | Replicas; CPU/memory |
| **Connector host** | Connector registry and health; manifest verification; capability checks; query validation; result-size enforcement; evidence snapshotting; semantic-layer mapping | Contain vendor-specific code (that lives in connector pods) | Replicas |
| **Connector pods** | Speak the source system's protocol with read-only credentials; translate SDK read verbs into native queries | Expose any write verb; reach any host not in their manifest allow-list | One deployment per source |
| **LLM gateway** | The single route to any model: applies tokenisation policy, model-tier routing, budgets, timeouts, retries, fallbacks, prompt-injection wrappers, provider adapters; records usage | Let a caller bypass tokenisation; log prompt bodies outside the audit store | Replicas |
| **PII vault service** | Token issue and lookup per investigation; rehydration for authorised principals; key management integration | Expose bulk export; serve the LLM gateway any raw value it did not already hold | Replicas; Postgres |
| **Policy engine** | Rego policy decisions: who may see which investigation, which field may reach which model tier, which tool is allowed in which graph | Store data | Sidecar per pod |
| **PostgreSQL** | System of record (section 9), job queue, run-event log, LangGraph checkpoints | Hold secrets or raw credentials | Vertical, read replicas |
| **Object store** | Immutable evidence snapshots and Parquet datasets, exports | Be publicly reachable | n/a |
| **Egress proxy** | Only path out of the namespace; per-identity allow-lists | Permit a destination not declared in a manifest or provider configuration | Replicas |
| **OTel collector** | Receives traces, metrics and logs; scrubs and forwards | Forward prompt or evidence bodies | Replicas |

Judgement on service granularity: this is eight deployable units plus connectors. For the evaluation stack the API,
connector host, LLM gateway and PII vault run as one process with module boundaries (a "modular monolith"), and the split
shown above is a Helm value. The boundaries that must be separate processes from day one are the ones that are security
boundaries: connector pods (untrusted third-party code, own credentials, own egress), the analytics worker (executes
model-influenced SQL, no network) and the LLM gateway in any deployment that uses a cloud model (sole holder of provider
credentials and sole pod with provider egress).

---

## 6. Components of the API and worker (C4 level 3)

```mermaid
flowchart TB
    subgraph apisvc["API service"]
        routers["REST routers"]
        sse["SSE stream endpoint"]
        authz["AuthZ middleware<br/>(calls policy engine)"]
        rehyd["Rehydration facade<br/>(calls PII vault)"]
        inv["Investigation service"]
        evq["Evidence query service"]
        fb["Feedback service"]
        exp["Draft export service"]
        aud["Audit writer"]
    end

    subgraph wrk["Agent worker"]
        claim["Job claimer / leaser"]
        runner["Run executor<br/>(LangGraph, durability=sync)"]
        graphs["Graph registry<br/>triage, investigate, hunt, narrative"]
        tools["Tool layer<br/>typed functions"]
        ledger["Evidence ledger client"]
        cite["Citation checker"]
        emit["Run-event emitter"]
        manifest["Run manifest builder<br/>(version pinning)"]
    end

    subgraph ports["Ports (interfaces owned by the platform)"]
        p1["ChatModelPort"]
        p2["ConnectorPort"]
        p3["AnalyticsPort"]
        p4["CheckpointPort"]
        p5["PolicyPort"]
        p6["JobQueuePort"]
    end

    routers --> authz
    routers --> inv
    routers --> evq
    routers --> fb
    routers --> exp
    sse --> authz
    inv --> aud
    fb --> aud
    exp --> aud
    evq --> rehyd

    claim --> runner
    runner --> graphs
    graphs --> tools
    tools --> ledger
    graphs --> cite
    runner --> emit
    runner --> manifest
    tools --> p2
    tools --> p3
    graphs --> p1
    runner --> p4
    tools --> p5
    claim --> p6
```

Component notes:

- **Tool layer.** Every tool is a typed function that (a) asks the policy port whether this tool is allowed for this
  graph, user and investigation, (b) calls the connector or analytics port, (c) records an evidence item, and (d) returns
  a handle plus summary. Steps (a) and (c) are in a shared wrapper, so a tool author cannot forget them.
- **Run manifest builder.** At run start it records the exact versions in force: graph version, prompt bundle hash,
  indicator-pack versions, model identifier and parameters, connector versions, mapping versions, policy bundle hash,
  platform build digest. The manifest hash is stored on the recommendation and makes replay possible (section 9.4).
- **Run-event emitter.** Translates LangGraph `StreamPart`s and tool-layer events into the platform's wire events and
  appends them to the `run_event` table. The SSE endpoint reads that table. The browser connection and the run are
  therefore decoupled: closing the tab does not cancel an adjudication, and reconnecting replays from the last event ID.

---

## 7. Key flows

### 7.1 Open alert to triage recommendation

```mermaid
sequenceDiagram
    autonumber
    actor A as Analyst
    participant UI as Web workbench
    participant API as API service
    participant PE as Policy engine
    participant PG as PostgreSQL
    participant W as Agent worker
    participant CH as Connector host
    participant C as Connector pod
    participant AN as Analytics worker
    participant LG as LLM gateway
    participant PV as PII vault
    participant M as Model

    A->>UI: Open alert from queue
    UI->>API: POST /investigations {alert_ref}
    API->>PE: may user open this alert? (need-to-know, walls)
    PE-->>API: allow
    API->>PG: insert investigation, run (queued), audit event
    API-->>UI: 201 {investigation_id, run_id}
    UI->>API: GET /runs/{id}/events (SSE)
    W->>PG: claim run (lease), build run manifest
    W->>CH: tm_alert.get(alert_ref)
    CH->>C: gRPC Get (read verb)
    C-->>CH: alert record (native schema)
    CH->>PG: evidence item EV-1 (hash, source, query)
    CH-->>W: handle + mapped summary
    loop Evidence plan (transactions, KYC, screening, network, prior cases)
        W->>CH: search / aggregate / traverse
        CH->>C: validated read query, page limits
        C-->>CH: pages
        CH->>PG: evidence items EV-n; snapshot to object store
        CH-->>W: handles
        W->>AN: profile / indicator computations on handles
        AN-->>W: compact results (stats, flagged rows by ID)
    end
    W->>LG: reasoning request (summaries, evidence IDs)
    LG->>PV: tokenise per policy for target tier
    LG->>M: prompt (tokens, not identities)
    M-->>LG: structured draft: claims + cited evidence IDs
    LG-->>W: validated structured output
    W->>W: citation checker: every claim resolves to evidence
    alt unsupported claims
        W->>LG: repair request (bounded retries)
    end
    W->>W: deterministic guardrails (rubric, tipping-off lint, abstain rules)
    W->>PG: recommendation, claims, view specs, run events
    PG-->>API: new run events (LISTEN/NOTIFY)
    API-->>UI: SSE: steps, view specs, recommendation
    UI->>API: GET /rehydrate (token batch)
    API->>PE: may user see raw values?
    API->>PV: resolve tokens
    API-->>UI: display values (not cached to disk)
    A->>UI: Review evidence, accept or override with reason
    UI->>API: POST /recommendations/{id}/feedback
    API->>PG: feedback row, audit event
    Note over A: Analyst then acts in the case manager by hand
```

Design points embedded in this flow:

1. The run is asynchronous from the first request. The UI subscribes to events; it does not hold a long request open.
2. Connectors are called by the connector host, never by graph code directly, so validation, size limits, mapping and
   evidence capture cannot be skipped.
3. The model sees summaries and tokens. Rehydration happens on a separate, authorised path from API to browser.
4. Guardrails after the model are deterministic and can only make the output more conservative (downgrade to
   `INSUFFICIENT_EVIDENCE`, strip a claim, block an export). They cannot invent a recommendation.
5. In shadow mode steps 30 onwards are suppressed for analysts: the recommendation is stored and later compared with the
   human disposition read from the case manager (see [model-risk-governance.md](model-risk-governance.md)).

### 7.2 Analyst pivot on the graph

The analyst expands an entity on the link-analysis canvas. This path is deliberately **not** an agent run: it is a
direct, deterministic tool invocation, so that exploration is fast, cheap and reproducible, and so that the workbench
remains useful when every model is switched off.

```mermaid
sequenceDiagram
    autonumber
    actor A as Analyst
    participant UI as Web workbench
    participant API as API service
    participant PE as Policy engine
    participant CH as Connector host
    participant C as ER / graph connector
    participant AN as Analytics worker
    participant PG as PostgreSQL
    participant PV as PII vault

    A->>UI: Expand node (1 hop, counterparties, last 12 months)
    UI->>API: POST /investigations/{id}/tools/graph.expand {node, hops, filters, limit}
    API->>PE: allowed? (tool, investigation, walls on neighbours)
    PE-->>API: allow with obligations (max 500 nodes, mask walled entities)
    API->>CH: traverse(node, hops=1, limit=500)
    CH->>C: gRPC Traverse (read verb, cursor)
    C-->>CH: nodes + edges page(s), total count estimate
    CH->>PG: evidence item EV-k (query, hash)
    CH-->>API: handle + graph fragment
    API->>AN: merge into investigation graph; recompute degree, components
    AN-->>API: fragment + metrics, truncated flag
    API->>PV: resolve display labels for this user
    API-->>UI: 200 {view_spec: graph_delta, evidence_id, truncated, next_cursor}
    UI-->>A: Animated merge; "showing 500 of ~3,200 - refine or load more"
    opt Analyst asks the assistant about the new neighbourhood
        UI->>API: POST /investigations/{id}/runs {graph: investigate, focus: handle}
        Note over API: Normal agent run as in 7.1; the pivot result is already evidence
    end
```

Both analyst-initiated and agent-initiated retrievals create evidence items. The ledger therefore records what the human
looked at as well as what the agent looked at, which is what a QA reviewer needs.

---

## 8. API design: REST plus SSE

### 8.1 Style

- Resource-oriented REST over HTTPS, JSON bodies, OpenAPI 3.1 generated from the FastAPI and Pydantic models and
  published with the docs. The TypeScript client and Zod validators are generated from the same schema; the build fails
  if the generated client is stale.
- Versioned under `/api/v1`. Breaking changes require `/v2`; additive changes do not.
- Every mutating request takes an `Idempotency-Key`. "Mutating" here always means the platform's own store.
- Cursor pagination everywhere (`?cursor=…&limit=…`), never offset. Server-enforced maximum `limit`.
- Errors use RFC 9457 problem details ([RFC 9457](https://www.rfc-editor.org/rfc/rfc9457)) with a stable `type` URI and
  a `trace_id`.
- No endpoint returns raw identities unless the route is on the rehydration path and the policy engine has allowed it.
  Default representations carry tokens.

### 8.2 Resource map (illustrative, not exhaustive)

| Resource | Methods | Purpose |
|---|---|---|
| `/alerts` | GET | Read-through listing of TM alerts visible to the user (served from the alert-feed connector, mapped) |
| `/investigations` | GET, POST | Create or list investigations (the platform's own container for work on an alert or a hunt) |
| `/investigations/{id}` | GET, PATCH | Title, notes, tags, status of the platform's own record only |
| `/investigations/{id}/runs` | GET, POST | Start an agent run (`graph`: triage, investigate, hunt, narrative) |
| `/runs/{id}` | GET | Run status, manifest hash, cost, timings |
| `/runs/{id}/events` | GET (SSE) | Event stream, resumable with `Last-Event-ID` |
| `/runs/{id}/resume` | POST | Answer an interrupt (human checkpoint) |
| `/runs/{id}/cancel` | POST | Cooperative cancel |
| `/investigations/{id}/tools/{tool}` | POST | Direct deterministic tool call (pivot, filter, aggregate, path-find) |
| `/investigations/{id}/evidence` | GET | Evidence ledger for the investigation |
| `/evidence/{id}` | GET | One evidence item: metadata, summary, link to snapshot |
| `/evidence/{id}/rows` | GET | Paged rows of a dataset evidence item (Arrow or JSON) |
| `/investigations/{id}/recommendations` | GET | Recommendations with claims and citations |
| `/recommendations/{id}/feedback` | POST | Accept, override (with reason code and free text), or mark not reviewed |
| `/recommendations/{id}/replay` | POST | Re-execute from the run manifest and evidence snapshots; returns a diff (validator role) |
| `/investigations/{id}/board` | GET, PUT | Evidence board / notebook state |
| `/investigations/{id}/narrative-drafts` | GET, POST | Draft narratives; export is watermarked "DRAFT - not filed" |
| `/rehydrate` | POST | Batch token to display-value resolution, policy-checked, never cacheable |
| `/saved-searches`, `/views` | CRUD | User artefacts in the platform's own store |
| `/admin/connectors`, `/admin/mappings`, `/admin/models`, `/admin/packs`, `/admin/policies` | GET, POST (propose), POST approve | Configuration under change control; four-eyes approval is a separate call by a different principal |
| `/audit/events` | GET | Audit query (auditor role); `/audit/verify` returns chain verification status |
| `/healthz`, `/readyz`, `/metrics` | GET | Operations |

There is no endpoint whose effect is on a source system. That statement is testable: a CI contract test walks the OpenAPI
document and the connector SDK's protobuf service definitions and fails if a verb outside the read set appears
([plugin-framework.md](plugin-framework.md)).

### 8.3 Streaming: SSE versus WebSocket

| Criterion | SSE (`text/event-stream`) | WebSocket |
|---|---|---|
| Direction needed | Server to client streaming, with client commands as ordinary POSTs: matches the workload | Full duplex: more than needed |
| Bank proxies, WAFs, DLP inspection | Plain HTTP; passes almost everywhere; inspectable | Upgrade is frequently blocked or needs exceptions (judgement from experience) |
| Resume after disconnect | Built into the protocol with `Last-Event-ID`; maps directly to our `run_event.seq` | Must be hand-built |
| AuthN | Same cookie or bearer as every other request | Token on upgrade; revocation mid-stream is awkward |
| Back-pressure, binary frames | Weak; text only | Better |
| HTTP/2 multiplexing | Yes, removes the six-connection limit of HTTP/1.1 | Separate connection |
| Protocol alignment | AG-UI's reference transport is HTTP plus SSE ([AG-UI repository](https://github.com/ag-ui-protocol/ag-ui)) | Listed as a possible transport |

**Decision: SSE for all agent and progress streams; POST for all client commands; no WebSocket in v1.** Reconsider only
if multi-user live co-editing of an evidence board becomes a requirement, in which case add a separate collaboration
channel and leave the run stream alone.

Operational requirements for SSE: HTTP/2 at the ingress; proxy buffering disabled for the events route; a heartbeat
comment every 15 seconds; idle timeout at the ingress of at least 10 minutes; streams are per run and authorised on
connect and re-checked on a timer so that a revoked session stops receiving events.

### 8.4 Wire events and AG-UI

**Fact:** AG-UI is MIT-licensed, declares a stable 1.0 specification with event families for runs and steps, text
messages, tool calls, state snapshots and deltas, reasoning, activity, sub-agents and custom passthrough, and ships a
Python package `ag-ui-protocol` ([AG-UI repository](https://github.com/ag-ui-protocol/ag-ui)). LangChain documents an
AG-UI integration whose adapter expects the graph to be served by a LangGraph server
([LangChain AG-UI docs](https://docs.langchain.com/oss/python/deepagents/ag-ui)).

**Decision:** adopt the AG-UI 1.0 event vocabulary and envelope on our own SSE endpoint, emitted by our own run-event
emitter. Do not adopt the LangGraph-server-based adapter (it implies `langgraph-api`, section 3.3). Do not make
CopilotKit or any UI runtime a dependency of the core; the front end may use one behind its own adapter
(see [ui-ux.md](ui-ux.md)).

Mapping (to be confirmed by a Phase 0 spike):

| Platform concept | AG-UI event | Notes |
|---|---|---|
| Run lifecycle | `RUN_STARTED`, `RUN_FINISHED`, `RUN_ERROR` | `RUN_FINISHED` carries interrupt payload when the graph is waiting on a human |
| Graph node progress | `STEP_STARTED`, `STEP_FINISHED` | Node name and human-readable label |
| Assistant prose | `TEXT_MESSAGE_*` | Tokenised; the UI rehydrates |
| Tool activity | `TOOL_CALL_START/ARGS/END/RESULT` | Result is handle plus summary, never rows |
| Investigation state | `STATE_SNAPSHOT`, `STATE_DELTA` | JSON Patch deltas of the UI-visible state projection only |
| Typed view spec | `CUSTOM` with `name: "view_spec"` | Body validated against the view-spec JSON Schema before emission |
| Evidence recorded | `CUSTOM` with `name: "evidence"` | Drives citation chips |
| Recommendation | `CUSTOM` with `name: "recommendation"` | Final, after citation check and guardrails |

Judgement: using a published vocabulary costs little and means third-party front ends and test tools can consume the
stream. Carrying our two most important payloads as `CUSTOM` events is slightly unsatisfying; if AG-UI's activity or
generative-UI events prove a better fit in the spike, switch. The view-spec schema is ours either way.

---

## 9. The platform's own store

### 9.1 Principles

1. **PostgreSQL is the system of record.** One database, several schemas, row-level security on every tenant-scoped table.
2. **Append-only where it matters.** Evidence items, claims, recommendations, feedback and audit events are never updated
   or deleted by application code. The application role has `INSERT` and `SELECT` on those tables and nothing else;
   retention deletion is a separate, audited, privileged job (see [security-secrets.md](security-secrets.md)).
3. **Large payloads go to the object store**, addressed by content hash. Postgres holds metadata and the hash.
4. **Persisting a recommendation is not workflow.** A recommendation row has no status that drives anything in a source
   system. It has no assignee, no SLA, no queue semantics. The case manager remains the only system of workflow.
5. **Framework objects are not the record** (section 3.4, rule 6).

### 9.2 Schema outline

```mermaid
erDiagram
    TENANT ||--o{ INVESTIGATION : owns
    INVESTIGATION ||--o{ RUN : has
    INVESTIGATION ||--o{ EVIDENCE_ITEM : collects
    INVESTIGATION ||--o{ BOARD_ITEM : contains
    INVESTIGATION ||--o{ NARRATIVE_DRAFT : has
    RUN ||--|| RUN_MANIFEST : pinned_by
    RUN ||--o{ RUN_EVENT : emits
    RUN ||--o{ RECOMMENDATION : produces
    RUN ||--o{ LLM_CALL : makes
    RECOMMENDATION ||--o{ CLAIM : consists_of
    CLAIM }o--o{ EVIDENCE_ITEM : cites
    RECOMMENDATION ||--o{ FEEDBACK : receives
    RECOMMENDATION ||--o{ VIEW_SPEC : illustrated_by
    EVIDENCE_ITEM }o--|| CONNECTOR_VERSION : retrieved_via
    EVIDENCE_ITEM }o--|| MAPPING_VERSION : mapped_by
    RUN_MANIFEST }o--o{ MAPPING_VERSION : pins
    RUN_MANIFEST }o--o{ CONNECTOR_VERSION : pins
    RUN_MANIFEST }o--o{ INDICATOR_PACK_VERSION : pins
    RUN_MANIFEST }o--|| MODEL_ADMISSION : pins
    AUDIT_EVENT }o--|| TENANT : scoped_to
```

| Table | Key columns (outline) | Mutability | Notes |
|---|---|---|---|
| `investigation` | `id`, `tenant_id`, `kind` (alert_triage, investigation, hunt), `subject_refs` (tokens), `source_alert_ref`, `access_scope`, `created_by`, `created_at`, `title`, `state` (open, archived) | Mutable (title, tags, state) | `state` is housekeeping only, not case workflow |
| `evidence_item` | `id` (`EV-` + ULID), `investigation_id`, `kind` (record, dataset, graph_fragment, document, computation), `source_system`, `connector_version_id`, `mapping_version_id`, `query` (normalised, parameterised), `query_hash`, `retrieved_at`, `retrieved_by` (user or run), `content_hash` (SHA-256), `snapshot_uri`, `row_count`, `byte_size`, `truncated`, `classification_max`, `schema` (columns with classification), `summary` (compact, tokenised), `parent_evidence_ids` (for computations) | Append-only | A computation in DuckDB is itself evidence, with the SQL text and the input evidence IDs |
| `claim` | `id`, `recommendation_id`, `ordinal`, `text` (tokenised), `claim_type` (fact, inference, indicator_hit, gap), `evidence_ids[]`, `locators` (row keys, field paths, spans), `support_status` (supported, partially, unsupported), `checker_version`, `indicator_ref` | Append-only | Unsupported claims are stored and flagged, not silently dropped, so validators can measure the rate |
| `recommendation` | `id`, `run_id`, `investigation_id`, `disposition` (enum per baseline 16), `confidence_band`, `rationale` (tokenised), `rubric_version`, `limitations`, `manifest_hash`, `shadow` (bool), `created_at`, `supersedes_id` | Append-only | A re-run creates a new row that supersedes; nothing is overwritten |
| `feedback` | `id`, `recommendation_id`, `user_id`, `decision` (accepted, overridden, partially, not_reviewed), `human_disposition`, `reason_code`, `comment`, `independent_assessment_first` (bool), `time_to_decision_ms`, `created_at` | Append-only | In scope and stored only here. Optionally reconciled later against the disposition read from the case manager |
| `audit_event` | `seq`, `tenant_id`, `occurred_at`, `actor` (user, service, run), `action`, `object_type`, `object_id`, `detail` (structured, no raw PII), `trace_id`, `prev_hash`, `hash` | Append-only, hash-chained | Chain head anchored periodically to an external store; see [security-secrets.md](security-secrets.md) |
| `view_spec` | `id`, `investigation_id`, `run_id` (nullable), `spec_type` (table, timeseries, sankey, graph, map, pivot, comparison, timeline, narrative), `schema_version`, `spec` (JSON), `data_handles[]`, `evidence_ids[]`, `created_by` | Append-only; pinned copies on the board | Specs reference handles, not inline data, above a small size |
| `mapping_version` | `id`, `connector_instance_id`, `version` (semver), `content_hash`, `yaml_uri`, `status` (draft, approved, retired), `proposed_by`, `approved_by`, `approved_at`, `validation_report_uri` | Immutable once approved | LLM-proposed mappings are `draft` until a human approves |
| `connector_version` | `id`, `connector_name`, `version`, `image_digest`, `manifest_hash`, `capabilities`, `signature_verified`, `enabled_by`, `enabled_at` | Immutable | |
| `indicator_pack_version` | `id`, `pack`, `version`, `content_hash`, `status`, approvals | Immutable once approved | |
| `model_admission` | `id`, `provider`, `model_id`, `tier`, `params`, `validation_suite_version`, `results_uri`, `status`, approvals, `expires_at` | Immutable once approved | A model cannot be routed to without an approved, unexpired row |
| `run` | `id`, `investigation_id`, `graph`, `graph_version`, `status`, `requested_by`, `lease_owner`, `lease_expires_at`, `attempt`, `started_at`, `finished_at`, `cost`, `token_counts` | Mutable (status, lease) | Also the job-queue row (section 11) |
| `run_manifest` | `run_id`, `manifest` (JSON), `manifest_hash` | Immutable | Everything needed to replay |
| `run_event` | `run_id`, `seq`, `type`, `payload`, `created_at` | Append-only | Source for SSE; retained per policy, then compacted |
| `llm_call` | `id`, `run_id`, `node`, `model_admission_id`, `prompt_hash`, `prompt_uri` (tokenised body in object store), `response_uri`, `tokens_in/out/cached`, `latency_ms`, `finish_reason`, `tier` | Append-only | Bodies are tokenised and access-controlled; needed for replay and validation |
| `board_item`, `annotation`, `saved_search`, `narrative_draft` | User artefacts | Mutable with history | Drafts carry a watermark flag and export log |
| `pii_token` (separate schema, separate role and key) | `investigation_id`, `token`, `entity_type`, `ciphertext`, `key_ref` | Append-only | Owned by the PII vault service; no other service role can read it |
| LangGraph checkpoint tables | As created by `langgraph-checkpoint-postgres` | Managed by the library | Separate schema; operational state; subject to shorter retention |

### 9.3 Object-store layout

```
s3://<bucket>/<tenant>/<investigation>/
    evidence/<content-hash>.parquet | .json | .bin     immutable, write-once (object lock where available)
    workspace/                                          derived Parquet, safe to rebuild
    llm/<run>/<call>.prompt.json | .response.json      tokenised bodies
    exports/<draft-id>.docx | .md                       watermarked drafts
```

Evidence objects are written once under their hash. Where the object store supports retention locking, it is enabled for
the evidence prefix. The evaluation stack uses a plain filesystem behind the same interface (section 13.1).

### 9.4 Replay

Replay answers the validator's question "why did the system say that on that day, and would it say it again?".

- **Evidence replay (default):** re-execute the graph with the pinned manifest, serving every tool call from the stored
  evidence snapshots (matched by `query_hash`), and every LLM call live against the same model version and parameters.
  Output: a structural diff of disposition, claims and citations. This measures model non-determinism in isolation.
- **Full replay:** as above, but LLM responses are also served from the stored `llm_call` bodies. The result must be
  identical; if not, there is a platform defect. This is a CI test.
- **Fresh re-run:** new retrievals, new evidence, new recommendation that supersedes. This is what an analyst gets when
  they press "re-run"; it is not replay.

LangGraph's own time-travel (state history and forking from a checkpoint) is used by engineers and validators for
debugging and what-if analysis. It is not the audit mechanism, because checkpoints are framework-format state and have a
shorter retention (judgement).

---

## 10. Handles, summaries and the DuckDB workspace

### 10.1 The problem

A single alert can implicate years of transactions across dozens of accounts. An LLM context is the wrong place for
that: it is expensive, it leaks more data than necessary, models are unreliable at arithmetic over long tables, and the
result is not reproducible. The design therefore keeps bulk data out of the model entirely.

### 10.2 The pattern

1. A tool retrieves data through a connector. The connector host streams pages to a Parquet file in the investigation's
   evidence prefix and registers an evidence item.
2. The tool returns a **handle** and a **summary**. The model sees only the summary.
3. To learn more, the model calls deterministic analysis tools on the handle: profile, filter, aggregate, join, time-bucket,
   detect structuring, compute flows, find paths, run an indicator. Each produces a new handle and summary, and a new
   evidence item of kind `computation` whose parents are the inputs.
4. When the model wants the analyst to see data, it emits a view spec that references handles. The browser fetches rows
   by handle through the API (paged, policy-checked, rehydrated), or for exploratory pivoting loads the Parquet into
   DuckDB-WASM locally where policy allows.

Illustrative handle as returned to the model (tokenised, compact):

```yaml
handle: ds_01JF3Q8Z2M
evidence_id: EV-01JF3Q8Z2K
kind: dataset
entity: transaction            # canonical entity from the semantic layer
rows: 48211
truncated: false
time_range: [2025-11-01, 2026-10-31]
columns:
  - {name: txn_id,        type: string,    class: internal}
  - {name: booked_at,     type: timestamp, class: internal}
  - {name: amount,        type: decimal,   class: confidential, stats: {min: 0.5, p50: 420, p99: 9800, max: 250000}}
  - {name: currency,      type: string,    class: internal,     top: [GBP 91%, EUR 7%, USD 2%]}
  - {name: counterparty,  type: token,     class: pii,          distinct: 312}
  - {name: cp_country,    type: string,    class: internal,     top: [GB 88%, AE 5%, TR 3%]}
  - {name: channel,       type: string,    class: internal,     top: [faster_payment 64%, cash_deposit 21%]}
sample_rows: 5                 # five tokenised rows follow, selected deterministically (seeded)
notes: ["21% of rows are cash deposits; 1,104 are between 9,000 and 9,999"]
```

The summary budget is enforced by the tool wrapper: by default at most 1,500 tokens per tool result, at most 10 sample
rows, at most 40 columns described (the rest listed by name). Over-budget summaries are truncated deterministically and
flagged.

### 10.3 Workspace mechanics

- **One workspace per investigation.** A workspace is a set of Parquet files in the object store plus a small catalogue
  in Postgres mapping handles to files and schemas. There is no long-lived DuckDB database file to corrupt or migrate;
  a session attaches Parquet as views on demand. Workspaces are rebuildable from evidence.
- **Analytics worker.** A pool of sandboxed processes. A request names an investigation, a set of handles and an
  operation. The worker opens an in-memory DuckDB, registers the Parquet files as read-only views, runs the operation,
  writes any result to a new Parquet file, and returns a summary. Sessions are short-lived; a warm cache of open sessions
  per investigation is kept for interactive latency.
- **Hardening.** DuckDB is configured so that SQL cannot reach outside the registered views: external access disabled,
  configuration locked, extension auto-install and auto-load off, resource limits set (memory, threads, temp-directory
  size), per DuckDB's guidance on securing it ([Securing DuckDB](https://duckdb.org/docs/stable/operations_manual/securing_duckdb/overview)).
  The process additionally has no network egress (NetworkPolicy), a read-only root filesystem, a seccomp profile and a
  wall-clock timeout. Exact setting names are to be verified against the pinned DuckDB version in Phase 0 `[UNVERIFIED]`.
- **Model-authored SQL.** Preferred path: the model selects from a library of parameterised operations (the "analysis
  verbs"), not free SQL. Escape hatch: free-form SQL is permitted in the open-ended investigation graph only, is parsed
  with `sqlglot` (MIT; [repository](https://github.com/tobymao/sqlglot)) into an AST, must be a single `SELECT` over
  registered views with no table functions, no `COPY`, `ATTACH`, `INSTALL`, `LOAD`, `PRAGMA` or `SET`, and is re-rendered
  from the AST before execution. A workspace contains nothing writable, so the validator is defence in depth, not the
  only control. Query validation for **source systems** is a separate and stricter concern covered in
  [plugin-framework.md](plugin-framework.md).
- **Graph analytics.** The investigation graph is held as node and edge Parquet tables. Algorithms run in the analytics
  worker with rustworkx (Apache-2.0) for performance-sensitive work and NetworkX (BSD-3) for breadth. python-igraph is
  excluded because it is GPL (baseline decision 3). Where a customer's entity-resolution/network-analytics platform can
  compute server-side (paths, communities), the connector's `traverse` and `aggregate` verbs are preferred and the
  in-process engines are used for the investigation-local subgraph only.

### 10.4 Result-size limits

Defaults; all are configuration under change control, and each connector manifest may declare stricter limits.

| Limit | Default | Enforced by | Behaviour at the limit |
|---|---|---|---|
| Connector page size | 1,000 records | Connector host | Cursor continuation |
| Rows materialised per tool call | 250,000 | Connector host | Stop, mark `truncated`, record total estimate; tool suggests narrowing or sampling |
| Bytes materialised per tool call | 256 MB Parquet | Connector host | As above |
| Workspace size per investigation | 5 GB | Analytics worker | Refuse new materialisation; analyst may raise with justification (audited) |
| Wall-clock per connector call | 60 s interactive, 300 s background | Connector host | Cancel, partial result flagged |
| Concurrency and QPS per connector instance | From manifest (for example 4 concurrent, 5 QPS) | Connector host token bucket | Queue, then shed |
| Graph expansion per request | 500 nodes, 2,000 edges | API and connector host | `truncated` with `next_cursor`; UI shows "500 of about N" |
| Rows inline in a view spec | 200 | Emitter | Larger sets referenced by handle |
| Tool-result summary to the model | 1,500 tokens | Tool wrapper | Deterministic truncation |
| Total evidence summaries in one prompt | 12,000 tokens | Graph context builder | Oldest or lowest-relevance summaries replaced by one-line stubs with evidence IDs |
| DuckDB memory per session | 2 GB | Analytics worker | Spill to bounded temp, then fail |
| Analysis operation wall-clock | 30 s | Analytics worker | Cancel |

### 10.5 Sampling

Sampling is explicit and labelled. When a population exceeds the materialisation limit, the tool can request a
connector-side aggregate (preferred, exact) or a sample. Samples are deterministic (seeded by evidence ID), stratified
where the semantic layer names a stratification key (for example channel and month), and the summary states the sampling
fraction. A claim derived from a sample is tagged as such, and the adjudication rubric treats "no indicator found in a
sample" as insufficient to support `CLOSE_FALSE_POSITIVE` (see [typologies-and-indicator-packs.md](typologies-and-indicator-packs.md)). Judgement: silent sampling is one
of the easiest ways for an assistant to produce a confident wrong answer; the label must travel with the number.

---

## 11. Background jobs and durable execution

### 11.1 What needs to run in the background

| Workload | Characteristics |
|---|---|
| Agent runs (all four graphs) | 30 s to several minutes; many external calls; must survive worker restarts; may pause for a human for hours |
| Shadow-mode batch triage | Thousands of alerts overnight; throttled by source-system budgets |
| Hunting sweeps | Scheduled; long; low priority |
| Evaluation and model-admission suites | Batch; reproducible; isolated from production data |
| Housekeeping | Retention, checkpoint compaction, audit-chain anchoring, mapping validation, connector health probes |

### 11.2 Options evaluated

| Option | Licence | Extra infrastructure | Assessment |
|---|---|---|---|
| **LangGraph durable execution** (checkpointer plus `durability`) | MIT | None beyond Postgres | Gives resumable graphs and human interrupts. It is not a job queue: something must still dispatch, lease, retry and schedule runs ([durable execution docs](https://docs.langchain.com/oss/python/langgraph/durable-execution)) |
| **Postgres-native queue** (lease rows with `FOR UPDATE SKIP LOCKED`, `LISTEN/NOTIFY`) behind a `JobQueuePort` | n/a (own code) or Procrastinate (MIT) | None | Smallest footprint; transactional with the system of record (a run row and its job are the same row). Throughput is ample for this workload |
| Procrastinate | MIT ([PyPI](https://pypi.org/project/procrastinate/)) | None (Postgres) | Mature enough, async, periodic tasks; the project states it is looking for additional maintainers ([repository](https://github.com/procrastinate-org/procrastinate)) `[UNVERIFIED: canonical repo URL]`. Good candidate implementation of the port |
| Celery | BSD-3 | Broker (RabbitMQ or Redis/Valkey) | Ubiquitous and well understood in banks; sync-first; adds a broker to approve and operate |
| arq | MIT | Redis | **Excluded.** Maintenance-only mode ([PyPI](https://pypi.org/project/arq)) |
| Dramatiq | LGPL-3.0-or-later ([repository](https://github.com/Bogdanp/dramatiq)) | Broker | **Excluded** by the permissive-only rule |
| taskiq | MIT | Broker | Async-native but its PyPI classifier is still Alpha ([PyPI](https://pypi.org/project/taskiq/)) `[UNVERIFIED: current classifier]`; not for a regulated baseline |
| Temporal | MIT server and SDK ([repository](https://github.com/temporalio/temporal)) `[UNVERIFIED: re-check licence at adoption]` | Temporal cluster with its own datastore | Best-in-class durability and visibility. Heavy to operate; overlaps with LangGraph checkpointing, creating two sources of truth for run state; determinism rules constrain code. Right answer only for firms that already run it |

### 11.3 Decision

**LangGraph durable execution for the inside of a run, plus a Postgres-native job queue for dispatch, behind a
`JobQueuePort`.** No broker and no workflow engine in the baseline.

- Phase 0 spikes Procrastinate as the port implementation against a minimal in-house lease table. Judgement: prefer
  Procrastinate if its maintenance outlook is acceptable at that time, because scheduling, retries and an admin view are
  not worth rewriting; otherwise the in-house implementation is about 300 lines and has no dependency risk.
- Adapters for Celery and Temporal may be contributed later for firms that mandate them. The port is designed so that
  the queue only ever carries a run ID; all state lives in Postgres.

### 11.4 Run executor semantics

- **Dispatch.** `POST /runs` inserts a `run` row with status `queued` in the same transaction as its audit event. Workers
  claim with a lease (`lease_owner`, `lease_expires_at`) and heartbeat it.
- **Durability mode.** Adjudication and narrative graphs run with `durability="sync"`: every super-step is checkpointed
  before the next begins, so a crash loses at most the in-flight step. Exploratory investigation turns may use `"async"`.
  `"exit"` is not used, because it persists only at exit and so gives no mid-run recovery
  ([durable execution docs](https://docs.langchain.com/oss/python/langgraph/durable-execution)).
- **Resume after crash.** A lease that expires makes the run claimable. The new worker resumes from the last checkpoint
  using the same `thread_id` (the run ID). Because a node re-executes from its start, node bodies are written to be
  idempotent: evidence writes are keyed by `(run_id, node, query_hash)`, LLM calls by `(run_id, node, prompt_hash)`, so a
  repeated step reuses the stored result instead of repeating the call. This is the same discipline LangGraph requires
  around `interrupt()` ([interrupts docs](https://docs.langchain.com/oss/python/langgraph/interrupts)).
- **Human checkpoints.** A node calls `interrupt()` with a serialisable payload; the run moves to `waiting_human`, the
  worker releases it, and no compute is held. `POST /runs/{id}/resume` records who answered and enqueues the run, which
  resumes with `Command(resume=...)`. A pending interrupt has an expiry after which the run ends as `expired`; it never
  proceeds by default.
- **Retries.** Per-step retry with jittered backoff for transient connector and model errors; a per-run retry budget;
  after exhaustion the run ends as `failed` with a typed reason, and the UI shows what evidence was gathered. A failed
  run never yields a recommendation.
- **Cancellation.** Cooperative: a flag on the run row checked between steps and passed as a cancellation token to
  in-flight calls.
- **Priorities and fairness.** Three queues: interactive, batch, housekeeping. Weighted claim so that a shadow-mode batch
  cannot starve an analyst. Per-tenant and per-connector concurrency caps so that the platform cannot become a
  denial-of-service against a source system.
- **Scheduling.** Periodic jobs are rows with a next-run time claimed by the same mechanism. No cron container.
- **Checkpoint hygiene.** Checkpoints are compacted after a run reaches a terminal state (keep first, last and interrupt
  points) and deleted on a shorter retention than the record. Checkpoint payloads are JSON-serialised and may contain
  tokenised content only; the state schema forbids raw PII fields (enforced by a schema test).

---

## 12. Caching

Guiding rule: a cache must never widen access, extend retention or damage reproducibility.

| Layer | What | Key | Lifetime | Notes |
|---|---|---|---|---|
| Evidence reuse | A retrieval already made in this investigation | `(investigation, connector instance, mapping version, normalised query hash)` | Life of the investigation, with an "as of" time shown | This is the ledger doing the work of a cache. Re-fetch is explicit ("refresh") and creates new evidence |
| Cross-investigation connector cache | Slow-changing reference lookups (country lists, product codes, public watchlist entries) | Above, plus entitlement-scope hash of the caller | Short TTL from the manifest (default off) | Off by default for anything classified personal. Never used for alert, case or transaction data |
| Schema and catalogue cache | Connector `discover/describe` output (see [self-discovery.md](self-discovery.md)), mapping compilation | `(connector version, mapping version)` | Until version change | In-process plus Postgres |
| Policy decision cache | OPA decisions | `(policy bundle hash, input hash)` | Seconds | Invalidate on bundle change; never cache denials for long |
| Provider-side prompt caching | Stable prompt prefix (system instructions, tool schemas, pack excerpts) | Provider-managed | Provider-managed | Prompts are structured stable-prefix-first to maximise hits. Whether cached prefixes count as retention under a firm's policy is a provider-contract question: needs professional review |
| LLM response cache | Identical `(model admission, prompt hash)` within one run | Run-scoped | Life of the run | Used only for idempotent step retry (section 11.4). **No cross-run or semantic response cache**: an adjudication must be reasoned afresh on its own evidence, and replay is provided by the manifest, not by a cache (judgement) |
| Analytics session cache | Warm DuckDB sessions and computed Parquet | `(investigation, handle set)` | Minutes idle | Rebuildable |
| HTTP | Static assets (immutable, hashed); API responses `no-store` by default | n/a | n/a | Rehydrated values are never cacheable and never written to browser storage |

No Redis-compatible cache is required. Where a firm wants one for scale, Valkey (BSD-3) is the permitted option; Redis
itself moved away from a permissive licence in 2024 and its current licensing must be checked before any use
`[UNVERIFIED: current Redis licence terms]`.

---

## 13. Deployment topologies

### 13.1 Evaluation: Docker Compose

Goal: `docker compose up` on a laptop gives a working demo on synthetic data in under ten minutes, with no licence trap
and no outbound call unless the evaluator supplies a model key.

| Service | Image content | Licence of bundled software | Notes |
|---|---|---|---|
| `web` | Static SPA behind a minimal web server | Permissive | |
| `app` | API, connector host, LLM gateway, PII vault as one process | Project licence | Modular monolith mode |
| `worker` | Agent worker | Project licence | |
| `analytics` | Analytics worker | Project licence; DuckDB MIT | `network_mode: none` |
| `postgres` | PostgreSQL | PostgreSQL Licence | |
| `keycloak` | OIDC provider with a demo realm | Apache-2.0 | Demo users for each role |
| `opa` | Policy engine | Apache-2.0 | |
| `openbao` | Secret manager in dev mode | MPL-2.0 (separate service, not linked) | Demonstrates secret references |
| `mock-tm`, `mock-case-manager`, `mock-screening` | Synthetic source systems | Project licence | See [synthetic-data-and-evals.md](synthetic-data-and-evals.md) |
| `connector-*` | One container per connector class against the mocks and a file drop | Project licence | Same images as production |
| `opensearch` (profile `search`) | Demo search-index store | Apache-2.0 | Optional profile; exercises the search-index connector class |
| `ollama` (profile `local-llm`) | Local model server | MIT ([repository](https://github.com/ollama/ollama)); model weights carry their own licences | Optional; needs RAM or GPU |
| `otel-collector`, `jaeger`, `prometheus` (profile `obs`) | Telemetry | Apache-2.0 | Optional |

Object storage in the evaluation stack is a **local volume behind the storage interface**, not an S3 server. Judgement:
the obvious choice, MinIO, is AGPL-3.0 ([MinIO repository](https://github.com/minio/minio)) and so cannot be bundled
under baseline decision 14; an Apache-2.0 S3 implementation such as SeaweedFS can be offered as an optional profile if S3
semantics need demonstrating `[UNVERIFIED: SeaweedFS licence to be confirmed in the licence audit]`. Similarly, Grafana,
Loki and Tempo are AGPL-3.0 ([Grafana licensing](https://grafana.com/licensing/)) and are documented as optional external
systems, not shipped in the Compose file.

Without a model key and without the `local-llm` profile the stack still runs: the workbench, connectors, evidence ledger
and deterministic tools all work, and agent runs can use recorded model responses for the bundled demo scenarios.

### 13.2 Production: Kubernetes with Helm

```mermaid
flowchart TB
    subgraph cluster["Kubernetes cluster (firm-operated)"]
        subgraph nsweb["ns: ella-edge"]
            ing["Ingress / Gateway API"]
            webp["web pods"]
        end
        subgraph nscore["ns: ella-core (default-deny)"]
            apip["api pods"]
            wrkp["worker pods"]
            chp["connector-host pods"]
            lgp["llm-gateway pods"]
            pvp["pii-vault pods"]
            anp["analytics pods<br/>(no egress)"]
        end
        subgraph nsconn["ns: ella-connectors (default-deny)"]
            cp1["connector A pod<br/>own ServiceAccount"]
            cp2["connector B pod<br/>own ServiceAccount"]
        end
        subgraph nsdata["ns: ella-data"]
            pgp[("PostgreSQL<br/>operator or managed")]
        end
        eg["Egress gateway / proxy<br/>per-identity FQDN allow-list"]
        eso["External Secrets Operator /<br/>secret-manager agent"]
    end
    objs[("Object store")]
    srcs["Source systems"]
    llmext["LLM endpoints<br/>(local T0 in-cluster or external T1/T2)"]

    ing --> webp
    ing --> apip
    apip --> pgp
    wrkp --> pgp
    wrkp --> chp
    wrkp --> anp
    wrkp --> lgp
    lgp --> pvp
    chp --> cp1
    chp --> cp2
    cp1 --> eg
    cp2 --> eg
    lgp --> eg
    eg --> srcs
    eg --> llmext
    apip --> objs
    chp --> objs
    anp --> objs
    eso -.-> nscore
    eso -.-> nsconn
```

Helm chart requirements:

- **Network policy.** Default-deny ingress and egress in every namespace. Explicit allows only for the edges in the
  diagram. The analytics pods have no egress except the object store. Connector pods have egress only to the egress
  gateway, which enforces the allow-list from that connector's manifest (rendered into policy at install time, so the
  manifest and the network control cannot drift). Only the LLM gateway may reach model endpoints. Standard Kubernetes
  `NetworkPolicy` is IP and port based; FQDN allow-listing needs either a CNI that supports it (for example Cilium) or
  the explicit egress proxy, which is the portable default ([Kubernetes NetworkPolicy](https://kubernetes.io/docs/concepts/services-networking/network-policies/)).
- **Pod security.** Namespaces labelled for the `restricted` Pod Security Standard
  ([Pod Security Standards](https://kubernetes.io/docs/concepts/security/pod-security-standards/)): non-root, read-only
  root filesystem, all capabilities dropped, seccomp `RuntimeDefault`, no service-account token mounted unless needed.
- **Identity.** One ServiceAccount per deployment and per connector instance; workload identity to the secret manager;
  mTLS between core services and connectors (service mesh if the firm has one, otherwise certificates from cert-manager).
- **Secrets.** Only references in values files. Material arrives via External Secrets Operator or a secret-manager agent
  ([security-secrets.md](security-secrets.md)).
- **Data services.** PostgreSQL is the firm's choice: managed service, or an operator such as CloudNativePG (Apache-2.0;
  [project](https://cloudnative-pg.io/)). The chart does not embed a database for production.
- **Images.** Referenced by digest, signed, minimal base, non-root (section 21). An `imagePullPolicy` and registry
  override for mirrored registries.
- **Scaling.** HorizontalPodAutoscaler on API (CPU, open SSE streams) and analytics (CPU); worker replicas scale on queue
  depth exposed as a metric (KEDA is an option where the firm already runs it). PodDisruptionBudgets on all.
- **Admission.** Optional policy (Kyverno or Gatekeeper) that only signed images from the release identity may run in the
  platform namespaces.
- **Kill switch.** A single config flag, changeable without redeploy and audited, that stops all model calls
  (the workbench continues in deterministic mode) and a second that stops all connector calls for a named source.

### 13.3 Air-gapped and on-premises

Air-gapped operation is a supported topology from the first release. Many financial-crime environments have no
internet egress at all.

| Concern | Approach |
|---|---|
| Models | Tier T0 only: a local model server (vLLM, llama.cpp server or Ollama) in-cluster on GPU nodes. Model weights are delivered as files with checksums and their own licence review; the platform does not download weights at runtime. Each model still passes model admission before use |
| Images | Each release publishes an OCI image bundle (all images by digest) plus the Helm chart as OCI artefacts, with signatures and attestations. Import with `skopeo` or `oras` into the firm's registry; verify signatures offline against the bundled trust root |
| Building from source inside the perimeter | Python: `uv` with the committed lockfile against an internal index mirror (hash-checked). JavaScript: `pnpm` with the committed lockfile against an internal registry mirror or a pre-fetched store. No post-install network access |
| Front-end assets | No CDN. Fonts, icons, map styles and glyphs are self-hosted in the web image. Base maps via offline vector tiles in a single-file archive served from the object store; a firm without a tile set gets a schematic country-level map |
| Telemetry | No phone-home of any kind, in any topology. No update checks |
| Documentation | Docs site built as a static bundle and shipped in the release |
| Licence-compatible mirroring | The release includes the SBOM and a licence manifest so that the firm's mirror can be populated with exactly the permitted set |
| Time and trust | Signature verification uses bundled Sigstore trust material; firms that cannot accept a public-good transparency log can re-sign into their own PKI on import |
| Sanctions and reference data | Brought in by the firm's own data-transfer process to a file-drop or screening connector; the platform does not fetch lists |

Judgement: the hardest part of air-gapped operation is model quality. Software distribution is a solved problem by comparison. Small local models
are weaker at long structured reasoning and tool use than frontier cloud models. The model-admission suite exists so
that this is measured, not assumed, and the graphs are designed so that deterministic engines carry the analysis and the
model's job is constrained (plan, summarise, weigh, explain). A firm should expect to run fewer free-form features on T0.

---

## 14. Performance targets, capacity and cost model

All figures in this section are design targets or worked assumptions (judgement). Phase 0 must replace them with
measurements; they are stated so that they can be argued with.

### 14.1 Interactive targets

| Interaction | Target (p95) |
|---|---|
| Workbench shell interactive after login | 2.0 s on a corporate laptop, cold cache |
| Open investigation (metadata, board, cached evidence list) | 800 ms |
| Run accepted to first stream event | 1.0 s |
| First model token in the "explain this alert" panel | 3 s cloud tiers; 6 s local tier |
| Direct pivot (graph expand up to 500 nodes) excluding source latency | 400 ms platform overhead |
| DuckDB aggregate or filter on a 1 million row dataset | 500 ms |
| Table scroll over a 250,000 row dataset by handle | 150 ms per page |
| Graph canvas | Smooth interaction at 5,000 nodes; usable overview at 50,000 with WebGL rendering (see [ui-ux.md](ui-ux.md)) |
| Rehydration batch (200 tokens) | 150 ms |

### 14.2 Alert-triage latency budget

Triage is a background run. The target is that a recommendation is ready before an analyst would have finished reading
the alert, and that overnight shadow batches finish.

| Step | Budget (p50) | Budget (p95) | Dominated by |
|---|---|---|---|
| Queue wait (interactive queue) | 1 s | 5 s | Worker capacity |
| Alert fetch and plan | 5 s | 12 s | One connector call, one model call |
| Evidence gathering (6 to 12 retrievals, parallel where budgets allow) | 20 s | 75 s | Source systems |
| Deterministic analysis (profiles, indicators, graph metrics) | 5 s | 20 s | DuckDB, graph engine |
| Reasoning and structured draft (2 to 4 model calls) | 20 s | 60 s | Model |
| Citation check and repair (0 to 2 loops) | 5 s | 30 s | Model, small tier |
| Guardrails, persistence, view specs | 2 s | 5 s | Platform |
| **Total** | **about 60 s** | **about 3.5 min** | |

Hard ceiling: a triage run that exceeds 10 minutes is terminated as `failed: timeout`.

### 14.3 Capacity model

Worker throughput is bounded by concurrency, not CPU, because a run spends almost all of its time waiting on source
systems and models.

- Let `C` be concurrent runs per worker pod (asyncio). Design assumption: `C = 16` for a 2 vCPU, 4 GB pod.
- Let `T` be mean run duration. Assumption: 90 s.
- Throughput per pod is `C × 3600 / T`, about 640 triage runs per hour.
- A firm with 3,000 alerts per day needs, for an 8-hour overnight shadow batch, about 375 runs per hour: one pod, two for
  resilience. Peak interactive use for 100 concurrent analysts is of the same order.

In practice the binding constraints will be, in order: (1) **source-system budgets** (a TM platform or search cluster
that grants the platform 5 QPS caps throughput near 150 to 300 runs per hour regardless of worker count); (2) **model
rate limits or GPU capacity**; (3) analytics-worker memory for large workspaces; (4) Postgres write volume from run
events (batch event inserts; partition `run_event` by day). Workers are the cheapest thing to scale and the least likely
to be the limit.

Postgres sizing assumption: about 300 run events, 15 evidence items, 12 claims and 8 LLM-call records per triage run;
roughly 150 kB of rows per run before compaction, so 3,000 runs per day is under 0.5 GB per day in Postgres and typically
5 to 50 MB of Parquet per run in the object store, dominated by transaction history.

### 14.4 Cost per alert

Token budget assumption for one triage run: 80,000 to 120,000 input tokens across all calls (of which half or more is
repeated stable prefix and eligible for provider prompt caching), and 6,000 to 10,000 output tokens. The reason the
input figure is not millions is the handle pattern in section 10.

Cost formula: `cost = (uncached_in × P_in) + (cached_in × P_cached) + (out × P_out)`.

Worked examples at **illustrative** price points. Prices change frequently and differ by provider and region; the
figures below are placeholders to show the arithmetic and orders of magnitude, not quotations `[UNVERIFIED]`.

| Scenario | Assumed prices per 1M tokens (in / out) | 100k in, 8k out, no caching | With 50% of input cached at one tenth price |
|---|---|---|---|
| Small cloud model for every step | 0.25 / 1.25 | about 0.035 | about 0.024 |
| Frontier cloud model for every step | 3.00 / 15.00 | about 0.42 | about 0.29 |
| Mixed: small model for planning, extraction and citation check (70% of tokens), frontier for adjudication reasoning (30%) | as above | about 0.15 | about 0.10 |
| Local T0 model | No per-token price | GPU amortisation: one 48 GB-class GPU node serving roughly 4 to 8 concurrent runs `[UNVERIFIED: must be benchmarked]`; cost per alert is node cost per hour divided by runs per hour | n/a |

Judgement: at these orders of magnitude, model cost per alert is small against the fully loaded cost of analyst minutes.
The cost risk sits in the tail (runaway loops, oversized contexts) and in unbudgeted hunting sweeps. Controls:
per-run token and currency budgets enforced in the LLM gateway (hard stop, run ends as `failed: budget`), per-tenant
daily budgets, a maximum model-call count per graph, and cost shown on every run.

---

## 15. Multi-tenancy

**Position:** the unit of deployment is one firm. The licence intent forbids offering the platform as a paid hosted
service, so vendor-operated multi-tenant SaaS is not a design target. Multi-tenancy inside a firm is real, though: legal
entities, jurisdictions, business lines, and a group shared-service team serving several of them.

| Model | Isolation | Use when |
|---|---|---|
| **Silo** (recommended across jurisdictions or legal entities) | Separate namespace, database, bucket, encryption keys, connector instances and policy bundle per tenant. Shared: cluster, images, chart | Data-residency or legal-entity separation is required; different model tiers are permitted per jurisdiction |
| **Pool** (acceptable within one legal entity) | One deployment; `tenant_id` on every row; PostgreSQL row-level security with the tenant bound to the session by the API, not supplied by the client; per-tenant object prefix and data key; per-tenant budgets and connector instances | Business units inside one entity |
| **Bridge** | Silo data plane per tenant with a shared, data-free control plane (chart, policy source, pack registry, model-admission results) | A group function wants uniform governance over siloed data |

Rules that hold in every model:

- Tenant context comes from the authenticated principal and is set server-side. No API accepts a tenant identifier from
  the client as authority.
- Row-level security is defence in depth beneath application authorisation; the application role cannot bypass it
  ([PostgreSQL row security](https://www.postgresql.org/docs/current/ddl-rowsecurity.html)).
- An investigation, its evidence, its workspace and its tokens belong to exactly one tenant. Tokens are
  per-investigation, so the same person appearing in two investigations has two unrelated surrogates; cross-investigation
  linking is a deliberate, policy-checked operation, never a side effect.
- Within a tenant, need-to-know and ethical walls are finer-grained than tenancy and are enforced by the policy engine
  on every read ([security-secrets.md](security-secrets.md)).
- Caches, analytics sessions and worker memory are never shared across tenants; an analytics process serves one
  investigation at a time and is recycled.
- Noisy-neighbour control: per-tenant concurrency, queue weights and budgets.

---

## 16. Observability

### 16.1 Principles

1. **OpenTelemetry everywhere**: traces, metrics and logs via OTLP to a collector the firm controls
   ([OpenTelemetry](https://opentelemetry.io/docs/)). The platform is backend-agnostic.
2. **Telemetry is not the audit trail.** Audit lives in Postgres, hash-chained, with its own retention and access model.
   Telemetry is operational, sampled and shorter-lived.
3. **No investigation content in telemetry.** Spans carry IDs, sizes, counts, timings, versions and outcome codes.
   Prompt and evidence bodies stay in the platform's own store. The collector runs an attribute allow-list processor as
   a backstop, and a CI test asserts that no span attribute outside the allow-list is ever set.
4. **One trace per run**, with the trace ID recorded on the run, every evidence item and every audit event, so that an
   engineer can go from a recommendation to the exact sequence of calls.

### 16.2 Signals

| Signal | Content |
|---|---|
| Traces | HTTP request spans; run span with child spans per graph node, tool call, connector call (with connector name and verb), analytics operation, policy decision, tokenisation, model call. Model-call spans follow the OpenTelemetry GenAI semantic conventions for attribute names where they are stable ([GenAI semantic conventions](https://opentelemetry.io/docs/specs/semconv/gen-ai/)) `[UNVERIFIED: stability status of each attribute at build time]` |
| Metrics (RED and USE) | Request rate, errors, duration by route; run counts by graph and terminal status; queue depth and age; step durations; connector latency, errors, throttles and bytes by instance; model latency, tokens, cost, refusals, schema-validation failures, fallbacks by model admission; citation-check failure rate; abstain rate; tokenisation counts by class; policy denials; SSE open streams; DuckDB memory and spill; Postgres pool saturation |
| Governance metrics (KRIs; also in the MRM pack) | Agreement with human disposition by typology and segment; override rate; unsupported-claim rate; replay divergence rate; drift indicators; time-to-decision. Computed from the store, not from telemetry |
| Logs | Structured JSON, trace-correlated, classified; no bodies; secrets and token patterns scrubbed at source and at the collector |
| Audit | Separate (section 9) |

### 16.3 LLM tracing tools

| Tool | Licence (Fact) | Position |
|---|---|---|
| Plain OpenTelemetry to the firm's APM | Apache-2.0 | **Default.** Sufficient for operations |
| Langfuse (self-hosted) | MIT for the core; `ee` directories under a commercial licence requiring a key ([Langfuse open source](https://langfuse.com/docs/open-source)) | **Optional**, recommended for engineering and evaluation environments on synthetic data. Brings its own datastores, so it is a separate system to approve. If used in production it becomes a store of prompt bodies and must be inside the same access, retention and residency controls as the platform's own store |
| Arize Phoenix | Elastic License 2.0 ([repository](https://github.com/Arize-ai/phoenix)) | Optional external tool only; never bundled (baseline decision 14) |
| LangSmith | Commercial SaaS / Enterprise self-host | Not default; never in the evaluation stack |

Judgement: the platform's own `llm_call` table, evidence ledger and replay already provide what an MRM validator needs
(the full reasoning and evidence trace, pinned and reproducible). Third-party LLM observability tools are a developer
convenience. They are not a governance control, and they multiply the places where sensitive prompts live. Keep them out of the
production path unless a firm has a specific reason.

### 16.4 Service-level objectives (initial)

| SLO | Target |
|---|---|
| API availability (non-streaming) | 99.9% monthly |
| Interactive run started within 5 s of request | 99% |
| Triage runs reaching a terminal state within 10 min | 99.5% |
| Runs ending in `failed` for platform reasons (not source or model unavailability) | under 0.5% |
| Audit-chain verification | 100% pass; any failure is a severity-1 incident |
| Full-replay determinism in CI | 100% |

---

## 17. Failure modes and graceful degradation

The governing rule: **fail towards less automation and more transparency, never towards a guess.** A degraded platform
shows the analyst what it could not do.

| Failure | Detection | Behaviour | What the analyst sees |
|---|---|---|---|
| Source system down or throttling | Connector errors, circuit breaker per connector instance | Retry within budget; then continue the run with that source marked unavailable. The rubric forbids `CLOSE_FALSE_POSITIVE` when a mandatory evidence class is missing: the result is `INSUFFICIENT_EVIDENCE` listing the gap | Banner naming the unavailable source; recommendation shows the gap explicitly |
| Source returns partial or truncated data | `truncated` flag on evidence | Claims derived from it are tagged; closure recommendations blocked by rubric | "Based on partial data" marker on affected claims |
| Model provider down or rate-limited | LLM gateway errors | Fallback to another admitted model of the **same or more restrictive tier** only; never fall back to a tier that policy would not allow for that data. If none, the run fails cleanly | Workbench remains fully usable in deterministic mode; assistant panes show "model unavailable" |
| Model returns invalid structure | Schema validation in gateway | Bounded repair attempts, then fail the step | Run failed with reason; evidence gathered so far is kept |
| Citation checker rejects claims | Checker node | Bounded repair loop; unsupported claims removed and logged; if the remaining support is too thin, `INSUFFICIENT_EVIDENCE` | Only supported claims are shown; count of removed claims visible to QA |
| Suspected prompt injection in retrieved content | Detectors and structural checks ([privacy-llm-boundary.md](privacy-llm-boundary.md)) | Content quarantined as data, flagged; the run continues without obeying it; event raised | Flag on the evidence item |
| Worker crash mid-run | Lease expiry | Another worker resumes from the last checkpoint; idempotent steps reuse stored results | Brief pause in the stream; then it continues |
| Browser disconnects | n/a | Run continues; reconnect resumes from `Last-Event-ID` | Stream catches up |
| PII vault unavailable | Health check | **Fail closed**: no model calls (nothing can be tokenised) and no rehydration | Tokens shown instead of names; assistant paused |
| Policy engine unavailable | Health check | **Fail closed**: deny | Access error with reference; no partial access |
| Postgres primary failover | Connection errors | API returns 503 with retry-after; workers pause; no acknowledgement is given for unpersisted writes | Short interruption |
| Object store unavailable | Errors | Retrievals that need snapshots fail; metadata browsing continues | Evidence previews unavailable |
| Audit write failure | Transaction error | The audited action itself is rolled back (audit and action share a transaction) | Action not performed |
| Audit chain verification failure | Scheduled verifier | Severity-1 incident; platform continues read-only for analysts; admin functions frozen | Admin banner |
| Budget exhausted (run or tenant) | Gateway | Hard stop; run fails with reason | Explicit message; no silent downgrade of quality |
| Analytics worker out of memory | Process limit | Operation fails; suggestion to narrow or aggregate at source | Actionable error |
| Kill switch engaged | Config | All model calls refused; deterministic workbench only | Banner |
| Bad release (regression in eval gates detected after deploy) | Ongoing monitoring | Roll back via Helm; recommendations created by the affected build are identifiable by build digest in the manifest and can be bulk-flagged for re-review | QA list of affected recommendations |

---

## 18. Testing strategy

| Layer | Scope | Tools (all permissive) | Gate |
|---|---|---|---|
| Static | Types, lint, import contracts (section 3.4), dead code, licence allow-list, secret scan | pyright, ruff, import-linter; tsc, eslint | Every PR |
| Unit | Pure domain logic: rubric, guardrails, citation locators, tokenisation rules, handle summarisation, SQL validator, policy input builders | pytest, hypothesis (property-based) for validators and tokenisers; vitest | Every PR; coverage floor on domain packages |
| Policy tests | Rego unit tests for every policy; table-driven allow/deny cases including ethical-wall and model-tier matrices | `opa test` | Every PR touching policy |
| Connector contract tests | A conformance kit that any connector must pass: manifest validity, read-verb semantics, pagination, limits, error mapping, cancellation, schema `describe` stability, classification declarations, behaviour under throttling, and a negative suite proving no write is possible with the supplied credentials | pytest-based kit shipped in the SDK; runs against the mocks and, at a firm, against a test instance | Every connector release; required for registry listing (see [plugin-framework.md](plugin-framework.md)) |
| API contract | OpenAPI conformance, backwards-compatibility diff, generated-client freshness, "no write verb" walk | schemathesis (MIT) `[UNVERIFIED licence]`, oasdiff | Every PR |
| Component integration | API, worker, Postgres, object store, mocks; real LangGraph with recorded model responses | pytest with testcontainers | Every PR |
| Graph tests | Each graph against scripted model outputs: happy path, interrupt and resume, crash and resume at every node (fault injection), retry exhaustion, budget stop, citation-repair loop termination | pytest; LangGraph in-memory and Postgres checkpointers | Every PR touching orchestration |
| Replay determinism | Full replay of stored runs yields identical output | Own harness | Nightly and release |
| Golden evaluations | Synthetic alerts with known outcomes: disposition precision and recall, abstain behaviour, citation faithfulness, unsupported-claim rate, consistency across repeated runs, sensitivity to irrelevant attributes (fairness probes) | Own harness (see [synthetic-data-and-evals.md](synthetic-data-and-evals.md)) | Smoke subset on PRs that touch prompts, graphs, packs or model config (recorded and live against a pinned model); full suite nightly and as a release gate with thresholds owned by governance |
| Red-team and prompt-injection | Injected instructions in documents, adverse media, transaction references and connector metadata; exfiltration attempts via view specs and links; tool-misuse attempts; jailbreaks to elicit tipping-off wording | Own corpus plus open tools such as garak (Apache-2.0) and promptfoo (MIT) `[UNVERIFIED licences; confirm in audit]` | Nightly; release gate; mandatory for model admission |
| PII leakage | Canary identities seeded in synthetic data must never appear in any outbound model payload, log line, span or export at tiers T1 and T2 | Egress-capturing proxy in tests | Every PR touching gateway, vault or tools; release gate |
| End-to-end UI | Core journeys: triage review, pivot and path-find, evidence board, override with reason, draft export, keyboard-only operation | Playwright (Apache-2.0; [repository](https://github.com/microsoft/playwright)) | Every PR (smoke); nightly (full, three browsers) |
| Accessibility | Automated WCAG 2.2 AA rule checks on every screen and state, plus scripted keyboard paths; manual screen-reader audit per release | axe-core via Playwright (MPL-2.0 test-time tool, not shipped) | PR gate for automated; release checklist for manual. Automated tools find only a minority of issues; the manual audit is not optional |
| Visual regression | View-spec renderers against fixed data | Playwright snapshots | PR |
| Load and soak | Triage throughput, SSE fan-out, analytics concurrency, Postgres growth, 24-hour soak with fault injection | Locust (MIT) or k6 (AGPL, external tool only) | Pre-release; results recorded against section 14 targets |
| Chaos | Kill workers, sever connectors, stall the model, fail the vault and the policy engine; verify section 17 behaviours | Scripted in the Compose and a test cluster | Pre-release |
| Security | SAST, dependency and image scanning, IaC scanning of chart, DAST against the eval stack; external penetration test before v1 | CodeQL or semgrep, osv-scanner, Trivy, ZAP | PR and nightly; pen test at v1 |
| Upgrade and migration | Database migrations forward and back on a production-shaped snapshot; replay of old runs on the new build | Alembic, own harness | Release |

Test-data rule: no real data, ever, in the repository or CI. Everything runs on the synthetic generator.

---

## 19. Monorepo layout

One repository. Judgement: the Python services, the TypeScript workbench, the protobuf contracts, the view-spec schema,
the indicator packs and the evaluation sets all version together, and governance needs a single commit hash to pin.

```
.
├── PLAN.md
├── LICENSE
├── NOTICE
├── SECURITY.md
├── CONTRIBUTING.md
├── CODEOWNERS                      # enforces segregation of duties by path (prompts, packs, policy, connectors)
├── .gitignore                      # includes PRIVATE-NOTES.md, .env, secrets, *.pem, *.key, data/
├── pyproject.toml                  # uv workspace root
├── uv.lock
├── package.json                    # pnpm workspace root
├── pnpm-lock.yaml
├── pnpm-workspace.yaml
├── docs/                           # this document set; source for the docs site
│   └── adr/                        # one file per ADR
├── proto/                          # gRPC contracts (connector SDK: read verbs only), buf config
├── schemas/
│   ├── view-spec/                  # JSON Schemas for typed view specs (versioned)
│   ├── manifest/                   # connector manifest schema
│   ├── mapping/                    # semantic-layer mapping schema
│   ├── indicator-pack/             # indicator pack schema
│   └── run-manifest/
├── services/
│   ├── api/                        # FastAPI app: routers, SSE, authz middleware
│   ├── worker/                     # run executor
│   ├── analytics/                  # DuckDB and graph sandbox
│   ├── connector-host/
│   ├── llm-gateway/
│   └── pii-vault/
├── packages/                       # Python libraries shared by services
│   ├── ella-domain/              # evidence, claims, recommendations, rubric; no framework imports
│   ├── ella-orchestration/       # the only package importing langgraph; the four graphs
│   ├── ella-llm/                 # ChatModelPort and adapters (the only place importing langchain_core/providers)
│   ├── ella-tools/               # typed tool functions and the tool wrapper
│   ├── ella-semantic/            # canonical model, mapping compiler
│   ├── ella-policy/              # policy input builders, OPA client
│   ├── ella-store/               # SQLAlchemy models, migrations (Alembic), object-store client
│   ├── ella-audit/               # hash chain, verifier
│   ├── ella-observability/       # OTel setup, attribute allow-list
│   └── ella-connector-sdk/       # Python SDK for connector authors plus the conformance kit
├── connectors/                     # first-party connectors, one directory each, each with a manifest
│   ├── search-index/
│   ├── sql-warehouse/
│   ├── tm-alert-feed-generic/
│   ├── case-manager-generic/
│   ├── graph-analytics-generic/
│   ├── screening-generic/
│   ├── file-drop/
│   └── mcp-bridge/
├── web/
│   ├── app/                        # React 19 + Vite SPA
│   ├── packages/
│   │   ├── ui/                     # component kit
│   │   ├── view-registry/          # view-spec renderers
│   │   ├── api-client/             # generated from OpenAPI
│   │   └── stream-client/          # SSE and event reducer
│   └── e2e/                        # Playwright
├── policy/                         # Rego bundles and tests
├── prompts/                        # versioned prompt bundles (reviewed like code; hashed into manifests)
├── packs/                          # indicator packs and typology library (declarative, source-cited)
├── rubrics/                        # adjudication rubric versions
├── evals/
│   ├── golden/                     # synthetic alerts with expected outcomes
│   ├── redteam/                    # injection and misuse corpora
│   ├── leakage/                    # canary identities and checks
│   └── harness/
├── synth/                          # synthetic data generator, mock TM, mock case manager, scenarios
├── deploy/
│   ├── compose/                    # evaluation stack with profiles
│   ├── helm/                       # chart, values schema, network policies
│   └── airgap/                     # bundle build and import scripts
├── governance/                     # model card template, validation plan, RACI, change-control templates
├── tools/                          # dev scripts, codegen, licence checker config
└── .github/                        # workflows (actions pinned by commit SHA), issue and PR templates
```

`CODEOWNERS` is used as a governance control. Changes under `prompts/`, `packs/`, `rubrics/`, `policy/` and
`evals/golden/` require approval from named owner groups distinct from the author, which implements segregation of
duties at the repository level (see [model-risk-governance.md](model-risk-governance.md)).

---

## 20. CI/CD pipeline

```mermaid
flowchart LR
    pr["Pull request"] --> s1["Static: lint, types,<br/>import contracts, secret scan,<br/>licence allow-list"]
    s1 --> s2["Unit + policy tests"]
    s2 --> s3["Contract: API, proto<br/>(no-write-verb walk),<br/>connector kit vs mocks"]
    s3 --> s4["Integration + graph tests<br/>(recorded model)"]
    s4 --> s5["E2E smoke + a11y<br/>(Compose stack)"]
    s5 --> s6["Eval smoke<br/>(if prompts / graphs /<br/>packs / model config changed)"]
    s6 --> rev["Human review<br/>(CODEOWNERS, four-eyes)"]
    rev --> main["Merge to main"]
    main --> b1["Build images + chart<br/>hermetic, pinned"]
    b1 --> b2["SBOM, provenance,<br/>sign (keyless)"]
    b2 --> b3["Scan images + deps"]
    b3 --> n1["Nightly: full evals,<br/>red-team, leakage,<br/>replay, 3-browser E2E"]
    n1 --> rc["Release candidate"]
    rc --> g1["Release gates:<br/>eval thresholds, load + soak,<br/>chaos, manual a11y,<br/>licence report, changelog"]
    g1 --> appr["Governance sign-off<br/>(release owner + model owner)"]
    appr --> rel["Publish: images, chart,<br/>air-gap bundle, SBOMs,<br/>attestations, docs"]
```

Pipeline rules:

- **Path-aware gating.** A change under `prompts/`, `packs/`, `rubrics/`, the graph package or model configuration is a
  model change. It triggers the evaluation smoke set on the PR and cannot be released without the full suite meeting
  thresholds. The evaluation report is attached to the release as an artefact.
- **No secrets in CI for PRs from forks.** Live-model evaluations run only on trusted branches with short-lived
  credentials from the CI's OIDC identity; fork PRs use recorded responses.
- **Reproducible, hermetic builds.** Lockfiles are authoritative; builds fail if a lockfile would change. Base images are
  pinned by digest.
- **Trunk-based with short-lived branches.** Releases are tags; semantic versioning for the platform, and independent
  semantic versions for the connector SDK, the view-spec schema, the manifest schema and each indicator pack.
- **Database migrations** are forward-only in production with an expand-then-contract discipline; each release states
  the minimum version it can upgrade from.
- **CD stops at publish.** The project publishes signed artefacts. Deployment into a firm's environment is that firm's
  change process; the chart supports GitOps (Argo CD, Flux) but prescribes neither.
- **What CI never does:** call a real source system, touch real data, or send anything but synthetic content to a model.

---

## 21. Supply-chain security

| Control | Decision | Source |
|---|---|---|
| **SLSA** | Target **Build Level 3** for released images, chart and Python and npm packages: builds on a hosted, isolated builder with non-forgeable provenance. Track the Source track (introduced in v1.2) at Level 2 or above as a second-phase goal. Current specification: SLSA v1.2 | [SLSA v1.2 announcement](https://slsa.dev/blog/2025/11/announce-slsa-v1.2), [SLSA specification](https://slsa.dev/spec/) |
| **Signing** | Sigstore keyless signing of every image, chart and release artefact with cosign v3, which uses the standard Sigstore bundle format by default. Verification instructions and the expected signer identity are published. Connector images in the registry must be signed; the connector host refuses unsigned or unverified images | [Cosign v3 announcement](https://blog.sigstore.dev/cosign-3-0-available/) |
| **Provenance** | SLSA provenance attestations attached to artefacts in the registry; verified on import in the air-gap procedure | [SLSA specification](https://slsa.dev/spec/) |
| **SBOM** | CycloneDX for every image and package (primary; good tooling for both Python and JavaScript, and supports ML-model components), with SPDX also emitted for firms that require it. SBOMs are attested and published with each release. A separate "AI bill of materials" lists prompts, packs, rubric and evaluated models by hash | [CycloneDX](https://cyclonedx.org/specification/overview/), [SPDX](https://spdx.dev/) |
| **Python pinning** | `uv` workspace with a committed universal `uv.lock` including hashes; CI installs with the lock frozen; a release-age cooldown for new upstream versions (for example 7 days) via uv's `exclude-newer` mechanism | [uv locking](https://docs.astral.sh/uv/concepts/projects/sync/), `[UNVERIFIED: relative-duration support in exclude-newer]` |
| **JavaScript pinning** | `pnpm` with committed lockfile, `--frozen-lockfile` in CI, lifecycle scripts disabled by default with an explicit allow-list, and a minimum release age for new versions. The npm ecosystem's self-propagating package compromises of 2025 make the cooldown and script controls mandatory, not optional (judgement) | [pnpm settings](https://pnpm.io/settings) |
| **Dependency updates** | Renovate (run as a CI job or hosted app; it is a tool, not a shipped dependency) grouping updates, respecting the cooldown, never auto-merging anything in the runtime dependency set | [Renovate docs](https://docs.renovatebot.com/) |
| **Vulnerability scanning** | osv-scanner and pip-audit for dependencies, Trivy or Grype for images, on PR and nightly against the released SBOMs; published VEX statements for non-exploitable findings | [OSV-Scanner](https://google.github.io/osv-scanner/) |
| **Licence gate** | Allow-list (MIT, BSD-2/3, Apache-2.0, ISC, PSF, PostgreSQL, Zlib, Unlicense/0BSD, MPL-2.0 for unmodified libraries only). Any other licence fails the build. Covers transitive Python and npm dependencies, base-image packages, fonts, icons, map styles and model weights. Report published per release | See [licence-analysis.md](licence-analysis.md) |
| **Secret scanning** | Pre-commit and CI scanning (gitleaks, MIT) plus the forge's push protection; canary tokens in the synthetic data to prove scanners and log scrubbers work | [gitleaks](https://github.com/gitleaks/gitleaks) |
| **CI hardening** | Third-party CI actions pinned by commit SHA; least-privilege workflow tokens; no long-lived cloud credentials (OIDC federation); protected branches; signed commits required for release branches; two-person review enforced by branch protection | [OpenSSF Scorecard checks](https://github.com/ossf/scorecard/blob/main/docs/checks.md) |
| **OpenSSF Scorecard** | Run weekly and on PRs; publish the badge; target a score of 8 or more, with Branch-Protection, Pinned-Dependencies, Token-Permissions, Signed-Releases and SAST at full marks. Also pursue the OpenSSF Best Practices badge | [OpenSSF Scorecard](https://scorecard.dev/) |
| **Base images** | Minimal, non-root, distroless-style; rebuilt weekly for patches; digests pinned in the chart | Judgement |
| **Connector supply chain** | Third-party connectors are the largest supply-chain risk in the product. The registry requires a signed image, a manifest hash, an SBOM, a passed conformance run and a declared egress allow-list; the runtime sandbox assumes a connector may still be hostile | [plugin-framework.md](plugin-framework.md) |
| **Model supply chain** | Local model weights are artefacts: pinned by hash, licence-reviewed, loaded only from safe serialisation formats (no pickle), and subject to model admission | [privacy-llm-boundary.md](privacy-llm-boundary.md) |
| **Vulnerability disclosure** | `SECURITY.md` with a private reporting channel, response targets, and a CVE process | Judgement |

---

## 22. Documentation site

**Fact:** Material for MkDocs, long the default for Python projects, entered maintenance mode in November 2025; its
maintainers committed to critical fixes and security updates until 2026-11-05, a date now passed, and moved to a
successor, Zensical ([announcement](https://squidfunk.github.io/mkdocs-material/blog/2025/11/05/zensical/)). Zensical is
MIT-licensed ([licence page](https://zensical.org/about/license/)) but, on the evidence found, still on 0.0.x version
numbers `[UNVERIFIED: current Zensical version and stability]`.

**Decision:** do not start a new project on Material for MkDocs. Use **Docusaurus** (MIT; [project](https://docusaurus.io/))
`[UNVERIFIED: current major version]`: mature, versioned docs, Mermaid support, MDX so that live view-spec examples can
be rendered with the real component registry, and it matches the front-end team's stack. Add a local (offline) search
plugin so the site works in air-gapped bundles. Astro Starlight (MIT) is the runner-up. Reassess Zensical when it
reaches a stable 1.0, since it reads existing Markdown and the migration cost would be low.

Content architecture:

| Section | Audience | Source |
|---|---|---|
| Concepts and architecture | All | `docs/` (this set) |
| Investigator guide | Analysts, QA | Hand-written, with screenshots from the synthetic demo |
| Deployment and operations | Platform engineers | `deploy/` READMEs, chart values schema (generated reference) |
| Connector author guide and SDK reference | Integrators | Hand-written plus generated protobuf reference |
| API reference | Integrators | Generated from OpenAPI |
| Semantic layer and mapping guide | Data engineers | Hand-written plus generated schema reference |
| Indicator pack authoring and TM knowledge onboarding | Financial-crime SMEs | Hand-written plus generated pack catalogue with citations; see [typologies-and-indicator-packs.md](typologies-and-indicator-packs.md) and [tm-knowledge-onboarding.md](tm-knowledge-onboarding.md) |
| Governance pack | MRM, compliance, audit | `governance/` templates rendered; evaluation reports per release |
| Security and privacy | CISO, DPO | `docs/` plus threat model |
| ADRs and changelog | Engineers, validators | `docs/adr/` |

Docs are versioned with the product, built in CI, link-checked, and shipped as a static bundle in every release.

---

## 23. Architecture decision records

Each will be a file under `docs/adr/`. Status of all: proposed, pending product-owner review.

| ADR | Decision | Alternatives considered | Rationale |
|---|---|---|---|
| 001 | Python 3.12+ backend with FastAPI | TypeScript end to end; JVM | Analytics and PII ecosystems; LangGraph reference implementation; readable by validators (section 2) |
| 002 | LangGraph 1.x for orchestration; explicit `StateGraph`s, no prebuilt agents | `create_agent` with middleware; a different framework; hand-rolled state machine | Durable execution, interrupts and streaming are solved problems in LangGraph; explicit graphs are auditable; avoids the deprecated prebuilt and the `langchain` meta-package (section 3) |
| 003 | LangChain kept thin behind own ports; import contracts enforced in CI | Use LangChain abstractions throughout | Limits lock-in and version churn; keeps domain code framework-free (section 3.4) |
| 004 | Do not use `langgraph-api` / Agent Server; build a thin run server | Bundle the server; require LangSmith | The server is Elastic License 2.0 and self-hosting at scale is commercial; incompatible with the permissive-only rule (section 3.3) |
| 005 | PostgreSQL as the single system of record, job queue, event log and checkpoint store | Separate broker, cache and event store | Fewest components for a bank to approve; transactional consistency between runs, audit and jobs (sections 9, 11) |
| 006 | Postgres-native job queue behind `JobQueuePort`; LangGraph durability inside runs | Celery; Temporal; arq; Dramatiq | No extra infrastructure; arq is maintenance-only; Dramatiq is LGPL; Temporal duplicates run state and is heavy. Adapters possible later (section 11) |
| 007 | SSE for streaming, POST for commands, no WebSocket in v1 | WebSocket; long polling | Matches one-way workload; passes bank proxies; native resume (section 8.3) |
| 008 | Adopt AG-UI 1.0 event vocabulary on our own endpoint; view specs as custom events | Proprietary event format; CopilotKit runtime; Vercel AI SDK data stream | Open, MIT, frozen spec; keeps UI runtime optional; avoids the LangGraph-server adapter (section 8.4) |
| 009 | Run events are persisted and streams are read from the log | Stream directly from the worker to the browser | Decouples run lifetime from connection; resumable; auditable; enables shadow mode with no UI |
| 010 | Handle-and-summary pattern with per-investigation DuckDB workspaces over Parquet | Put rows in context; push all analysis to source systems; a central warehouse | Keeps bulk and PII out of the model; exact arithmetic; reproducible; cheap (section 10) |
| 011 | Analysis verbs preferred; free SQL only in the investigation graph, AST-validated and sandboxed | Free SQL everywhere; no SQL at all | Balances power and control; workspace holds nothing writable; sandbox has no network |
| 012 | In-process graph analytics with rustworkx and NetworkX; external graph engines only via connector | Bundle a graph database | Bundled candidates are copyleft or source-available; investigation subgraphs are small; server-side analytics used where the source offers them |
| 013 | Evidence ledger is append-only and content-addressed; computations are evidence | Log tool calls only; rely on LLM traces | Makes citation checking, replay and QA possible; the central governance mechanism |
| 014 | Replay is driven by a run manifest and evidence snapshots, not by framework checkpoints | Rely on LangGraph time-travel | Framework state is not a regulatory record; manifests are stable across framework versions (section 9.4) |
| 015 | Connectors are separate processes behind gRPC with per-connector identity, credentials and egress | In-process Python plugins; MCP as the only boundary | Isolation of third-party code and credentials; polyglot; network policy can be generated from the manifest. MCP is bridged, not primary (see [plugin-framework.md](plugin-framework.md)) |
| 016 | One route to any model: the LLM gateway, which owns tokenisation and tier routing | Let graph code call providers directly | A single choke point is the only way to make "PII never reaches a cloud model" a testable property |
| 017 | Fail closed on policy engine or PII vault outage; fail towards `INSUFFICIENT_EVIDENCE` on missing sources | Best-effort continuation | An advisory tool that guesses is worse than one that abstains (section 17) |
| 018 | Modular monolith for evaluation, split services in production, same code | Microservices everywhere; monolith everywhere | Laptop-friendly demo without giving up production security boundaries |
| 019 | Silo tenancy across legal entities or jurisdictions; pool with row-level security within one entity | Pool everywhere | Residency and legal-entity separation dominate; no vendor SaaS target (section 15) |
| 020 | OpenTelemetry as the only mandatory telemetry; no content in telemetry; LLM tracing tools optional | Bundle Langfuse or Phoenix | Phoenix is ELv2; Langfuse adds datastores and another home for prompts; the own store already serves governance (section 16) |
| 021 | No bundled AGPL services even in the evaluation stack (filesystem instead of an S3 server; no Grafana stack) | Convenience images | Keeps the distribution clean under the licence intent; optional externals documented |
| 022 | Monorepo with path-based code ownership as a segregation-of-duties control | Polyrepo | One commit pins code, prompts, packs, rubric and evals; simpler governance evidence |
| 023 | SLSA Build L3, keyless signing, CycloneDX SBOMs, hash-pinned lockfiles with release-age cooldown | Lighter-weight release process | Expected by bank third-party-risk teams; connector ecosystem raises the stakes (section 21) |
| 024 | Docusaurus for the docs site | Material for MkDocs; Zensical; Starlight | MkDocs Material is past its maintenance window; Zensical is pre-1.0; MDX lets docs render real view specs (section 22) |
| 025 | Direct deterministic tool endpoints for analyst pivots, separate from agent runs | Route every interaction through the agent | Speed, cost, reproducibility, and a workbench that works with models switched off (section 7.2) |

---

## 24. Challenges to baseline decisions

None of the fixed decisions in the shared brief is contradicted by this research. Three refinements are proposed for the
lead to accept or reject:

> **Refinement A (to baseline 3 and 13): no S3 server in the evaluation stack.** The common choice for a local
> S3-compatible store is AGPL-3.0. The evaluation stack should use a filesystem backend behind the storage interface,
> with an Apache-2.0 S3 implementation as an optional profile. Production still targets S3-compatible object storage.

> **Refinement B (to baseline 12): LLM tracing tools are not in the production path by default.** Arize Phoenix is
> Elastic License 2.0 and so falls outside the bundling rule; Langfuse core is MIT but brings additional datastores and a
> second home for prompt bodies. Recommend plain OpenTelemetry as the default and Langfuse as an optional
> engineering-environment tool.

> **Refinement C (to baseline 9): AG-UI vocabulary yes, LangGraph-server-based AG-UI adapter no.** The documented
> LangGraph AG-UI integration assumes the graph is served by the LangGraph server, whose package is Elastic License 2.0.
> We emit AG-UI events from our own run server instead.

One clarification of scope: baseline 5 names "container/sidecar" for connectors. This document assumes one pod per
connector instance (not a sidecar in the worker pod), so that each connector has its own identity and network policy.
[plugin-framework.md](plugin-framework.md) is the authority if it differs.

---

## 25. Open items and things not verified

| # | Item | Why it matters | How to close |
|---|---|---|---|
| 1 | Licence of every LangGraph and LangChain sub-package actually installed (including transitive) | Bundling rule | Licence audit on the resolved lockfile |
| 2 | Exact DuckDB hardening setting names and behaviour at the pinned version | Analytics sandbox | Phase 0 spike with negative tests |
| 3 | AG-UI event mapping, especially interrupts and view specs | Front-end contract | Phase 0 spike |
| 4 | Procrastinate maintenance outlook versus in-house queue | Dependency risk | Phase 0 decision |
| 5 | Throughput of local models on realistic triage prompts; GPU sizing | Air-gapped viability and cost | Benchmark during model-admission prototype |
| 6 | Cloud model prices and prompt-caching terms | Cost model in 14.4 | Re-price at deployment; contract review |
| 7 | Whether provider-side prompt caching is acceptable under a firm's zero-retention stance | Privacy | Legal and provider-contract review (needs professional review) |
| 8 | OpenTelemetry GenAI semantic-convention stability | Telemetry schema churn | Check at build; isolate behind own attribute mapping |
| 9 | Temporal, SeaweedFS, schemathesis, garak, promptfoo, Docusaurus current licences and versions | Optional tools | Licence audit |
| 10 | Date and formal status of the "LangGraph Platform" to "LangSmith Deployment" naming change | Documentation accuracy only | Primary source |
| 11 | Performance and capacity targets in section 14 | They are assumptions | Load tests against the synthetic stack |
| 12 | Current Redis licence terms | Only if a firm wants a cache | Check before any use; Valkey is the default |
