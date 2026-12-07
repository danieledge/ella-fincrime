# ELLA: master plan

A read-only investigative assistant for financial-crime teams. Working name ELLA, for "Evidence-Led,
Look-only Assistant". The name is not cleared (section 2).

Status at 2026-12-06: plan only. No code exists. This file is the entry point; the detail is in 16 documents under
`docs/`. Statements marked **Fact** carry a link in the document that makes them. Everything else is the
architect's judgement. Legal and regulatory points need review by qualified counsel before anyone relies on them.

## Executive summary

**What it is.** A web workbench that sits beside a firm's transaction-monitoring (TM) system and case manager. It
reads alerts, the data behind them, KYC records, screening results, prior cases and documents. It tests the alert
against a library of cited indicators, assembles the evidence, and gives the investigator a recommendation with
reasons: escalate, close as no suspicion found, request information internally, refer for SAR consideration, or
abstain. The investigator decides and acts in the firm's own systems. The assistant never writes to those systems
and has no means of doing so.

**Why build it.** Vendors in this market are adding AI agents to their own platforms, and at least one large vendor
has announced automatic closure of false positives
([survey](docs/landscape-and-build-vs-buy.md)). We found nothing that is vendor-neutral, read-only by construction,
and delivered with the evidence trail and model-risk documentation a bank's validators will ask for. That is the
gap. A vendor-run benchmark published in December 2026 reports frontier models matching analyst decisions 65% of
the time, with 28% of attempts meeting both the decision and the documentation standard (unverified, secondary
source). The figure argues for an advisory tool that is measured on record quality as well as on the decision.

**Five design commitments.**

1. Read-only is enforced by architecture. The connector protocol has seven read verbs and no write verb. Behind it
   sit read-only source credentials, query validators in the core, an egress proxy that passes no PUT, PATCH or
   DELETE, and sandboxed connector processes. A conformance suite fails any connector that can write.
2. Every claim cites evidence. Each tool result is stored as an immutable evidence item with a hash. A checker node
   rejects any sentence in a recommendation that its cited evidence does not support. Indicator hits are computed by
   deterministic code; the language model interprets them and cannot invent one.
3. Client data is tokenised before any model outside the firm's perimeter sees it. Field classification from the
   semantic layer is the main control. Pattern and NER detectors are a backstop only, because measured accuracy of
   open-source PII detectors on realistic text is poor ([privacy doc](docs/privacy-llm-boundary.md)).
4. The system configures itself from read-only access, then waits for a person. It profiles a source, proposes
   mappings to the canonical model, and learns the firm's TM scenarios from documents. Nothing activates until a
   named reviewer approves it, and every approved mapping and TM profile is versioned configuration.
5. It ships with a model-risk pack. Model card, validation plan, evaluation harness with release gates, shadow-mode
   protocol, RACI, and a requirement-to-feature matrix across about 110 regulatory requirements.

**Stack.** Python 3.12, FastAPI, LangGraph 1.2 (MIT) with a thin use of `langchain-core`; PostgreSQL as the only
mandatory datastore; DuckDB for analysis; React 19 with Sigma.js, ECharts, Perspective and MapLibre in the browser.
Model provider is the firm's choice, including fully local.

**Licence.** The stated intent (free to use and modify, no duty to publish changes, nobody may sell it) is not met
by any OSI licence or by any standard source-available licence. We recommend a short tailored "no-sale" licence,
with the connector SDK under Apache-2.0. The project must call itself source-available, not open source
([licence analysis](docs/licence-analysis.md)).

**Delivery.** About 12 months with roughly 11 people at peak: 8 weeks of foundations, MVP on synthetic data at month
5 to 6, first shadow-mode deployment at month 9, v1.0 at month 12 ([roadmap](docs/roadmap.md)).

**Main risks.** Analysts over-trusting recommendations; a wrong "close" contributing to a missed report; personal
data reaching a cloud model through free text; vendor contracts that restrict third-party or AI access to their
platforms; and a non-standard licence putting off adopters. Each has a mitigation in section 15, and none of them
is fully removed.

**Regulatory facts that changed during research.** The US model-risk guidance SR 11-7 was replaced on 17 April 2026
by SR 26-2 / OCC Bulletin 2026-13, which leaves generative and agentic AI outside its scope. The EU AI Act's
Annex III high-risk obligations now apply from 2 December 2027. Details and sources are in the
[regulatory map](docs/regulatory-map.md).

## Contents

1. Document map
2. Name
3. Scope, users and the hard rule
4. Decisions reconciled across the documents
5. Architecture summary
6. Read-only enforcement
7. Connecting to a firm: plugins, self-discovery and TM knowledge onboarding
8. Data model and working with large data
9. Agent graphs
10. Privacy and the model boundary
11. Security, access and confidentiality
12. Regulation, model risk and governance
13. Domain content
14. User interface
15. Build or adopt, licence, synthetic data
16. Delivery, risks and decisions needed
17. What is not verified

---

## 1. Document map

| Document | Covers |
|---|---|
| [docs/architecture.md](docs/architecture.md) | Reference architecture, services, own-store schema, deployment, performance model, testing, monorepo, CI/CD, supply chain, 25 ADRs |
| [docs/agent-graphs.md](docs/agent-graphs.md) | LangGraph design: state schema, the four graphs, guardrail nodes, tool contracts, replay, streaming |
| [docs/plugin-framework.md](docs/plugin-framework.md) | Connector SDK, manifest, runtime sandbox, MCP assessment, layered read-only enforcement, connector classes, test kit, registry |
| [docs/self-discovery.md](docs/self-discovery.md) | Profiling a source read-only, proposed mappings, mapping review, coverage report, drift |
| [docs/tm-knowledge-onboarding.md](docs/tm-knowledge-onboarding.md) | Learning the firm's TM scenarios from documents and metadata, TM profile, scenario replay, capability matrix by connection topology |
| [docs/data-model-and-semantic-layer.md](docs/data-model-and-semantic-layer.md) | Canonical model, YAML mappings, query planning, handles and summaries, analysis library |
| [docs/privacy-llm-boundary.md](docs/privacy-llm-boundary.md) | Tokenisation gateway, provider abstraction and model tiers, prompt-injection defences |
| [docs/security-secrets.md](docs/security-secrets.md) | Secrets, authentication, authorisation, tipping-off safeguards, audit log, retention, threat model |
| [docs/regulatory-map.md](docs/regulatory-map.md) | Each regime: status, expectation, design response, firm's residual duty; traceability matrix |
| [docs/model-risk-governance.md](docs/model-risk-governance.md) | Model classification, model card template, validation, gates, human oversight, shadow mode, RACI, KPIs and KRIs |
| [docs/typologies-and-indicator-packs.md](docs/typologies-and-indicator-packs.md) | Typology library, indicator pack format, adjudication rubric, SAR/STR draft support, order and settlement cases |
| [docs/ui-ux.md](docs/ui-ux.md) | Front-end stack, design direction, information architecture, wireframes, accessibility |
| [docs/business-concepts.md](docs/business-concepts.md) | Governed business-concept and metric library: schema, resolution, tests, approval, versioning, replay, UI |
| [docs/knowledge-bootstrap.md](docs/knowledge-bootstrap.md) | Building the initial knowledge base from documents and source code: static analysis, extraction graph, reconciliation, review workspace, coverage report, evaluation, roadmap impact |
| [docs/landscape-and-build-vs-buy.md](docs/landscape-and-build-vs-buy.md) | Existing products and projects, positioning, build-or-adopt matrix, bill of materials |
| [docs/licence-analysis.md](docs/licence-analysis.md) | Licence comparison, definition of "sell", draft licence text, dependency licence audit |
| [docs/synthetic-data-and-evals.md](docs/synthetic-data-and-evals.md) | Dataset survey, generator design, demo scenarios, evaluation harness |
| [docs/roadmap.md](docs/roadmap.md) | Phases, epics, acceptance criteria, team, risks, first 30 days, product-owner decisions |

`PRIVATE-NOTES.md` holds vendor-specific integration research. It is listed in `.gitignore` and must never be
committed. The committed documents refer only to generic connector classes.

Where a sub-document and this file disagree, section 4 of this file is the ruling.

## 2. Name

The name is ELLA, short for Evidence-Led, Look-only Assistant. "Look-only" is the read-only rule; "evidence-led" is
the rule that every claim cites a stored evidence item. The repository and package name is `ella-fincrime`, because
plain `ella` is taken and crowded.

Checks were made on 2026-12-06 against PyPI and npm lookups, GitHub account lookups and web searches for products and
trade marks. They are screening checks, not a clearance search. A trade mark attorney should run one before any
public use.

What the screening found for ELLA:

- Packages: `ella` exists on PyPI (a Django CMS) and on npm (a Java-in-V8 plugin). `ella-fincrime`, `ella-ai`
  and `ella-aml` are free on both. The GitHub accounts `ella`, `ella-ai` and `ellaai` are taken.
- Same field: Ella KYC is a compliance portal offering AML screening, ID checks and affordability assessment. Its
  own site has not been reviewed.
- Trade marks: several ELLA and ELLA AI filings exist in software classes, including a pending ELLA AI application
  covering classes 9, 42, 45 and 35. Statuses came from aggregator sites and need checking on the official registers.
- It is a common first name, so it will be hard to find in search and hard to protect.

Names considered and set aside:

| Name | Why not |
|---|---|
| CAVEAT | Similar-sounding KAVEAT mark in class 42; no first-name quality |
| TESS | A Hong Kong AML and fraud monitoring vendor has used the name for about 26 years; pending TESS mark in classes 9 and 42; `tess` taken on PyPI and npm |
| CLEW | Pending US and UK class 42 application filed January 2026 |
| LOUPE | Crowded on PyPI and npm |
| ARIADNE | PyPI `ariadne` is a well-known GraphQL library |

If counsel clears ELLA with a distinctive device or descriptor, keep it. If not, VERA and LENA were the next
candidates and have not been screened.

## 3. Scope, users and the hard rule

Users are alert analysts, senior investigators, the MLRO's office, QA reviewers, model validators and platform
administrators. Their source systems stay the systems of record.

In scope: triage and adjudication of TM alerts; open-ended investigation of a subject or network; hunting for
indicators in data that has not alerted; drafting a narrative for a person to copy; self-configuration against a
firm's sources; learning the firm's TM scenarios; and measuring all of this in shadow mode.

Out of scope, permanently: writing to any source system, changing an alert or case status, sending any
communication, contacting a customer, filing a report, tuning a TM scenario, or closing anything.

The assistant keeps its own records: evidence, recommendations, audit log, analyst feedback, notebooks, approved
mappings and TM profiles. These live in its own PostgreSQL database. They are records about the assistant's work,
not workflow in the firm's systems. A draft narrative leaves only by copy or file export, and each export is
logged. Capturing whether the analyst accepted or overrode a recommendation is in scope (recommended), because
shadow mode, QA sampling and monitoring cannot work without it. The firm's records policy decides whether those
records are also exported to its GRC tooling.

## 4. Decisions reconciled across the documents

The sub-documents were written against a shared baseline. Research changed some of it. These are the rulings.

| # | Topic | Ruling | Source |
|---|---|---|---|
| 1 | US model-risk reference | Cite SR 26-2 / OCC Bulletin 2026-13 (17 April 2026) as current; SR 11-7 as superseded. Generative AI is outside SR 26-2, so the firm's own framework governs. We design as if the tool were an in-scope model | [regulatory map](docs/regulatory-map.md), [governance](docs/model-risk-governance.md) |
| 2 | LangGraph server | Use only the MIT `langgraph` library and Postgres checkpointer. `langgraph-api` is Elastic License 2.0 and is not used. We write a thin FastAPI run and stream server | [architecture](docs/architecture.md) |
| 3 | LangChain footprint | `langchain-core` interfaces only. No `create_agent`, no middleware, no `langchain` meta-package. CI enforces an import allow-list | [agent graphs](docs/agent-graphs.md) |
| 4 | `psycopg` (LGPL-3.0) | Accepted as the one documented exception to permissive-only, as an unmodified library required by the checkpointer. A checkpointer on `asyncpg` stays on the backlog | [licence](docs/licence-analysis.md) |
| 5 | Licence shape | Tailored no-sale licence for the core, permanent (no conversion date). Connector protocol, manifest schema, SDK and test kit under Apache-2.0, so third parties may write and charge for their own connectors | [licence](docs/licence-analysis.md), [plugins](docs/plugin-framework.md) |
| 6 | Read-only claim | Public wording: "no writes to source data". Default wire policy is GET, HEAD and named search POSTs only. Server-side cursors (which need a create and a delete call on some stores) are a declared side effect in the manifest, off by default, enabled per connector by an administrator | [plugins](docs/plugin-framework.md) |
| 7 | Model query tools | Reversed 2026-12-07. In governed use cases (triage, QA, hunts on approved concepts) the model fills a typed query specification that code compiles and validates. In exploratory mode it may also write read-only SQL and search queries and run sandboxed code, inside the accepted SQL subset, the budgets and the masking rules in [exploration](docs/exploration.md). Exploratory output is labelled and cannot back a recommendation or export until promoted to a governed concept | [agent graphs](docs/agent-graphs.md), [data model](docs/data-model-and-semantic-layer.md) |
| 8 | Front-end primitives | React Aria Components as the primitive layer, Radix as fallback. Sigma.js 4 with graphology for link analysis; Cytoscape.js only for headless layouts | [UI](docs/ui-ux.md) |
| 9 | Grid and pivot | TanStack Table, Perspective and DuckDB-WASM. AG Grid is dropped: grouping, pivoting, range selection and Excel export are Enterprise-only | [UI](docs/ui-ux.md) |
| 10 | Object storage | Depend on "any S3 endpoint" in production. The Compose stack uses a filesystem backend; SeaweedFS (Apache-2.0) is an optional profile. MinIO is AGPL and archived | [architecture](docs/architecture.md) |
| 11 | Background jobs | PostgreSQL-backed queue behind a port. Phase 0 compares Procrastinate (MIT) with a small in-house lease table | [architecture](docs/architecture.md) |
| 12 | Graph database | None bundled. NetworkX and rustworkx in process. Population-scale graph work goes through the external-platform connector. Kuzu is archived | [data model](docs/data-model-and-semantic-layer.md) |
| 13 | LLM tracing | OpenTelemetry by default. Langfuse (MIT core) optional. Arize Phoenix is Elastic License 2.0: external option only | [architecture](docs/architecture.md) |
| 14 | LLM gateway | Not a default component. A firm may point the provider port at its own gateway. LiteLLM is reported to have had two PyPI compromises in 2026 (not re-verified by the lead) | [privacy](docs/privacy-llm-boundary.md) |
| 15 | Tier T1 definition | "Private cloud with zero or contractually bounded retention", since zero retention is not available for every model | [privacy](docs/privacy-llm-boundary.md) |
| 16 | SAR-restricted class | SAR existence, law-enforcement requests and consent/DAML status form their own data class with a separate key. It never leaves tier T0 | [regulatory map](docs/regulatory-map.md), [security](docs/security-secrets.md) |
| 17 | Policy engine | OPA behind a swappable port. Cedar and OpenFGA reviewed again before v1 | [security](docs/security-secrets.md) |
| 18 | Tenancy | One deployment per legal entity by default. Logical multi-tenancy is opt-in | [security](docs/security-secrets.md) |
| 19 | Discovery credentials | Separate from, and narrower than, run-time credentials. A detected write privilege is a loud warning that blocks discovery until an administrator acknowledges it, with a reason, an expiry and a record in the audit log (ADR 0006); the request layer is then the control | [self-discovery](docs/self-discovery.md) |
| 20 | TM feed without underlying data | A deterministic rule removes the "close" recommendation in that topology | [TM onboarding](docs/tm-knowledge-onboarding.md) |
| 21 | Streaming | SSE carrying AG-UI 1.0 event types from our own endpoint. Factual text is released per claim after the citation checker and tipping-off linter pass, never as a raw token stream | [agent graphs](docs/agent-graphs.md) |
| 22 | Docs site | Docusaurus (MIT) | [architecture](docs/architecture.md) |
| 23 | Bundled data | No third-party dataset or watchlist is bundled. OpenSanctions data is CC BY-NC; the demo ships a synthetic watchlist | [synthetic data](docs/synthetic-data-and-evals.md) |

## 5. Architecture summary

```mermaid
flowchart LR
  subgraph Browser
    UI[Workbench SPA<br/>React, Sigma, ECharts, Perspective, MapLibre]
  end
  subgraph Platform["Platform (firm's perimeter)"]
    API[API and run server<br/>FastAPI, REST + SSE]
    AG[Agent graphs<br/>LangGraph]
    GR[Guardrail nodes<br/>scope, read-only gate, budget,<br/>citation checker, tipping-off linter]
    AN[Analysis engines<br/>DuckDB, graph algorithms,<br/>indicator engine]
    TOK[Tokenisation gateway]
    POL[Policy engine]
    PG[(PostgreSQL<br/>evidence, recommendations,<br/>audit chain, checkpoints, queue)]
    OBJ[(Object store<br/>evidence snapshots, Parquet)]
    BRK[Connector broker<br/>validators, limits]
    EGR[Egress proxy<br/>method and host allow-list]
  end
  subgraph Connectors["Sandboxed connector processes"]
    C1[Search-index]
    C2[SQL / warehouse]
    C3[TM alert feed]
    C4[Entity resolution / graph]
    C5[Case manager read]
    C6[Knowledge sources]
  end
  SRC[(Firm's source systems<br/>read-only credentials)]
  SEC[Secret manager]
  LLM0[Local model, tier T0]
  LLM1[Cloud model, tiers T1/T2]

  UI <-->|REST, SSE| API
  API --> AG --> GR
  AG --> AN
  AG --> BRK --> C1 & C2 & C3 & C4 & C5 & C6
  C1 & C2 & C3 & C4 & C5 & C6 --> EGR --> SRC
  SEC -.short-lived credentials.-> Connectors
  AG --> TOK --> LLM1
  AG --> LLM0
  API --> POL
  AG --> PG
  AN --> OBJ
```

Why Python: LangGraph's Python library is the reference implementation, and the analysis work (DuckDB, Arrow,
graph algorithms, PII detection, sqlglot) is strongest there. The front end is a single-page app with no
server-side rendering, which keeps an air-gapped install to static files plus the API.

PostgreSQL carries the system of record, the job queue, the run-event log and LangGraph checkpoints, so an
evaluation install is one database and a handful of containers. Production is a Helm chart with network policies,
an egress proxy and per-connector sandboxes (gVisor for community connectors). An offline install uses mirrored
images and packages and a local model.

Performance and cost figures in the architecture document are assumptions to be measured in Phase 0. They are
labelled as such there.

## 6. Read-only enforcement

Prompts are not a control. The layers, outermost first:

| Layer | Control | Where it runs |
|---|---|---|
| Source credential | Read-only role or scope, checked at connection time by inspecting grants without attempting a write. A write privilege raises a warning that blocks the connection until an administrator acknowledges it (ADR 0006). The warning stays visible while it is true | Source system |
| Network | Egress proxy with host allow-list and HTTP method allow-list; Kubernetes network policy; no outbound path from the agent process itself | Platform |
| Protocol | Seven verbs: discover, describe, search, get, aggregate, traverse, stream. No verb carries a payload destined for the source's data | Connector protocol |
| Query validation | SQL parsed with sqlglot and rejected unless a single read statement; search DSL checked against an endpoint and body allow-list (no scripts, no update-by-query, no delete-by-query); GraphQL queries only; raw Cypher and Gremlin disabled | Core, outside the connector |
| Session | Read-only transaction mode and statement timeouts where the engine supports them | Connector |
| Sandbox | Out-of-process containers, seccomp, non-root, read-only filesystem | Runtime |
| Tools | The model can call only allow-listed tools. None of them writes anywhere except the assistant's own evidence ledger | Agent graph |
| Proof | Conformance suite in CI; every call logged in the hash-chained audit log; periodic attestation report comparing our log with the source's own access log | CI and operations |

Residual risks are stated in the plugin document: reads that change state in a source ("mark as viewed",
assign-on-open), the source's own audit logs growing, and load on production systems. Rate limits, time-window
caps, replica preference and circuit breakers address the last of these.

## 7. Connecting to a firm

**Plugins.** Two plugin types share one manifest format: data connectors and knowledge sources. A manifest declares
identity, protocol version, capabilities, entity types served, authentication methods, secret references, data
classification, egress hosts, limits and any declared side effects. Connectors run out of process behind gRPC.
MCP is supported through a bridge. The current MCP specification says tool annotations such as `readOnlyHint` are
hints that clients must not trust from an unverified server, so the bridge allow-lists tools by name, pins the hash
of each tool definition, and never places a server's tool descriptions in a model context. Details:
[plugin-framework.md](docs/plugin-framework.md).

Generic connector classes: search-index or document store, SQL or warehouse, TM alert feed, entity-resolution and
graph-analytics platform, case manager (read), screening and watchlist, KYC/CDD, documents and adverse media,
order, trade and settlement, and file drop.

**Self-discovery.** The user supplies read-only access and names the indexes, schemas or tables in scope. A
discovery graph of 16 nodes (13 deterministic) inspects grants, reads schema metadata, samples under strict limits,
profiles fields, infers entity types and join keys, scores data quality, and proposes a connector configuration
and a mapping with a confidence and evidence for each field. The model sees schema, statistics and masked or
tokenised samples only, and writes no queries. A reviewer accepts, edits or rejects each proposal in a side-by-side
screen; critical and personal-data fields cannot be bulk-accepted. Outputs are a connector config, mapping, data
dictionary, data-quality report, a coverage report listing which indicators the data can and cannot support, and
a discovery audit log. Schema drift triggers re-discovery and an alert. Published LLM schema-matching results run
at roughly 73 to 80% for top-3 to top-5 candidates, which is why review is mandatory. Details:
[self-discovery.md](docs/self-discovery.md).

**TM knowledge onboarding.** A firm can teach the assistant about its TM system with documents, specifications,
scenario catalogues, rule exports, validation reports, data dictionaries, an OpenAPI spec, a metadata MCP server,
a pointer to where documentation lives, a free-text description, or nothing. Documents are parsed (Docling, MIT, as
the main parser), and facts are extracted into a structured TM profile: scenarios with logic, thresholds,
lookbacks, inputs, score semantics, disposition codes and segments. Each extracted item carries its source
document, page and version, and a reviewer approves it. The assistant compares documented scenarios with observed
alert data and reports stale, conflicting or missing material. Where scenario logic is documented and simple
(thresholds, velocity, ratios), it can be recomputed read-only against the underlying data as an independent check.
Complex or model-based scenarios cannot be replayed, and replay is never presented as validation of the TM system.
Tuning observations go into a report for the TM owners; the assistant changes nothing.

Each connection is optional. The capability matrix in
[tm-knowledge-onboarding.md](docs/tm-knowledge-onboarding.md) sets out what works with underlying data only
(hunting, no alert triage), a TM feed only (triage with limited evidence and no "close" recommendation), data plus
TM, and data plus TM plus case manager (prior cases as precedent). The UI shows a connection-capability indicator
so an analyst can see what is unavailable or less certain.

## 8. Data model and working with large data

We define our own canonical model in LinkML rather than adopting one. FollowTheMoney is the closest existing
ontology but is thin on orders, settlements, alerts and field classification. The model borrows ISO 20022 role
names and address structure, FIX order semantics, and the STIX pattern for relationships with provenance and
confidence. Every field carries classification tags (personal data class, sensitivity, tipping-off sensitivity,
special category) that drive tokenisation and policy. Firms extend it with namespaced fields.

Customers map their schemas with YAML files: field mappings, transforms in a restricted expression language, enum
maps, currency and timezone normalisation, classification overrides. Mappings are versioned and tested.

Large data never enters a prompt. A tool call compiles a typed query, pushes down what the source can do, lands
results as Parquet in a per-investigation DuckDB workspace, and returns a handle with a compact summary: schema,
row count, distributions, top values, time histogram, anomalies. The model asks for further deterministic analysis
by handle. Three rules are enforced in code: evidence from a sample cannot support a claim that something is
absent; a "close" recommendation is blocked when a required attribute's data quality is failing or unknown; and
in governed use cases the model fills a typed query specification (exploratory mode is the exception, see ruling 7). Details: [data-model-and-semantic-layer.md](docs/data-model-and-semantic-layer.md).

## 9. Agent graphs

Four investigation graphs (alert triage and adjudication, open-ended investigation, indicator hunting, narrative
draft) plus the discovery and TM-onboarding graphs. All share a typed state with evidence references, claims,
indicator hits, hypotheses, budget counters and policy decisions.

The triage graph in outline: scope and policy check, load alert and TM scenario context, plan, gather evidence
through connectors, run the indicator engine, weigh competing explanations (including a reviewer step that argues
the opposite case), draft a recommendation, apply the disposition floors, check citations, lint for tipping-off
wording, then present. Deterministic nodes do the checking. Eleven hard floors prevent a "close" recommendation in
defined conditions such as a confirmed sanctions match.

Replay has three separate meanings, and the documents keep them apart. Reconstruct returns the stored decision
record exactly. Re-verify re-runs the deterministic checks against the stored evidence. Re-generate calls the model
again and reports agreement rates only, because LangGraph's time travel re-executes model calls and may differ.

Human checkpoints use `interrupt()`. Each sits in its own node, because a node restarts from the top on resume.
Details: [agent-graphs.md](docs/agent-graphs.md).

## 10. Privacy and the model boundary

The tokenisation gateway sits between every tool and every model outside tier T0. Tokens are typed and consistent
within one investigation (PERSON_001, ACCT_A) and unlinkable across investigations. The mapping is encrypted under
a per-investigation key, which allows crypto-shredding at the end of retention. Rehydration happens in the UI for
authorised users, with step-up authentication for export.

Model tiers: T0 local or in-perimeter (may see raw data), T1 private cloud with zero or contractually bounded
retention (tokenised), T2 general cloud (tokenised and generalised). A policy rule decides per field and
classification which tier may receive it. The gateway fails closed.

Stated plainly, tokenisation reduces exposure and does not make data anonymous. Transaction patterns, unusual
amounts and rare typologies can re-identify people, and names inside free text are the weakest point. Free text is
withheld from cloud tiers by default and handled by a local model. The plan treats tokenised data as personal data
and keeps the provider under a processor agreement. Leak testing uses seeded synthetic identifiers and canary
strings, with a release gate.

A model is admitted to a tier only after passing the validation suite, and failover to another model counts as a
model change. Prompt injection is contained by structure: no write tools, no outbound network path for the agent,
no rendering of model-written Markdown links or remote images in the UI, and a tool-less quarantined model for
untrusted text. An attacker can still try to bias the model's judgement. The citation checker, the disposition
floors and human review limit the effect, and the residual risk is recorded.
Details: [privacy-llm-boundary.md](docs/privacy-llm-boundary.md).

## 11. Security, access and confidentiality

Secrets are held as references to an external secret manager (OpenBao as the reference backend; cloud secret
managers and Kubernetes secrets supported). Connector processes resolve them; the core, the database, the model,
the logs and the traces never hold a credential value. Where a source supports it, the connector uses the analyst's
delegated identity through OAuth token exchange, so the source's own entitlements apply and its audit log names the
person. The assistant mirrors source entitlements and never widens them.

Authentication is OIDC or SAML. Authorisation combines roles, attributes, case-level need-to-know and information
barriers. Tipping-off safeguards: no customer-facing output, no outbound communication channel, a linter on
internal request-for-information wording, watermarked exports, and restricted handling of anything that reveals a
SAR exists. The audit log is hash-chained and can be anchored to external WORM storage.

The security document covers the threat model, retention against the five-year record-keeping duty and data
minimisation, subject access requests against SAR confidentiality, and a control mapping to ISO 27001:2022, SOC 2
and NIST CSF 2.0. Details: [security-secrets.md](docs/security-secrets.md).

## 12. Regulation, model risk and governance

The regulatory map covers FATF, UK, EU, US, Singapore, Hong Kong, Australia, Canada, Basel, Wolfsberg, Egmont,
NIST, ISO, SOC 2, OWASP and MITRE ATLAS. For each it gives current status with a source, what is expected, which
features respond, and what stays with the deploying firm. It ends in a matrix of about 110 requirement IDs against
45 feature IDs.

Points a reviewer should read first:

- **US.** SR 26-2 replaced SR 11-7 in April 2026 and excludes generative and agentic AI. A firm's own governance
  must fill that gap, and the pack is written to do so. The FinCEN programme rule is still a proposal.
- **UK.** PRA SS1/23 allows for qualitative outputs, so the assistant should be inventoried as a model. UK GDPR
  Articles 22A to 22D (in force February 2026) and the money-laundering regulations as amended in 2026 apply.
- **EU.** AMLR applies from 10 July 2027 and its Article 76(5) requires meaningful human involvement in
  AI-assisted decisions. Our reading is that a bank-deployed AML assistant is probably not high-risk under Annex
  III of the AI Act, but that depends on deployer and purpose. The design meets Articles 9 to 15 regardless.
  High-risk obligations now start on 2 December 2027.
- **Canada and Singapore.** OSFI E-23 takes effect on 1 May 2027; the MAS AI risk guidelines on 7 October 2027.
- **Shadow mode has a legal edge.** A stored "SAR consideration" output that nobody reviews could raise a
  knowledge or suspicion question under POCA section 330, or start a US filing clock. Counsel must review the
  shadow-mode protocol, including a duty-to-act route for cases the assistant flags and a person closed.

The governance document argues the system is a model under SS1/23 and E-23, proposes the second-highest tier by
default with triggers for re-tiering, and supplies: an intended-use statement, a model card template, a validation
framework, an evaluation harness with proposed gates, automation-bias controls (assess before reveal, seeded
errors, disagreement sampling), change control with segregation of duties for prompts, indicator packs, connectors,
mappings and TM profiles, a kill switch, incident handling, third-party model risk, a RACI and KPIs and KRIs. Every
numeric threshold in it is our proposal. No regulator has published one.

Shadow mode comes first. The assistant runs unseen beside analysts; its dispositions are compared with theirs;
uplift is measured before any analyst sees a recommendation. Details:
[regulatory-map.md](docs/regulatory-map.md), [model-risk-governance.md](docs/model-risk-governance.md).

## 13. Domain content

Seventeen typologies are documented with definition, indicators, data needed, the deterministic test, common
innocent explanations and primary sources. They include structuring, layering, mule accounts, trade-based
laundering, round-tripping, crypto and mixers, sanctions evasion, APP fraud, bribery, terrorist and proliferation
financing, human trafficking, tax evasion, and market-abuse and settlement cases such as wash trades, spoofing,
order amendment patterns and failed settlements.

Indicators ship as declarative packs in YAML that a compliance reviewer can read: source citations, required
canonical data, parameters with jurisdictional defaults, logic over the canonical model, known benign
explanations, test fixtures, owner, approver and changelog. Indicators carry an ordinal strength and a
corroboration class. There is no summed risk score.

The adjudication rubric sets evidence requirements per disposition and requires positive evidence to recommend
closing. FCA Market Watch 86 (October 2026) criticised procedures that steer analysts toward closure, which
supports that asymmetry. Reporting codes (FinCEN key terms, NCA glossary codes) change often and are kept in a
separately refreshed reference table. MITRE's Fight Fraud Framework (Apache-2.0) and Stripe FT3 (MIT) can be
bundled as taxonomies; AMLTRIX is referenced by ID only because its licence wording is unclear. Details:
[typologies-and-indicator-packs.md](docs/typologies-and-indicator-packs.md).

## 14. User interface

Chat is one pane. The product is a dockable workbench: alert queue (a read-only mirror), triage workspace with an
"explain this alert" panel, entity profile, link-analysis graph with expand, pivot, path-finding, clustering and
time filter, transaction timeline and Sankey view, map, data explorer with pivot and saved searches, order and
settlement view, side-by-side comparison, evidence board and notebook, recommendation panel, narrative draft and
export, hunting screen, source discovery and mapping review, TM onboarding wizard, and administration and
governance screens. The UI document has ASCII wireframes for each.

The agent emits typed view specs from a closed catalogue (table, time series, Sankey, graph, map, comparison,
indicator card, evidence list, disposition card). A spec carries data handles and evidence IDs, never data, and
the model never types a figure that appears in a chart. Model-written HTML and MCP Apps are rejected as injection
paths. Text written by the assistant is visually marked as such, and every claim has a citation chip that opens
the underlying record.

Design rules: evidence before conclusion, confidence shown in calibrated bands, provenance always visible,
keyboard-first with a command palette, dark and light themes, colour never the only signal. The accessibility
target is WCAG 2.2 AA, with table equivalents for graph and map views. No CDN, fonts or tiles are fetched from
outside. Two choices need the product owner: whether identifiers are rehydrated by default inside an investigation
(recommended yes), and whether the queue may be sorted by recommended disposition (recommended no). Details:
[ui-ux.md](docs/ui-ux.md).

## 15. Build or adopt, licence, synthetic data

**Bill of materials (bundled, all permissive apart from ruling 4).** LangGraph, langchain-core, FastAPI, Pydantic,
PostgreSQL, DuckDB and DuckDB-WASM, sqlglot, NetworkX, rustworkx, LinkML, Docling, Presidio with a GLiNER model,
OPA, OpenTelemetry, Keycloak (evaluation stack), React, Vite, TanStack, React Aria Components, Tailwind, Sigma.js
and graphology, ECharts, Perspective, MapLibre and deck.gl, React Flow, Inspect AI, garak, PyRIT, gitleaks,
Docusaurus.

**Optional and external only.** OpenBao, Langfuse, an LLM gateway, Valkey, SeaweedFS, an external graph database,
an entity-resolution platform, a screening service.

**Kept out of the bundle.** `langgraph-api`, Arize Phoenix and Marble (Elastic License 2.0); MinIO, PyMuPDF and
TruffleHog (AGPL); python-igraph and PaySim (GPL); Redis 8 (source-available or AGPL); HashiCorp Vault and SDV
(BSL); AG Grid Enterprise, Highcharts and tldraw (commercial); elkjs (EPL); Dramatiq and python-stdnum (LGPL);
OpenSanctions data (CC BY-NC); Kuzu (archived). CI carries a licence allow-list that fails the build.

**Licence.** Section 6 of the licence analysis has draft text for a "no-sale" licence. "Sell" covers resale, paid
hosting on the provider's infrastructure, and bundling in a paid product where the software supplies a substantial
part of the value. Paid consulting, integration, validation, training and support are allowed, as is operating it
for a customer inside the customer's own environment. Intra-group use and free redistribution are allowed. A
custom licence has a price: it is unfamiliar to scanners and legal teams, and each adopter will need a one-off
review. The fallback is Apache-2.0 with the Commons Clause and a published services permission. Contributions need
a licence-grant CLA and DCO sign-off. Counsel must review all of it.

**Synthetic data.** No public AML dataset can be bundled under this licence model. We build an agent-based
generator: a population with KYC profiles and normal behaviour, injected typology scenarios with ground truth,
benign look-alikes, a mock TM system whose false-positive rate is a parameter (default 93%, based on the "more
than 90 per cent" figure from industry sources, since no regulator publishes one), a mock case manager, a mock
entity-resolution service, fuzzy screening hits, synthetic documents including some carrying prompt injections,
schema variants for testing self-discovery, and synthetic TM documentation with planted stale and conflicting
entries. Results on synthetic data are never presented as real-world performance. Details:
[synthetic-data-and-evals.md](docs/synthetic-data-and-evals.md).

## 16. Delivery, risks and decisions needed

Phases, epics, acceptance criteria, team, the first 30 days and the full risk register are in
[roadmap.md](docs/roadmap.md).

Top risks:

| Risk | Mitigation | What remains |
|---|---|---|
| Analysts defer to the assistant | Shadow mode first, assess before reveal, seeded errors, QA sampling | Bias cannot be removed, only measured and limited |
| A wrong "close" recommendation | Hard floors, positive evidence required to close, abstain option, recall-first gates | Some misses will occur; the human decision and QA remain the control |
| Personal data reaches a cloud model | Classification-first tokenisation, free text kept local, outbound leak scanner, fail-closed | Re-identification from patterns stays possible |
| Vendor contract restrictions on AI or third-party access | Contract review per deployment, official read APIs preferred, the firm leads the vendor conversation | May block a deployment outright |
| Non-OSI custom licence | Plain "source-available" labelling, counsel review, Apache-2.0 SDK | Some firms and contributors will decline |
| Local models too weak for the air-gapped case | Deterministic engines do the analysis, admission suite, narrower tasks for local models | Unmeasured until Phase 0 |
| Mapping errors corrupt analysis | Human approval, mapping tests, data-quality gates on "close", drift detection | Depends on reviewer diligence |

Decisions needed from the product owner, in priority order:

| # | Decision | Recommended default |
|---|---|---|
| 1 | Licence: tailored no-sale text, or the Commons Clause fallback? Is the restriction permanent? | Tailored text, permanent, after counsel review |
| 2 | May third parties charge for connectors they write (SDK under Apache-2.0)? | Yes |
| 3 | Is analyst feedback capture in scope? | Yes, in the assistant's own store only |
| 4 | Name | ELLA, subject to trade mark clearance |
| 5 | Model tiers for the MVP | **Decided 2026-12-06: cloud only, through an LLM gateway.** Supersedes the earlier default of a local model plus a cloud model. The local tier stays a supported provider but is not an MVP requirement. See the note below this table |
| 6 | MVP scope | **Decided 2026-12-06: triage, core workbench panes, self-discovery and TM knowledge onboarding.** Other graphs stay in beta. The roadmap needs resizing to match |
| 7 | Read-only wording and server-side cursors | "No writes to source data"; cursors off by default |
| 8 | Public repository from the start, or private until MVP? | Private until licence and name are cleared |
| 9 | Jurisdiction order for indicator packs | **Decided 2026-12-06: UK, then EU, then US** |
| 10 | Is there a design-partner firm for shadow mode? | **Decided 2026-12-06: find one during the MVP phase**; build against synthetic data first |

Consequences of decisions 5 and 6 (to work through before the roadmap is rebaselined):

- Cloud-only removes the local model that the privacy design uses for free text (narratives, adverse media, emails).
  Until that is resolved, free text must be redacted and tokenised before it reaches the gateway, or left out of the
  MVP. This raises the weight of the tokenisation layer and its leakage testing, and some firms will not accept it.
- The gateway becomes a single path for every model call, so retention, residency and logging terms need to be fixed
  at the gateway, not per provider.
- Adding TM knowledge onboarding to the MVP adds document parsing, the TM profile review UI and alert-to-data lineage.
  The roadmap phases and estimates in docs/roadmap.md were sized without it.

## 17. What is not verified

Each document ends with its own list. The items that matter most:

- Several 2026 regulatory items rest on secondary sources: OCC Bulletin 2026-54, the AMLR application date, exact
  SS1/23 wording, and the current FFIEC manual text (the site refused automated access).
- Cloud-provider retention and residency terms for Bedrock, Vertex and Azure were not all checked against primary
  terms.
- The reported LiteLLM package compromises and the December 2026 vendor benchmark were not re-checked by the lead.
- Licences of some components were confirmed from registries or secondary pages only: model weights per
  checkpoint, Envoy, Cilium, distroless, SeaweedFS, Valentine's dependencies, and several Kaggle dataset labels.
- Search-index permission names for cursors, and whether a non-admin user can inspect their own privileges on
  every engine.
- All performance, capacity, cost and evaluation-threshold numbers are proposals until Phase 0 measures them.
- The name checks are screening only.
- The research was done by web search and page fetches on one day. Pages change, and summaries of long legal texts
  can be wrong. Nothing here is legal advice.
