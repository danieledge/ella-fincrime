# Existing Products, Positioning and Build-vs-Adopt Matrix

Status: draft for review. Research date: 2026-12-06. Owner: lead architect.

Conventions used in this document:

- **Fact** = stated by a cited source. Licence, version, last-push and archive status of open-source repositories were read from the GitHub REST API and PyPI JSON API on 2026-12-06; the repository link is the citation.
- **Judgement** = the author's opinion or recommendation.
- `[UNVERIFIED]` = could not be confirmed against a primary source; treat as a lead until confirmed.
- Licence statements here are an engineering inventory, not legal advice. The legal analysis of the project licence and dependency compatibility lives in [licence-analysis.md](licence-analysis.md) and needs professional review.
- "The assistant" / "the platform" = this product (working name ELLA).

## Table of contents

1. [Summary and headline recommendations](#1-summary-and-headline-recommendations)
2. [Part A: commercial products](#2-part-a-commercial-products)
3. [Part A: open-source projects](#3-part-a-open-source-projects)
4. [Part A: research and benchmarks worth knowing](#4-part-a-research-and-benchmarks-worth-knowing)
5. [Positioning: gaps, lessons, things to avoid](#5-positioning-gaps-lessons-things-to-avoid)
6. [Part B: decision vocabulary and selection rules](#6-part-b-decision-vocabulary-and-selection-rules)
7. [Part B: build-vs-adopt matrix by category](#7-part-b-build-vs-adopt-matrix-by-category)
8. [Recommended bill of materials](#8-recommended-bill-of-materials)
9. [Licence and supply-chain traps found during this survey](#9-licence-and-supply-chain-traps-found-during-this-survey)
10. [What we build ourselves, and why](#10-what-we-build-ourselves-and-why)
11. [Open items and things not verified](#11-open-items-and-things-not-verified)

---

## 1. Summary and headline recommendations

**The market in one paragraph (Judgement, from the facts in section 2).** During 2025-2026 almost every transaction-monitoring (TM), screening, entity-resolution and case-management vendor announced "agentic" investigation features, and a group of start-ups sells standalone "AI analyst" agents. Nearly all are (a) closed, (b) tied to the vendor's own platform or cloud, (c) increasingly aimed at *automatic disposition* of low-risk alerts, and (d) opaque about model governance beyond marketing statements. On the open-source side there are solid building blocks for detection, screening, entity resolution and document investigation, but **no maintained, vendor-neutral, read-only investigative assistant with an evidence ledger and a model-risk documentation pack**. The dozen or so GitHub "AML copilot" repositories are individual demonstrations, not products.

**Where this product sits.** An advisory overlay that reads from whatever TM platform, case manager and data stores a firm already has, never writes back, and produces a cited, replayable recommendation for a human. Its differentiators are structural: read-only by construction, evidence ledger with citation checking, PII tokenisation before any model call, pluggable and local models, and a governance pack a bank's model-risk function can adopt.

**Headline build-vs-adopt decisions.**

| # | Decision | Reason |
|---|---|---|
| 1 | Adopt the MIT-licensed `langgraph` library, but **do not** adopt LangGraph Server / `langgraph-api` | `langgraph-api` is published under Elastic License 2.0 ([PyPI](https://pypi.org/project/langgraph-api/)), which conflicts with the "permissive bundled dependencies only" rule. We host graphs in our own FastAPI service with the MIT Postgres checkpointer. |
| 2 | Bundle PostgreSQL, DuckDB, NetworkX/rustworkx, OPA, Keycloak (eval), OpenBao (eval), OpenTelemetry, Presidio | All permissive, mature, and cover the core without inventing anything. |
| 3 | Treat every search engine, graph database, TM engine, case manager, ER engine and BI tool as an **external system behind a connector** | Keeps copyleft and source-available software out of the distribution and matches the product thesis (overlay, not platform). |
| 4 | Build only what is the product: connector SDK and runtime, semantic layer, evidence ledger, PII vault, the four agent graphs, view-spec generative UI, evaluation harness glue, MRM pack | Nothing on the market or in open source provides these in a reusable, permissive form. |
| 5 | Do not bundle any S3 server by brand; depend on "an S3-compatible endpoint" | MinIO's community repository is archived and AGPL ([repo](https://github.com/minio/minio)); the eval stack uses an Apache-2.0 alternative. |
| 6 | Avoid Kuzu, Memgraph, Neo4j Community, FalkorDB, Redis 8+, Grafana, Metabase, Phoenix, PyMuPDF, AG Grid Enterprise, tldraw, python-igraph as bundled components | Archived, copyleft, BSL, ELv2 or commercial (details in section 9). |

---

## 2. Part A: commercial products

### 2.1 Reading guide and caveats

Vendor claims below come mostly from press releases and trade press. Performance numbers are vendor-reported and not independently validated; none should be quoted as fact in our own material. Where only secondary comparison sites were found, the row is marked `[UNVERIFIED]`. The column "Writes / auto-closes?" is the one that matters most for our positioning.

### 2.2 Incumbent platform vendors adding agents

| Vendor (class) | What was announced or shipped by Dec 2026 | Writes / auto-closes? | Deployment | Source |
|---|---|---|---|---|
| Nasdaq Verafin (TM + case, consortium) | "Agentic AI Workforce": Agentic Sanctions Analyst and Agentic EDD Analyst (existing); Agentic AML Analyst (cash-structuring alert triage first, flow-of-funds later) and Agentic Fraud Analyst announced June 2026 with GA expected Q3 2026. Vendor-reported "up to 90%" sanctions alert workload reduction. | **Yes, by design.** "Auto-dispositioning for select agentic workers" announced: closes false positives and surfaces only alerts needing review; automation level configurable per workflow. | Inside the vendor cloud platform; a "standalone" overlay model for third-party systems was in beta in H2 2026. | [Verafin press release](https://verafin.com/news/nasdaq-verafin-announces-expansion-of-its-agentic-ai-workforce/) |
| Oracle Financial Services (TM + case) | Agentic features in "Oracle Nexus Case Flow" and "Oracle Nexus Reach" announced 29 Sep 2026; earlier (Apr 2026) reported to have obtained technology rights from Lucinity and to be extending an "AI Investigator". | Vendor states investigators stay in charge of decisions; agents "orchestrate workflows". Extent of write actions `[UNVERIFIED]` (primary page returned HTTP 403 to our fetch). | Vendor platform / cloud. | [Oracle announcement](https://www.oracle.com/news/announcement/oracle-brings-new-agentic-capabilities-to-the-fight-against-financial-crime-2026-09-29/), [trade summary](https://didit.me/blog/top-ai-compliance-agents-kyc-aml-automation/) |
| FIS with Anthropic (core banking provider) | "Financial Crimes AI Agent" announced May 2026: gathers evidence from core systems when a case opens, checks against typologies, ranks cases. Two named banks developing with it; GA to FIS clients planned H2 2026. | Release says "Investigators will remain in control of every decision"; no auto-close stated. | Client data stays in FIS-controlled infrastructure; non-FIS cores via "open integration standards". | [FIS press release](https://www.fisglobal.com/about-us/media-room/press-release/2026/fis-brings-agentic-ai-to-banking-with-anthropic-starting-with-financial-crimes) |
| Hawk (TM + screening) | "AML Investigative Agent" launched March 2026: data gathering, case summary, typology identification, SAR narrative drafting. Marketed as a model-agnostic, modular layer that can sit on existing compliance platforms. A Sept 2026 case study describes a retrospective run against historical analyst decisions. | Investigation support and drafting; no auto-close described in the sources found. | SaaS; overlay positioning. | [Hawk release](https://hawk.ai/news-press/hawk-releases-aml-investigative-agent-drastically-reduce-costs-and-enhance-quality-anti), [FinTech Global](https://fintech.global/2026/03/25/hawks-ai-agent-automates-aml-investigations/), [case study coverage](https://fintech.global/2026/09/02/hawks-ai-agent-matches-analyst-accuracy-in-aml-reviews/) |
| NICE Actimize (TM + case management) | Agentic AI is a keynote theme of the 2026 user conferences; an analyst report credits "agentic AI" for adverse-media summarisation. No specific agentic investigation product announcement for the case manager was found. | `[UNVERIFIED]` | Vendor platform / cloud. | [Conference agenda coverage](https://securitybrief.news/story/nice-actimize-sets-ai-heavy-agenda-for-engage-2026), [analyst report release](https://www.nice.com/press-releases/nice-actimize-positioned-as-a-luminary-in-celents-2026-know-your-customer-systems-adverse-media-screening-report) |
| ComplyAdvantage (screening + TM) | "Mesh" platform with agentic alert remediation. Secondary sources quote 65-85% of profiles processed "without human intervention" depending on risk thresholds. | **Yes for routine alerts** per secondary sources; complex cases escalated. `[UNVERIFIED]` against a primary source. | SaaS. | [Comparison article](https://www.roe-ai.com/guides/best-aml-software) |
| Unit21 (TM + case, fintech segment) | Investigation agents for alerts and cases that gather evidence, recommend a disposition and draft a narrative; a "Case Agent" (June 2026) and plain-English "Agentic Task Builder" (July 2026) reported. Vendor says every run is human-approved. | Recommends; human approval stated. `[UNVERIFIED]` against a primary source. | SaaS. | [Comparison article](https://sphinxhq.com/blog-posts/unit21-alternatives) |
| Feedzai, SymphonyAI, Sardine, Hummingbird (fraud/TM/case vendors) | Each is listed by trade round-ups as offering AI agents for alert review, rules or SAR drafting tied to its own platform. | Varies; not verified. | SaaS. | `[UNVERIFIED]` [round-up](https://www.aigovhub.io/best/best-agentic-ai-tools-aml-compliance-2026), [round-up](https://www.bankingnewsai.com/ai-aml) |

### 2.3 Standalone "AI analyst" vendors

| Vendor | Offer | Writes / auto-closes? | Source |
|---|---|---|---|
| Bretton AI (formerly Greenlite) | Agents that run L1 and L2 investigations inside a bank's existing tools; reported USD 75m Series B in Feb 2026. | Agents operate inside the firm's tools, which implies write access to workflow. `[UNVERIFIED]` | [round-up](https://didit.me/blog/top-ai-compliance-agents-kyc-aml-automation/) |
| WorkFusion (reported acquired by UiPath, Feb 2026) | Named, role-based "digital worker" agents for sanctions and adverse-media alert review across existing systems; RPA heritage. | Yes; RPA-style agents act in the UI of source systems. Acquisition `[UNVERIFIED]` against a primary source. | [round-up](https://didit.me/blog/top-ai-compliance-agents-kyc-aml-automation/) |
| Lucinity | Investigation copilot ("Luci") and case manager; technology rights reportedly licensed to Oracle in 2026. | Copilot within its own case manager. | [round-up](https://didit.me/blog/top-ai-compliance-agents-kyc-aml-automation/) |
| Screening-data vendors exposing MCP servers | At least one AML data vendor markets an MCP server giving agent workflows structured access to screening data. | Data access only. | [vendor blog](https://amlwatcher.com/blog/top-agentic-ai-in-aml-compliance-providers/) |
| Unnamed benchmark publisher (AI-agent vendor) | Published "L1 AML Bench" in Dec 2026 (see section 4). | n/a | [summary](https://truthtechnologies.com/ai-aml-investigations-benchmark) |

### 2.4 What the commercial products tell us (Judgement)

1. **The direction of travel is auto-disposition.** At least one large vendor has announced configurable automatic closure of false positives, and several screening vendors quote "handled without human intervention" rates. That is a legitimate product choice, but it moves the AI from decision-support into decision-making, which raises the model-risk tier, the regulatory exposure and the consequences of error. Our hard rule is the opposite: the assistant has no means of closing anything.
2. **"Human in the loop" is asserted, rarely demonstrated.** Press releases say investigators remain in control. None of the sources reviewed describe how automation bias is mitigated, how the human's independent judgement is preserved, or how recommendations can be replayed later. This is an opening for a product whose governance is inspectable.
3. **Overlay positioning is now mainstream.** Two vendors explicitly market a model-agnostic or platform-agnostic layer over third-party systems. This validates the architecture; it also means "overlay" alone is not a differentiator.
4. **Data stays in the vendor perimeter.** Vendor agents generally run in the vendor's cloud with the vendor's choice of model. A firm that wants a local model, or to keep names away from any external model, has little choice today.
5. **Buyer evidence is thin.** Performance numbers are vendor-run, on vendor-selected alerts. The one public benchmark found (section 4) was also vendor-run and paints a much less flattering picture of raw general-purpose models. A reproducible, open evaluation harness is itself a contribution.
6. **Supervisory guidance is lagging.** A trade source reports that the April 2026 US interagency model-risk bulletin places generative and agentic AI outside its scope pending a request for information ([secondary source](https://traversaal.ai/blog/agentic-ai-aml-compliance-fis-anthropic-financial-crimes-agent-banking-investigations)) `[UNVERIFIED]`; the regulatory analysis is in [regulatory-map.md](regulatory-map.md). The practical implication is that firms will be asked to justify their own controls, so a product that ships the justification has an advantage.

---

## 3. Part A: open-source projects

### 3.1 Detection, monitoring and case management engines

| Project | What it is | Licence (verified) | Activity | Relevance to us |
|---|---|---|---|---|
| Marble | Real-time decision engine for fraud and AML: TM rules, sanctions/PEP screening, case management, some AI assistance for rules and investigations; self-hosted via Docker Compose or SaaS; paid "enterprise features". | **Elastic License 2.0** ([repo licence](https://github.com/checkmarble/marble)) | Active (pushed 2026-12-04) | A realistic *source system* for our demo stack and a reference connector target (TM-alert-feed and case-manager classes). Must not be bundled: ELv2 is source-available, not permissive. Run as an external container the evaluator pulls themselves. |
| Jube | Real-time AML and fraud TM with case management, in C#/.NET. | **AGPL-3.0** ([repo](https://github.com/jube-home/aml-fraud-transaction-monitoring)) | Active, small community | Possible second reference source system. Connector only; never bundle or link. |
| Tazama | Linux Foundation real-time TM for fraud and ML detection, launched Feb 2024 with Gates Foundation support; ISO 20022-oriented rule and typology processors. | **Apache-2.0** ([org](https://github.com/tazama-lf), [LF press release](https://www.linuxfoundation.org/press/linux-foundation-launches-tazama-for-real-time-fraud-management)) | Active; very small star counts on individual repos | The only permissively licensed TM engine. Best candidate for the bundled **mock TM** in the evaluation stack if it is light enough; otherwise we write a tiny mock. Its typology/rule structure is a useful reference for indicator packs. |

**Judgement.** None of these is an investigative assistant, and none should become a dependency. They are useful as *things to connect to* in demos and contract tests. Because two of three are not permissive, the default demo uses our own synthetic mock TM and mock case manager (see [synthetic-data-and-evals.md](synthetic-data-and-evals.md)), with optional connector examples for the real engines.

### 3.2 Sanctions, PEP and entity data

| Project | What it is | Licence | Relevance |
|---|---|---|---|
| OpenSanctions data | Consolidated sanctions, PEP and related entity data. | Data is **CC BY-NC 4.0**; commercial/internal business use needs a paid data licence ("screening licence" for in-house use, "reseller/OEM" for embedding) ([licensing page](https://www.opensanctions.org/licensing/)). | We must **never bundle or redistribute the data**. The deploying firm brings its own data licence or its existing screening vendor. Needs professional review of what "non-commercial" evaluation use permits. |
| yente | Self-hosted matching/screening API over OpenSanctions-format data; needs an Elasticsearch or OpenSearch index. v5.5.1. | **MIT** ([repo](https://github.com/opensanctions/yente), [PyPI](https://pypi.org/project/yente/)) | Reference target for the screening/watchlist connector class. Optional profile in the eval stack; software only. |
| FollowTheMoney (FtM) | Entity/relationship data model for investigations (Person, Company, Ownership, Payment, etc.); now maintained under the OpenSanctions organisation (v4.x). | **MIT** ([repo](https://github.com/opensanctions/followthemoney)) | Strong input to our canonical model (see [data-model-and-semantic-layer.md](data-model-and-semantic-layer.md)). Adopt concepts and offer FtM import/export mapping; do not make it the internal model because it lacks alerts, orders, settlements and classification metadata. |
| nomenklatura | Entity matching, deduplication and statement-based data integration for FtM. | **MIT** ([repo](https://github.com/opensanctions/nomenklatura)) | Useful name-matching logic for the ER-lite features; optional. |

### 3.3 Document and leak investigation platforms

| Project | What it is | Licence | Status | Relevance |
|---|---|---|---|---|
| Aleph (original) | Investigative data platform: document ingest, entity extraction, cross-referencing. | MIT ([repo](https://github.com/alephdata/aleph)) | The originating organisation moved development to a rewritten, hosted "Aleph Pro" whose source is not public, and said maintenance of the open-source version ends after Dec 2025 ([announcement](https://occrp.org/en/announcement/occrp-announces-a-new-chapter-for-its-investigative-data-platform-aleph-pro), [forum](https://aleph.discourse.group/t/aleph-pro-launches-monday/325)). Last push Feb 2026. | Do not depend on it. |
| OpenAleph | Community soft fork of Aleph, FtM-compatible, committed to staying open ([blog](https://openaleph.org/blog/2025/openaleph-commits-to-the-commons/)). | MIT ([repo](https://github.com/openaleph/openaleph)) | Active (pushed 2026-12-03), small | Candidate *source system* for the document/adverse-media connector class. UX reference for cross-referencing and entity pages. |
| Datashare | Self-hosted document search and entity extraction built for journalists. | **AGPL-3.0** ([repo](https://github.com/ICIJ/datashare)) | Active | Connector-only. Good UX reference for batch document search and tagging. |

**Lesson (Judgement).** The Aleph story is a governance warning: a widely used open investigative platform changed model when funding pressure arrived. For us it argues for (a) a licence decision made once and documented, (b) a contributor agreement that does not let a future owner relicense quietly, and (c) keeping the canonical model and connector protocol as open specifications. See [licence-analysis.md](licence-analysis.md).

### 3.4 Entity resolution

| Project | What it is | Licence | Relevance |
|---|---|---|---|
| Splink | Probabilistic record linkage (Fellegi-Sunter) with DuckDB, Spark and other SQL backends; v5.0.0. | **MIT** ([repo](https://github.com/moj-analytical-services/splink), [PyPI](https://pypi.org/project/splink/)) | **Adopt (bundled, optional feature).** Runs on the DuckDB workspace we already have. Used only for *within-investigation* candidate linking ("these three records may be the same person"), always shown as a hypothesis with match weights, never as ground truth. |
| Senzing | Commercial real-time ER engine; Python SDK wrapper is Apache-2.0 ([PyPI](https://pypi.org/project/senzing/)) but the engine is proprietary and priced per data-source record ([pricing](https://senzing.com/pricing)). | Commercial | Integrate via the entity-resolution connector class if a firm already licenses it. |
| Zingg | ML-based ER on Spark. | **AGPL-3.0** ([repo](https://github.com/zinggAI/zingg)) | Avoid bundling; connector only. |
| dedupe | Active-learning deduplication library. | MIT ([repo](https://github.com/dedupeio/dedupe)) | Last push July 2025; treat as stale. Not adopted. |

**Judgement.** Enterprise-wide entity resolution is a platform in its own right and is explicitly out of scope. Most target firms already have an ER/network-analytics platform; we read its resolved entities and networks through a connector. Splink covers the gap for small deployments and ad-hoc linking.

### 3.5 Graph visualisation and link-analysis tools

Commercial link-analysis toolkits (the Linkurious/Ogma, Cambridge Intelligence, yFiles and Tom Sawyer class) are widely used in investigation products, but are proprietary per-developer or per-deployment licences and cannot ship in a source-available product that others must be free to use. Graphistry's Python client is BSD-3 ([repo](https://github.com/graphistry/pygraphistry)) but the GPU server is commercial. **Decision: avoid; build the link-analysis canvas on permissive libraries** (section 7.12). The commercial tools remain useful as UX benchmarks: expand-on-demand, combos/grouping, time bar filtering, path highlighting and pinning are the table stakes analysts expect.

### 3.6 Open-source "LLM AML copilot" projects

A GitHub search surfaced roughly ten repositories. From README-level review only (code and evaluation claims were **not** audited):

| Repository | Notable idea | Source |
|---|---|---|
| WalkwithOJ/AML-copilot | PII redaction before the LLM and a hash-chained audit log. | [repo](https://github.com/WalkwithOJ/AML-copilot) |
| amdhd/aml-copilot | GNN detector plus LangGraph narrative drafting; every citation verified in plain Python; human gate. | [repo](https://github.com/amdhd/aml-copilot) |
| 999Aadil-NULL/sentinel-aml | Scorecard ranking, peer groups, typology RAG, code validator for numbers and citations. | [repo](https://github.com/999Aadil-NULL/sentinel-aml) |
| ErayKulkizaga/TriageLedger | Read-only LangGraph + MCP investigation copilot over a ledger. | [repo](https://github.com/ErayKulkizaga/TriageLedger) |
| Kazolah/aml-investigation-agent | LangGraph workflow with compliance gates and model-governance framing for a Canadian regulator's guideline. | [repo](https://github.com/Kazolah/aml-investigation-agent) |
| sehaj-deep/aml-investigation-agent, codejay411/AI-Money-Laundering-Assistant-System, mitul-goswami/AgenticAML, Sh-reddie/SentinelAML, likitha-reddy-ux/Graph-Based-AML-Investigation-Workflow | Variations on supervisor/sub-agent LangGraph pipelines with SAR drafting and human approval, on local or hosted models. | [1](https://github.com/sehaj-deep/aml-investigation-agent), [2](https://github.com/codejay411/AI-Money-Laundering-Assistant-System), [3](https://github.com/mitul-goswami/AgenticAML), [4](https://github.com/Sh-reddie/SentinelAML), [5](https://github.com/likitha-reddy-ux/Graph-Based-AML-Investigation-Workflow) |

**Judgement.** These confirm that the *patterns* we have chosen (LangGraph, human gate, deterministic citation validation, PII redaction, hash-chained audit) are already common practice in community projects. None appears to offer a connector framework for real TM/case systems, a semantic layer, a reversible tokenisation vault, model admission testing, an investigator-grade UI, or a documentation pack; all are single-author demonstrations on public datasets. They are not adoption candidates. They are worth a one-day read during Phase 0 for ideas and for test cases.

---

## 4. Part A: research and benchmarks worth knowing

| Item | Finding | Why it matters | Source |
|---|---|---|---|
| "L1 AML Bench" (Dec 2026, published and graded by an AI-agent vendor; not independently verified) | 14 general-purpose models, 79 anonymised alerts, 11,279 graded attempts. Models matched the analyst's escalation decision in 65% of attempts, but only 28% met both the decision **and** the documentation standard; best model passed 43%. Eight of 14 models missed necessary escalations more often than they over-flagged; a common failure was spotting a red flag then dismissing it with an explanation the evidence did not support. Pass rates fell from about 47% (1-3 counterparties) to 13% (10+). | Directly supports three design choices: (1) the record, not just the label, must be evaluated (citation-faithfulness metrics); (2) dismissal reasoning needs a dedicated "counter-evidence required" check, because false negatives are the costly error; (3) multi-counterparty analysis must be done by deterministic graph/SQL engines, not by the model reading rows. | [summary](https://truthtechnologies.com/ai-aml-investigations-benchmark) |
| "Co-Investigator AI" (arXiv 2509.08380, Sep 2025) | Agentic SAR-narrative framework: planning, typology detection, external intelligence, a validation "agent-as-judge", and a privacy guard layer; humans in the loop. The abstract reports no quantitative results. | Architectural precedent for a privacy layer plus a validation agent. Our stance is stricter: validation of citations is deterministic first, LLM-assisted second. | [arXiv](https://arxiv.org/abs/2509.08380) |
| "Agentic AI for Financial Crime Compliance" (arXiv 2509.13137, Sep 2025) | Academic treatment of agentic designs for FCC. Not reviewed in depth. | Reading list for Phase 0. | [arXiv](https://arxiv.org/pdf/2509.13137) `[UNVERIFIED content]` |

---

## 5. Positioning: gaps, lessons, things to avoid

### 5.1 Gap analysis

| Need | Commercial agents | Open-source building blocks | This product |
|---|---|---|---|
| Works across any TM / case / data stack | Mostly tied to the vendor platform; a few overlays emerging | Engines, not overlays | Connector framework with generic classes; vendor-neutral by design |
| Cannot act on source systems | Trending toward auto-disposition; RPA-style agents act in UIs | Demos have "human gates" but usually share write paths | **No write verb in the SDK**, read-only credentials, egress allow-lists, query validators; recommendation only |
| Every claim traceable to a record | Asserted ("traceable", "explainable"); mechanism not public | A few demos validate citations in code | Evidence ledger with content hashes; deterministic citation checker; click-through chips in the UI |
| Replay of a past recommendation | Not described publicly | Absent | Pinned model, prompt, indicator-pack, connector and mapping versions; time-travel on checkpoints |
| Names and identifiers kept from the model | Data stays in the vendor's perimeter, with the vendor's model | One demo redacts PII (irreversibly) | Reversible per-investigation tokenisation vault; policy-as-code per field and model tier |
| Choice of model, including local | Vendor's choice; sometimes "model-agnostic" | Demos support Ollama or one API | Provider port, capability negotiation, model admission suite |
| Model-risk documentation a bank can adopt | Under NDA, vendor-specific | Absent | Open model/system card template, validation framework, evaluation harness, RACI, KRIs |
| Independent, reproducible evaluation | Vendor-run numbers | Public datasets, no shared harness | Synthetic golden sets and harness shipped with the product; shadow-mode measurement |
| Investigator-grade exploration UI | Strong inside each vendor suite | Aleph-family tools for documents; no AML workbench | Workbench with graph, timeline, flows, pivot, evidence board; chat is one pane |
| Cost / lock-in | Per-alert or per-seat SaaS pricing; data gravity | Free components | Free to use and modify internally; no resale |

### 5.2 What to learn from others

1. **Start narrow by alert type.** The largest vendor rollout began with a single typology (cash structuring) before adding flow-of-funds ([source](https://verafin.com/news/nasdaq-verafin-announces-expansion-of-its-agentic-ai-workforce/)). Our MVP should likewise validate two or three alert families end-to-end rather than claim generality.
2. **Retrospective comparison against historical human decisions is the accepted proof.** A vendor case study did exactly this ([source](https://fintech.global/2026/09/02/hawks-ai-agent-matches-analyst-accuracy-in-aml-reviews/)); it is our shadow mode.
3. **Plain-language procedure definition is valued.** A "task builder" that lets compliance staff describe investigation steps in English was reported ([source](https://sphinxhq.com/blog-posts/unit21-alternatives) `[UNVERIFIED]`). Our equivalent is declarative, reviewable indicator packs and adjudication rubrics, which are safer because they are versioned and testable.
4. **Agent governance is a selling point.** Our tool allow-lists, policy engine and audit chain should be presented as that layer, not hidden in the architecture.
5. **Keep data inside the perimeter and say so plainly** ([source](https://www.fisglobal.com/about-us/media-room/press-release/2026/fis-brings-agentic-ai-to-banking-with-anthropic-starting-with-financial-crimes)). Buyers respond to it.
6. **MCP is how data vendors are starting to expose content to agents** ([source](https://amlwatcher.com/blog/top-agentic-ai-in-aml-compliance-providers/)). The MCP bridge in the plugin framework is therefore needed early.

### 5.3 What to avoid

1. **Headline automation percentages.** "X% of alerts closed without a human" is the wrong metric for an advisory tool and invites the wrong regulatory conversation. Our metrics are agreement, missed-escalation rate, citation faithfulness and analyst time-to-evidence.
2. **Letting the model read raw rows.** The benchmark's collapse on 10+ counterparties (section 4) is what happens. Deterministic engines compute; the model reasons over summaries.
3. **Persuasive dismissals.** A fluent "close as false positive" rationale is the most dangerous output. Closing recommendations must carry a higher evidence bar than escalations (see [agent-graphs.md](agent-graphs.md)).
4. **Becoming a case manager or a TM engine.** Every adjacent open-source project that grew into a platform took on a maintenance burden and a licensing dilemma. We persist only our own advisory records.
5. **Dependence on a single sponsor-controlled open-core component at the centre.** 2025-2026 saw an embedded graph database archived after acquisition, an object store's community edition archived, an LLM gateway archived, a guardrail library archived, and an investigative platform closed (sections 3.3 and 9). Central components must be foundation-governed or trivially replaceable behind a port.
6. **RPA-style "agent uses the analyst's UI".** It cannot be made read-only, it defeats audit attribution and it is fragile. Connectors use APIs or read replicas only.

---

## 6. Part B: decision vocabulary and selection rules

| Decision | Meaning |
|---|---|
| **Adopt-bundle** | Shipped in our images or as a pinned dependency. Must be permissive (MIT, BSD, Apache-2.0, ISC, PostgreSQL licence; MPL-2.0 only as an unmodified separate component). |
| **Adopt-optional-external** | We document and test against it and may include it in an *opt-in* Compose profile or Helm sub-chart pulled from upstream, but the product runs without it. Used for permissive but heavyweight components, and for anything a firm usually already operates. |
| **Integrate-via-connector** | An external system the customer owns. We ship or document a connector; none of its code is in our distribution. The only acceptable route for AGPL, GPL, SSPL, BSL, ELv2 and commercial software. |
| **Build** | We write it. Reserved for the product's differentiators and for thin glue. |
| **Avoid** | Not used, with the reason stated. |

Selection rules (Judgement), in priority order:

1. Licence compatible with the project's intent (hard gate).
2. Governance: foundation-hosted or multi-vendor beats single-vendor open core; single-vendor is acceptable only behind a port we own.
3. Works air-gapped with no phone-home and no licence key.
4. Operable by a bank platform team: fewest new stateful services. PostgreSQL does as much as it reasonably can.
5. Maturity and activity (release cadence, last push, known production use).
6. Fit to the read-only, evidence-first design.

---

## 7. Part B: build-vs-adopt matrix by category

Maturity key: **High** = widely deployed, foundation or large-vendor backed, active this month; **Med** = active, smaller community or single vendor; **Low** = young, stale or archived. Stars and dates are from the GitHub API on 2026-12-06.

### 7.1 Agent orchestration

| Candidate | Licence | Maturity / activity | Fit | Risk | Decision |
|---|---|---|---|---|---|
| LangGraph library (`langgraph` 1.2.x) + `langgraph-checkpoint-postgres` 3.x | MIT ([repo](https://github.com/langchain-ai/langgraph), [PyPI](https://pypi.org/project/langgraph-checkpoint-postgres/)) | High; daily commits | Durable graphs, interrupts, checkpoints, time-travel: matches the four-graph design | Single-vendor; API churn between majors | **Adopt-bundle**, wrapped behind our own graph-runtime port |
| `langchain-core` (thin use only) | MIT ([repo](https://github.com/langchain-ai/langchain)) | High | Chat-model and tool interfaces | Abstraction creep | **Adopt-bundle**, restricted by lint rule to core interfaces |
| LangGraph Server / `langgraph-api` | **Elastic-2.0** ([PyPI](https://pypi.org/project/langgraph-api/)) | High | Convenient run/thread API and Studio | Licence conflicts with our distribution rule; couples us to a commercial control plane | **Avoid**; build the thin run/stream API ourselves on FastAPI |
| Pydantic AI | MIT ([repo](https://github.com/pydantic/pydantic-ai)) | High | Excellent typed structured output | A second agent framework adds surface | **Avoid as framework**; plain Pydantic models for all schemas |
| LlamaIndex | MIT ([repo](https://github.com/run-llama/llama_index)) | High | Document RAG helpers | Overlaps; we need little RAG | **Avoid** for now |
| Temporal as agent runtime | MIT ([repo](https://github.com/temporalio/temporal)) | High | Strong durability | Heavy cluster; duplicates checkpointing | **Avoid** in core (see 7.17) |

### 7.2 LLM gateway and provider access

| Candidate | Licence | Maturity | Fit | Risk | Decision |
|---|---|---|---|---|---|
| Own provider port + native adapters (Anthropic incl. Bedrock/Vertex, OpenAI/Azure, OpenAI-compatible) | n/a | n/a | Required for capability negotiation, tier enforcement and model admission | Small ongoing maintenance | **Build** (thin) |
| LiteLLM proxy / SDK 1.x | MIT outside `enterprise/` directory, which has its own licence ([repo](https://github.com/BerriAI/litellm)) | High activity; fast-moving, frequent releases | One OpenAI-compatible endpoint over 100+ providers, budgets, fallbacks | Open-core; large dependency and attack surface; must exclude the enterprise directory from any build | **Adopt-optional-external**: supported as "any OpenAI-compatible gateway", not bundled |
| Portkey Gateway | MIT ([repo](https://github.com/Portkey-AI/gateway)) | Med | Lightweight TypeScript gateway | Smaller community | **Adopt-optional-external** (same adapter) |
| Envoy AI Gateway / kgateway | Apache-2.0 ([repo](https://github.com/kgateway-dev/kgateway)) | Med-High, CNCF ecosystem | Fits firms standardised on Envoy | Kubernetes-only | **Adopt-optional-external** |
| TensorZero | Apache-2.0, **archived June 2026** ([repo](https://github.com/tensorzero/tensorzero)) | Low | - | Abandoned | **Avoid** |
| Ollama / vLLM / llama.cpp servers | MIT / Apache-2.0 / MIT ([Ollama](https://github.com/ollama/ollama), [vLLM](https://github.com/vllm-project/vllm)) | High | Local T0 tier; all speak the OpenAI-compatible API | Model weights carry their own licences (firm's responsibility) | **Adopt-optional-external**; Ollama in the eval Compose profile |

### 7.3 Tracing, LLM observability and platform observability

| Candidate | Licence | Maturity | Fit | Risk | Decision |
|---|---|---|---|---|---|
| OpenTelemetry SDK + Collector, GenAI semantic conventions | Apache-2.0 ([PyPI](https://pypi.org/project/opentelemetry-sdk/)) | High, CNCF | Vendor-neutral traces/metrics/logs | GenAI conventions still evolving | **Adopt-bundle** |
| OpenLLMetry instrumentation | Apache-2.0 ([repo](https://github.com/traceloop/openllmetry)) | Med | Auto-instrumentation for LLM calls | Must scrub prompts before export | **Adopt-optional**, off by default |
| Langfuse (self-hosted) | MIT core, `ee/` directories separately licensed; acquired by ClickHouse Jan 2026, which states the core stays MIT ([repo](https://github.com/langfuse/langfuse), [announcement](https://clickhouse.com/blog/clickhouse-acquires-langfuse-open-source-llm-observability)) | High | Trace UI, prompt management, datasets, scores | Needs ClickHouse + Redis-compatible cache + S3 in addition to Postgres: four extra stateful services; stores prompt content (tokenised only) | **Adopt-optional-external** |
| Arize Phoenix | **Elastic-2.0** ([repo](https://github.com/Arize-ai/phoenix)) | High | Good trace + eval UI, single container | Not permissive | **Integrate only as an external OTLP endpoint**; never bundle |
| Comet Opik | Apache-2.0 ([repo](https://github.com/comet-ml/opik)) | Med-High | Tracing + evals, permissive | Single vendor | **Adopt-optional-external** (permissive alternative to Phoenix) |
| MLflow (tracing + model registry) | Apache-2.0 ([repo](https://github.com/mlflow/mlflow)) | High, LF project | Many banks already run it for model inventory | Heavier than needed | **Adopt-optional-external**; export admission results to it |
| LangSmith | Proprietary SaaS (client SDK MIT) | High | Best LangGraph integration | SaaS, data leaves perimeter | **Avoid by default**; firm may enable |
| Grafana / Prometheus stack | Grafana is **AGPL-3.0** ([repo](https://github.com/grafana/grafana)); Prometheus Apache-2.0 | High | Standard ops dashboards | AGPL | **Integrate** with the firm's existing stack via OTLP/Prometheus endpoints; ship dashboard JSON only. Perses (Apache-2.0, [repo](https://github.com/perses/perses)) is the permissive option for the eval stack |

**Judgement.** The authoritative record of every model call (inputs after tokenisation, outputs, versions, cost) lives in *our own* Postgres audit/evidence schema because it is a regulatory record and has to outlive any telemetry tool. Tracing tools are a convenience on top and can be swapped.

### 7.4 Evaluation frameworks

| Candidate | Licence | Maturity | Fit | Risk | Decision |
|---|---|---|---|---|---|
| Inspect AI | MIT ([repo](https://github.com/UKGovernmentBEIS/inspect_ai)) | High; maintained by a government AI safety body | Task/solver/scorer model, sandboxing, model-agnostic, good logs; suits agentic and admission evals | Younger ecosystem of scorers | **Adopt-bundle** (dev/CI and model-admission runner) |
| promptfoo | MIT ([repo](https://github.com/promptfoo/promptfoo)) | High | YAML test matrices, red-team plugins, CI friendly | Node toolchain in a Python backend; vendor has commercial tier | **Adopt-optional** for prompt regression and red-team in CI |
| DeepEval | Apache-2.0 ([repo](https://github.com/confident-ai/deepeval)) | High | Pytest-style LLM metrics (faithfulness, hallucination) | LLM-judge metrics need calibration; vendor cloud upsell | **Adopt-optional**; use selected metrics only |
| Ragas | Apache-2.0 ([repo](https://github.com/vibrantlabsai/ragas)) | Med (repo moved organisations) | RAG metrics | We do little classic RAG | **Avoid** for now |
| Giskard OSS, TruLens | Apache-2.0 / MIT ([Giskard](https://github.com/Giskard-AI/giskard-oss), [TruLens](https://github.com/truera/trulens)) | Med | Scans, feedback functions | Overlap | **Avoid** for now |
| Own harness: golden synthetic alerts, disposition scoring, citation-faithfulness checker, consistency and fairness slices | n/a | n/a | Domain-specific; the core of the MRM story | Effort | **Build**, on top of Inspect AI and pytest |

### 7.5 Red-team and guardrail tooling

| Candidate | Licence | Maturity | Fit | Risk | Decision |
|---|---|---|---|---|---|
| garak | Apache-2.0 ([repo](https://github.com/NVIDIA/garak)) | High | Probe library for model-level weaknesses | Model-level, not app-level | **Adopt-optional** in the model-admission suite |
| PyRIT | MIT; moved to [microsoft/PyRIT](https://github.com/microsoft/PyRIT) (old Azure repo archived) | High | Multi-turn attack orchestration against our API | Learning curve | **Adopt-optional** for scheduled red-team runs |
| promptfoo red-team | MIT | High | App-level injection suites from config | - | **Adopt-optional** (same tool as 7.4) |
| LLM Guard | MIT, **archived July 2026** ([repo](https://github.com/protectai/llm-guard)) | Low | - | Abandoned | **Avoid** |
| NeMo Guardrails | Apache-2.0 ([repo](https://github.com/NVIDIA-NeMo/Guardrails)) | Med-High | Dialogue rails | Adds a DSL and extra model calls; our guardrails are deterministic graph nodes | **Avoid** |
| Guardrails AI | Apache-2.0 ([repo](https://github.com/guardrails-ai/guardrails)) | Med | Output validators | Pydantic validation covers it | **Avoid** |
| Llama Guard / Prompt Guard class classifiers | Mixed model licences ([repo](https://github.com/meta-llama/PurpleLlama)) | Med | Optional injection classifier on tool outputs | Model licence terms vary; false positives | **Adopt-optional-external**, firm's choice |
| Own injection defence: untrusted-content envelopes, tool-output quarantine, no-write tool surface, output schema validation, adversarial fixtures | n/a | n/a | Structural defence | - | **Build** |

### 7.6 PII detection and tokenisation

| Candidate | Licence | Maturity | Fit | Risk | Decision |
|---|---|---|---|---|---|
| Presidio (analyzer + anonymizer) 2.2.x | MIT ([PyPI](https://pypi.org/project/presidio-analyzer/)); repository now under a community organisation rather than its original corporate owner ([repo](https://github.com/data-privacy-stack/presidio)) - governance change, primary statement not found `[UNVERIFIED]` | High | Recogniser framework, custom patterns (IBAN, sort code, SWIFT/BIC, LEI), pluggable NER | NER recall on rare names and non-English text is imperfect; governance transition to watch | **Adopt-bundle** as the free-text backstop |
| spaCy models | MIT code ([repo](https://github.com/explosion/spaCy)); model licences vary | High | Default NER behind Presidio | Check each model's licence | **Adopt-bundle** (permissively licensed models only) |
| GLiNER | Apache-2.0 ([repo](https://github.com/urchade/GLiNER)) | Med | Zero-shot NER, better on unusual entity types | Heavier inference; weights licence per model | **Adopt-optional** recogniser |
| Commercial tokenisation / privacy vault services | Commercial | High | Format-preserving tokenisation at enterprise scale | Cost, another external dependency | **Integrate-via-connector** (vault backend port) |
| Reversible per-investigation surrogate vault, field-classification-driven, with rehydration API | n/a | n/a | No off-the-shelf component gives consistent typed surrogates across graph, tables and text with policy hooks | Must be very well tested (leakage benchmark) | **Build** |

### 7.7 Policy engine and authorisation

| Candidate | Licence | Maturity | Fit | Risk | Decision |
|---|---|---|---|---|---|
| Open Policy Agent (Rego) | Apache-2.0 ([repo](https://github.com/open-policy-agent/opa)) | High, CNCF graduated | General policy: field-to-model-tier rules, tool allow-lists, ABAC; already known to bank platform teams; also used for Kubernetes admission | Rego learning curve; policy testing discipline needed | **Adopt-bundle** (sidecar or embedded WASM) |
| Cedar | Apache-2.0 ([repo](https://github.com/cedar-policy/cedar)) | Med-High | Readable, analysable authorisation language; formal verification tooling | Narrower than Rego for data-shaping policies; smaller ecosystem | **Evaluate in Phase 0** as the language for *user* authorisation; keep OPA baseline |
| OpenFGA / SpiceDB | Apache-2.0 ([OpenFGA](https://github.com/openfga/openfga), [SpiceDB](https://github.com/authzed/spicedb)) | High | Relationship-based access (case membership, ethical walls) at scale | Another stateful service | **Adopt-optional-external** if case-level relationships outgrow Postgres row-level security |
| Cerbos | Apache-2.0 ([repo](https://github.com/cerbos/cerbos)) | Med-High | YAML policies, simple | Overlaps OPA | **Avoid** (one engine only) |
| PostgreSQL row-level security | PostgreSQL licence | High | Defence-in-depth for need-to-know on our own store | Complexity in migrations | **Adopt-bundle** |

### 7.8 Identity provider

| Candidate | Licence | Maturity | Fit | Risk | Decision |
|---|---|---|---|---|---|
| Any OIDC/SAML IdP the firm already runs | n/a | n/a | Production reality | - | **Integrate** (standards only; no vendor SDK) |
| Keycloak | Apache-2.0 ([repo](https://github.com/keycloak/keycloak)) | High, CNCF | Eval stack IdP, SAML bridge, token exchange | Operational weight | **Adopt-optional-external** (bundled in the eval Compose profile only) |
| Dex | Apache-2.0 ([repo](https://github.com/dexidp/dex)) | High | Lightweight OIDC federation | No user management | **Adopt-optional-external** alternative |
| ZITADEL | **AGPL-3.0** ([repo](https://github.com/zitadel/zitadel)) | High | - | Copyleft | **Avoid bundling** |

### 7.9 Secrets management

| Candidate | Licence | Maturity | Fit | Risk | Decision |
|---|---|---|---|---|---|
| Secret-reference abstraction (URI scheme resolved at runtime by a broker; nothing stored) | n/a | n/a | Required so no secret reaches DB, config, logs or the model | - | **Build** (thin) |
| OpenBao | MPL-2.0 ([repo](https://github.com/openbao/openbao)) | Med-High, LF project | Dynamic database credentials, PKI, transit; drop-in API for the eval stack | Smaller ecosystem than its parent | **Adopt-optional-external** (eval profile); run as an unmodified separate service |
| HashiCorp Vault | **BSL 1.1** ([repo](https://github.com/hashicorp/vault)) | High | Many banks run it | Not permissive; never bundled | **Integrate** (same API adapter as OpenBao) |
| Cloud secret managers | Commercial services | High | Native in cloud deployments | Per-cloud adapters | **Integrate** |
| External Secrets Operator | Apache-2.0 ([repo](https://github.com/external-secrets/external-secrets)) | High, CNCF | Kubernetes projection of external secrets | Kubernetes only | **Adopt-optional-external** (Helm documentation) |
| SOPS | MPL-2.0 ([repo](https://github.com/getsops/sops)) | High, CNCF | Encrypted GitOps values | Static secrets only | **Adopt-optional** |
| Infisical | MIT core + `ee/` ([repo](https://github.com/Infisical/infisical)) | Med-High | - | Open core; redundant | **Avoid** |

### 7.10 Relational store and analytics engine

| Candidate | Licence | Maturity | Fit | Risk | Decision |
|---|---|---|---|---|---|
| PostgreSQL 16+ | PostgreSQL licence | High | System of record, checkpoints, audit hash chain, job queue, vectors | Single primary to operate well | **Adopt-bundle** (firm may supply managed Postgres) |
| DuckDB 2.x | MIT ([repo](https://github.com/duckdb/duckdb), [PyPI](https://pypi.org/project/duckdb/)) | High; foundation-held IP | Per-investigation analytic workspace over Parquet handles; windowing, aggregation, sampling | In-process: isolate per investigation, cap memory, disable extension auto-install and external access | **Adopt-bundle** |
| Apache Arrow / Parquet | Apache-2.0 ([repo](https://github.com/apache/arrow)) | High | Interchange format between connectors, workspace and browser | - | **Adopt-bundle** |
| Polars / pandas | MIT / BSD-3 ([Polars](https://github.com/pola-rs/polars), [PyPI pandas](https://pypi.org/project/pandas/)) | High | Dataframe steps in deterministic tools | Two dataframe libraries is one too many | **Adopt-bundle Polars**; pandas only where a library requires it |
| sqlglot | MIT ([repo](https://github.com/tobymao/sqlglot)) | High | Parse and validate SQL as read-only, dialect transpile for SQL connectors | Parser coverage of exotic dialects | **Adopt-bundle** (core of the SQL query validator) |
| Ibis | Apache-2.0 ([repo](https://github.com/ibis-project/ibis)) | High | Backend-portable expressions | Extra abstraction | **Evaluate** for SQL/warehouse connectors |
| ClickHouse / Doris | Apache-2.0 | High | Large-scale OLAP | Not needed by us | **Integrate-via-connector** only |

### 7.11 Graph analytics and graph databases

| Candidate | Licence | Maturity | Fit | Risk | Decision |
|---|---|---|---|---|---|
| NetworkX 3.x | BSD-3 ([repo](https://github.com/networkx/networkx)) | High | Rich algorithm catalogue for investigation-sized subgraphs | Slow above roughly 10^5-10^6 edges | **Adopt-bundle** |
| rustworkx | Apache-2.0 ([repo](https://github.com/Qiskit/rustworkx)) | Med-High | Fast paths, centrality, components | Smaller algorithm set | **Adopt-bundle** for hot paths |
| python-igraph | **GPL-2.0** ([repo](https://github.com/igraph/python-igraph)) | High | - | Copyleft | **Avoid** |
| DuckDB SQL (recursive CTEs, property-graph extension where stable) | MIT | High | Flow tracing and k-hop expansion directly on the workspace | Extension maturity `[UNVERIFIED]` | **Adopt-bundle** (plain SQL first) |
| Kuzu | MIT, **archived 10 Oct 2025** after the company was acquired ([repo](https://github.com/kuzudb/kuzu), [news](https://www.theregister.com/2025/10/14/kuzudb_abandoned/)) | Low | Was the natural embedded graph DB | Abandoned | **Avoid** |
| LadybugDB (community fork of Kuzu) | MIT ([repo](https://github.com/LadybugDB/ladybug)) | Low-Med; active but young | Embedded Cypher | Bus factor; too early | **Watch**; not adopted |
| Apache AGE (openCypher on PostgreSQL) | Apache-2.0 ([repo](https://github.com/apache/age)) | Med | Graph persistence without a new service | Extension availability on managed Postgres; performance | **Adopt-optional** if persistent cross-investigation graphs become necessary |
| Neo4j Community | **GPL-3.0** ([repo](https://github.com/neo4j/neo4j)); official drivers Apache-2.0 | High | Many firms have it | Copyleft server | **Integrate-via-connector** (read-only Cypher, validated) |
| Memgraph | **BSL 1.1 / enterprise licence** ([repo](https://github.com/memgraph/memgraph)) | High | - | Not permissive | **Integrate-via-connector** only |
| FalkorDB | **SSPL-1.0 or AGPL-3.0** ([repo](https://github.com/FalkorDB/FalkorDB)) | Med | - | Copyleft | **Integrate-via-connector** only |
| JanusGraph, Apache HugeGraph, ArcadeDB | Apache-2.0 ([JanusGraph](https://github.com/JanusGraph/janusgraph), [HugeGraph](https://github.com/apache/hugegraph), [ArcadeDB](https://github.com/ArcadeData/arcadedb)) | Med | Permissive external graph stores | Operational weight | **Integrate-via-connector**; ArcadeDB is the permissive choice for a demo graph store |
| Customer's ER / network-analytics platform | Commercial | High | Source of resolved entities and scored networks | API and licence terms vary | **Integrate-via-connector** (entity-resolution/graph-analytics class) |

**Judgement.** We do not need a graph database of our own in the MVP. An investigation's subgraph (hundreds to low tens of thousands of nodes) is materialised from connector results into the DuckDB workspace and analysed in-process. This removes the most licence-hazardous category from the bundle.

### 7.12 Entity resolution, screening and search

Covered in sections 3.2 and 3.4; consolidated decisions:

| Candidate | Licence | Decision |
|---|---|---|
| Splink 5 | MIT | **Adopt-bundle** (optional feature; hypotheses only) |
| nomenklatura / FtM | MIT | **Adopt-optional** (name matching, import/export mapping) |
| Senzing | Commercial engine | **Integrate-via-connector** |
| Zingg | AGPL-3.0 | **Integrate-via-connector** / avoid |
| yente | MIT (data CC BY-NC or commercial) | **Integrate-via-connector**; opt-in eval profile, no data shipped |
| Commercial screening providers | Commercial | **Integrate-via-connector** (screening/watchlist class) |
| OpenSearch | Apache-2.0 ([repo](https://github.com/opensearch-project/OpenSearch)), LF-governed | **Integrate-via-connector** (primary search-index class target); **Adopt-optional-external** for the demo data store |
| Elasticsearch | AGPL-3.0 / SSPL / ELv2 triple licence ([repo](https://github.com/elastic/elasticsearch)) | **Integrate-via-connector** only; use a permissively licensed client and plain REST |
| PostgreSQL full-text + `pg_trgm` | PostgreSQL licence | **Adopt-bundle** for searching our own store (notes, evidence, saved searches) |

### 7.13 Embeddings and vector store

| Candidate | Licence | Maturity | Fit | Risk | Decision |
|---|---|---|---|---|---|
| pgvector | PostgreSQL-style licence ([repo](https://github.com/pgvector/pgvector)) | High | Typology/indicator retrieval and document-chunk search inside the existing database | Scale ceiling far above our needs | **Adopt-bundle** (optional extension) |
| Qdrant / LanceDB / Chroma | Apache-2.0 ([Qdrant](https://github.com/qdrant/qdrant), [LanceDB](https://github.com/lancedb/lancedb), [Chroma](https://github.com/chroma-core/chroma)) | High | Dedicated vector stores | Extra service for little gain | **Avoid** for now |
| Local embedding models served by the same local runtime as the LLM | Model-specific | - | Keeps document text in the perimeter | Model licence per weights | **Adopt-optional-external** |

**Judgement.** Vector search is a minor feature here. Indicator packs and rubrics are small and structured, so they are retrieved by key. Embeddings are only justified for adverse-media and document chunks.

### 7.14 BI and dashboards

| Candidate | Licence | Fit | Decision |
|---|---|---|---|
| Apache Superset | Apache-2.0 ([repo](https://github.com/apache/superset)) | Operational/MI dashboards over our Postgres (KPIs, KRIs, drift) | **Adopt-optional-external**; ship dashboard definitions |
| Metabase | **AGPL-3.0** + commercial ([repo](https://github.com/metabase/metabase)) | - | **Avoid bundling**; firm may point its own at our read-only reporting schema |
| Grafana | **AGPL-3.0** | Ops metrics | **Integrate** (see 7.3) |
| Evidence, Rill | MIT / Apache-2.0 ([Evidence](https://github.com/evidence-dev/evidence), [Rill](https://github.com/rilldata/rill)) | BI-as-code | Not needed |
| In-product governance dashboards (agreement rates, missed-escalation, citation faithfulness, override reasons) | n/a | Part of the MRM story and must respect our access model | **Build** with the product's own chart stack |

### 7.15 Front-end libraries

| Area | Candidate | Licence | Maturity | Fit / risk | Decision |
|---|---|---|---|---|---|
| Framework | React 19 + Vite SPA | MIT | High | No SSR server to harden; static assets suit air-gapped | **Adopt-bundle** |
| Routing/data | TanStack Router, Query, Table, Virtual | MIT ([repo](https://github.com/TanStack/table)) | High | Headless, typed | **Adopt-bundle** |
| Components | Radix primitives + shadcn/ui pattern | MIT ([Radix](https://github.com/radix-ui/primitives), [shadcn/ui](https://github.com/shadcn-ui/ui)) | High | Accessible primitives; code is copied in, so no runtime lock-in | **Adopt-bundle** |
| Components (alt) | React Aria Components | Apache-2.0 ([repo](https://github.com/adobe/react-spectrum)) | High | Strongest accessibility for complex widgets (grids, date pickers) | **Adopt selectively** where Radix is weak; decide in UI spike |
| Data grid | AG Grid Community | MIT for community packages; `ag-grid-enterprise` is commercial ([repo](https://github.com/ag-grid/ag-grid)) | High | Fast grid; but pivoting, row grouping, server-side row model and integrated charts are Enterprise-only | **Adopt-bundle (Community only)** with a CI rule banning the enterprise package; or TanStack Table throughout if the spike shows it is enough |
| Pivot / large tables | Perspective | Apache-2.0 ([repo](https://github.com/perspective-dev/perspective)) | High (repo moved from its original foundation organisation to a project organisation `[UNVERIFIED]` governance detail) | WASM pivot, group-by, streaming Arrow | **Adopt-bundle** for pivot views |
| In-browser SQL | DuckDB-WASM | MIT ([repo](https://github.com/duckdb/duckdb-wasm)) | High | Client-side slicing of result handles the user is entitled to see | **Adopt-bundle** |
| Charts | Apache ECharts | Apache-2.0 ([repo](https://github.com/apache/echarts)) | High, ASF | Sankey, timeline, heatmap, calendar, graph; canvas performance | **Adopt-bundle** (primary) |
| Charts (alt) | Plotly.js, Recharts, visx, Observable Plot, Vega-Lite | MIT / MIT / MIT / ISC / BSD-3 ([Plotly](https://github.com/plotly/plotly.js), [Vega-Lite](https://github.com/vega/vega-lite)) | High | Vega-Lite's grammar is a good model for our view-spec schema | **Avoid as second runtime**; borrow Vega-Lite ideas for the spec |
| Charts (trap) | Highcharts, amCharts and similar | Commercial | - | Not free for commercial use | **Avoid** |
| Graph canvas | Cytoscape.js | MIT ([repo](https://github.com/cytoscape/cytoscape.js)) | High | Rich interaction model, compound nodes, layouts, extensions; canvas renderer comfortable to a few thousand elements | **Adopt-bundle** (primary link-analysis canvas) |
| Graph canvas (large) | Sigma.js + graphology | MIT ([repo](https://github.com/jacomyal/sigma.js)) | High | WebGL for tens of thousands of nodes; graphology algorithms client-side | **Adopt-bundle** for the "network overview" mode |
| Graph (alt) | AntV G6, reagraph, vis-network, force-graph, cosmos | MIT / Apache-2.0 / Apache-2.0 / MIT / MIT ([G6](https://github.com/antvis/G6), [vis-network](https://github.com/visjs/vis-network)) | Med-High | Viable alternatives | **Avoid** (two graph libraries is the limit) |
| Graph (trap) | Commercial link-analysis SDKs | Commercial | High | Licence | **Avoid** |
| Timeline | vis-timeline | Apache-2.0 OR MIT ([repo](https://github.com/visjs/vis-timeline)) | High | Swim-lane event timeline | **Adopt-bundle**; ECharts custom series as fallback |
| Map | MapLibre GL JS | BSD-3 ([repo](https://github.com/maplibre/maplibre-gl-js)) | High | Vector maps without a commercial token | **Adopt-bundle** |
| Map overlays | deck.gl | MIT ([repo](https://github.com/visgl/deck.gl)) | High | Arc/flow layers for cross-border movement | **Adopt-bundle** |
| Map tiles | Self-hosted vector tiles (e.g. PMTiles from open data) | Data licence (ODbL attribution) | - | Air-gapped; no third-party tile calls that could leak query geography | **Adopt-optional**; never default to an external tile service |
| Evidence board | xyflow (React Flow) | MIT ([repo](https://github.com/xyflow/xyflow)) | High | Node-based board for evidence cards and links | **Adopt-bundle** |
| Whiteboard (trap) | tldraw | Proprietary licence requiring a key in production ([repo](https://github.com/tldraw/tldraw)) | High | - | **Avoid**; Excalidraw (MIT, [repo](https://github.com/excalidraw/excalidraw)) if free-form sketching is wanted |
| Rich text / notebook | Tiptap | MIT core ([repo](https://github.com/ueberdosis/tiptap)) | High | Narrative draft editor with citation-chip nodes | **Adopt-bundle** (core packages only; check each extension) |
| Rich text (trap) | BlockNote | MPL-2.0 core, **GPL-3.0 "XL" packages** ([repo](https://github.com/TypeCellOS/BlockNote)) | High | Easy to pull a GPL package by accident | **Avoid** |

### 7.16 Generative-UI and streaming protocol

| Candidate | Licence | Maturity | Fit | Risk | Decision |
|---|---|---|---|---|---|
| AG-UI protocol (event types over SSE; Python and TS SDKs) | MIT ([repo](https://github.com/ag-ui-protocol/ag-ui)) | Med-High; fast-growing, vendor-led | Standard event vocabulary for run lifecycle, text deltas, tool calls, state snapshots/deltas, custom events; LangGraph adapter exists | Young spec; steward is a start-up | **Adopt the wire protocol** behind our own event port; pin the version |
| CopilotKit (React runtime for AG-UI) | MIT ([repo](https://github.com/CopilotKit/CopilotKit)) | High | Full chat and co-agent UI kit | Chat-centric assumptions; cloud features upsell | **Avoid as framework**; borrow patterns |
| assistant-ui | MIT ([repo](https://github.com/assistant-ui/assistant-ui)) | High | Good accessible chat primitives | Only covers the chat pane | **Adopt-optional** for the chat pane only |
| Vercel AI SDK UI | Apache-2.0 ([repo](https://github.com/vercel/ai)) | High | Stream protocol + hooks | Node-centric server side; another protocol | **Avoid** |
| A2UI (declarative agent-to-UI spec) | Apache-2.0 ([repo](https://github.com/a2ui-project/a2ui)) | Med; young | Declarative component catalogue idea matches our view-spec approach | Early; generic widgets, not investigation views | **Watch**; align vocabulary where cheap |
| MCP-UI / MCP "apps" | Apache-2.0 ([repo](https://github.com/MCP-UI-Org/mcp-ui)) | Med | UI resources returned by MCP servers | Would let a connector inject UI: unacceptable for untrusted plugins | **Avoid** |
| Typed view-spec schema (table, timeline, sankey, graph, map, comparison, indicator card, recommendation card) validated server-side, rendered by a fixed component registry | n/a | n/a | The model can only *select and parameterise* approved components bound to evidence handles; it never emits markup or code | Schema design effort | **Build** |

### 7.17 Background jobs and workflow

| Candidate | Licence | Maturity | Fit | Risk | Decision |
|---|---|---|---|---|---|
| LangGraph durable execution on the Postgres checkpointer | MIT | High | Long agent runs, resume, interrupts | Not a general job queue | **Adopt-bundle** (already chosen) |
| Procrastinate (PostgreSQL-backed task queue) | MIT ([repo](https://github.com/procrastinate-org/procrastinate)) | Med | Batch triage, shadow-mode runs, scheduled evals without adding a broker | Smaller community; throughput bounded by Postgres | **Adopt-bundle** for MVP |
| Celery (+ broker) | BSD-3 ([repo](https://github.com/celery/celery)) | High | Familiar | Needs a broker; Redis 8+ is RSALv2/SSPL/AGPL ([repo](https://github.com/redis/redis)), so use Valkey (BSD-3, [repo](https://github.com/valkey-io/valkey)) | **Adopt-optional** if scale demands |
| Temporal | MIT server ([repo](https://github.com/temporalio/temporal)) | High | Strongest durability guarantees of the options here | Cluster to operate | **Adopt-optional-external** for very large batch deployments |
| Dramatiq | **LGPL-3.0** ([repo](https://github.com/Bogdanp/dramatiq)) | High | - | Weak copyleft | **Avoid** |
| Hatchet, DBOS Transact, Taskiq | MIT ([Hatchet](https://github.com/hatchet-dev/hatchet), [DBOS](https://github.com/dbos-inc/dbos-transact-py), [Taskiq](https://github.com/taskiq-python/taskiq)) | Med | Postgres-centric durable execution | Young | **Watch** |
| Airflow / Dagster / Prefect | Apache-2.0 | High | Data pipelines | We are not an ETL product | **Avoid** |

### 7.18 Object store

| Candidate | Licence | Maturity | Fit | Risk | Decision |
|---|---|---|---|---|---|
| "Any S3-compatible endpoint" (cloud object storage or the firm's on-prem store) | n/a | High | Evidence snapshots and Parquet with object-lock/WORM where available | Feature variance (object lock, SSE) | **Integrate** (production default) |
| MinIO community | AGPL-3.0, **repository archived April 2026** ([repo](https://github.com/minio/minio)) | Low | - | Copyleft and discontinued | **Avoid** |
| SeaweedFS | Apache-2.0 ([repo](https://github.com/seaweedfs/seaweedfs)) | High | S3 API for the eval stack | Fewer S3 edge features | **Adopt-optional-external** (eval profile) |
| RustFS | Apache-2.0 ([repo](https://github.com/rustfs/rustfs)) | Med; very active but young | S3-compatible, MinIO-like | Maturity | **Watch** / alternative eval profile |
| Garage | **AGPL-3.0** ([repo](https://github.com/deuxfleurs-org/garage)) | Med | - | Copyleft | **Avoid bundling** |
| Local filesystem backend | n/a | - | Single-node evaluation without any object store | Not for production | **Build** (trivial adapter) |

### 7.19 Document parsing and OCR

| Candidate | Licence | Maturity | Fit | Risk | Decision |
|---|---|---|---|---|---|
| Docling | MIT ([repo](https://github.com/docling-project/docling)) | High; LF AI & Data hosted | Layout-aware PDF/Office parsing to structured output, runs locally | Model downloads must be mirrored for air-gapped | **Adopt-bundle** in the document-connector worker (out of process) |
| pypdf | BSD-3 ([repo](https://github.com/py-pdf/pypdf)) | High | Lightweight text extraction and metadata | No layout | **Adopt-bundle** |
| MarkItDown | MIT ([repo](https://github.com/microsoft/markitdown)) | High | Quick Office-to-text | Shallow | **Adopt-optional** |
| Apache Tika | Apache-2.0 ([repo](https://github.com/apache/tika)) | High | Broadest format coverage as a sidecar | JVM service | **Adopt-optional-external** |
| Tesseract | Apache-2.0 ([repo](https://github.com/tesseract-ocr/tesseract)) | High | OCR fallback | Accuracy on poor scans | **Adopt-optional** |
| PaddleOCR | Apache-2.0 ([repo](https://github.com/PaddlePaddle/PaddleOCR)) | High | Stronger multilingual OCR | Heavier | **Adopt-optional** |
| Unstructured (OSS) | Apache-2.0 ([repo](https://github.com/Unstructured-IO/unstructured)) | High | Alternative partitioner | Pulls many transitive dependencies, some with restrictive licences depending on extras | **Avoid** unless extras are audited |
| PyMuPDF | **AGPL-3.0** / commercial ([repo](https://github.com/pymupdf/PyMuPDF)) | High | - | Copyleft; a frequent transitive dependency of PDF tooling | **Avoid**; add a CI deny rule |
| MinerU | Apache-2.0 with additional commercial-threshold and attribution terms ([repo](https://github.com/opendatalab/MinerU)) | High | - | Custom licence rider | **Avoid** |
| marker | Repository shows Apache-2.0 ([repo](https://github.com/datalab-to/marker)); model-weight terms `[UNVERIFIED]` | High | - | Historical licence restrictions | **Avoid** until verified |

Document parsing handles untrusted files, so it always runs in the sandboxed connector worker, never in the API or agent process.

### 7.20 Plugin runtime, MCP and API layer

| Candidate | Licence | Maturity | Fit | Risk | Decision |
|---|---|---|---|---|---|
| gRPC + Protocol Buffers | Apache-2.0 / BSD-3 | High | Connector boundary: typed, streaming, language-neutral, mTLS | Browser never talks gRPC (not needed) | **Adopt-bundle** |
| MCP Python SDK (`mcp` 2.x) | MIT ([repo](https://github.com/modelcontextprotocol/python-sdk)) | High | MCP bridge: consume allow-listed read-only servers as untrusted; optionally expose connectors | Tool annotations such as "read-only" are hints from the server, not guarantees; must be enforced by our allow-list and network policy | **Adopt-bundle** (bridge only) |
| FastAPI + Pydantic v2 + Uvicorn | MIT / MIT / BSD-3 | High | API, SSE streaming, schema generation | - | **Adopt-bundle** |
| Connector SDK, manifest schema, capability model, conformance test kit, registry index | n/a | n/a | The plugin framework is the product's second differentiator | Design effort; must stay stable | **Build** |
| WASM component sandbox for in-process plugins | Apache-2.0 runtimes | Med | Stronger isolation than containers for small mappers | Immature Python story | **Watch** |

---

## 8. Recommended bill of materials

### 8.1 Core distribution (bundled, all permissive)

| Layer | Component | Licence |
|---|---|---|
| Language/runtime | Python 3.12+, TypeScript, Node (build only) | PSF / Apache-2.0 / MIT |
| API | FastAPI, Pydantic v2, Uvicorn | MIT / MIT / BSD-3 |
| Orchestration | langgraph 1.2.x, langchain-core 1.x (thin), langgraph-checkpoint-postgres 3.x | MIT |
| Stores | PostgreSQL 16+ (with row-level security; pgvector optional) | PostgreSQL licence |
| Analytics | DuckDB 2.x, Apache Arrow/Parquet, Polars, sqlglot | MIT / Apache-2.0 / MIT / MIT |
| Graph analytics | NetworkX, rustworkx | BSD-3 / Apache-2.0 |
| Entity linking (optional feature) | Splink 5 | MIT |
| PII | Presidio + permissively licensed spaCy model; own tokenisation vault | MIT |
| Policy | Open Policy Agent | Apache-2.0 |
| Jobs | Procrastinate | MIT |
| Plugin boundary | gRPC/protobuf; MCP Python SDK (bridge) | Apache-2.0 / MIT |
| Documents (connector worker) | Docling, pypdf, Tesseract (optional) | MIT / BSD-3 / Apache-2.0 |
| Telemetry | OpenTelemetry SDK + Collector | Apache-2.0 |
| Evaluation | Inspect AI, pytest; own harness | MIT |
| Front end | React 19, Vite, TanStack (Router/Query/Table/Virtual), Radix + shadcn/ui pattern, Tailwind, Apache ECharts, Cytoscape.js, Sigma.js + graphology, Perspective, DuckDB-WASM, AG Grid Community (or TanStack Table only), vis-timeline, MapLibre GL JS, deck.gl, xyflow, Tiptap core | MIT / Apache-2.0 / BSD-3 |
| Streaming | AG-UI event protocol over SSE (own port) | MIT |

### 8.2 Evaluation stack add-ons (opt-in Compose profiles, pulled from upstream)

| Purpose | Component | Licence |
|---|---|---|
| IdP | Keycloak | Apache-2.0 |
| Secrets | OpenBao | MPL-2.0 |
| Object store | SeaweedFS (or local filesystem backend) | Apache-2.0 |
| Local model | Ollama with a permissively licensed open-weights model | MIT (runtime) |
| Demo search-index store | OpenSearch | Apache-2.0 |
| LLM trace UI | Langfuse (MIT core) or Opik (Apache-2.0) | see 7.3 |
| MI dashboards | Apache Superset | Apache-2.0 |
| Ops dashboards | Perses + Prometheus | Apache-2.0 |
| Gateway | LiteLLM proxy (MIT portion only) | MIT |
| Red-team | garak, PyRIT, promptfoo | Apache-2.0 / MIT / MIT |
| Mock sources | Own mock TM and mock case manager; optional Tazama | ours / Apache-2.0 |

### 8.3 Connector-only (never in the distribution)

Elasticsearch; Neo4j, Memgraph, FalkorDB and other graph stores; commercial ER/network-analytics platforms; commercial and source-available TM engines and case managers (including Marble under ELv2 and Jube under AGPL); commercial screening providers and yente with licensed data; HashiCorp Vault; Grafana; Metabase; Phoenix; LangSmith; commercial tokenisation vaults; cloud provider services.

### 8.4 Built by the project

Connector SDK, manifest schema and conformance kit; plugin runtime and registry index; canonical data model and YAML semantic layer with LLM-assisted, human-approved mapping; query planners and read-only validators (SQL via sqlglot, search DSL, Cypher); evidence ledger and hash-chained audit; citation checker; PII vault and rehydration API; provider port, capability negotiation and model admission; the four LangGraph graphs and guardrail nodes; indicator-pack format and library; view-spec schema and component registry; investigation workbench UI; synthetic data generator, mock TM/case manager; evaluation harness; MRM documentation pack.

---

## 9. Licence and supply-chain traps found during this survey

All verified on 2026-12-06 from the linked repositories unless marked.

| Component | Issue | Our handling |
|---|---|---|
| `langgraph-api` (LangGraph Server) | Elastic License 2.0 ([PyPI](https://pypi.org/project/langgraph-api/)) | Not used; own FastAPI runtime |
| Arize Phoenix | Elastic License 2.0 | External OTLP target only |
| Marble | Elastic License 2.0 | Connector target only |
| Elasticsearch | AGPL-3.0 / SSPL / ELv2 | Connector only |
| Jube, Datashare, Zingg, Grafana, Metabase, ZITADEL, Garage, OpenObserve, PyMuPDF | AGPL-3.0 | Never bundled or linked; CI deny-list |
| MinIO | AGPL-3.0 and archived | Replaced by "any S3 endpoint"; SeaweedFS for eval |
| Neo4j Community | GPL-3.0 | Connector only (Apache-2.0 driver) |
| python-igraph | GPL-2.0 | NetworkX/rustworkx instead |
| BlockNote XL packages | GPL-3.0 | Tiptap instead |
| Dramatiq | LGPL-3.0 | Procrastinate/Celery instead |
| Memgraph, HashiCorp Vault | BSL 1.1 | Connector only; OpenBao for eval |
| FalkorDB | SSPL or AGPL | Connector only |
| Redis 8+ | RSALv2 / SSPL / AGPL tri-licence | Valkey (BSD-3) if a cache/broker is ever needed |
| AG Grid Enterprise, commercial chart and graph SDKs, tldraw | Commercial / proprietary | Banned packages in CI; permissive alternatives listed |
| MinerU | Apache-2.0 plus custom commercial-threshold rider | Avoid |
| OpenSanctions data | CC BY-NC 4.0; commercial licence for business use ([source](https://www.opensanctions.org/licensing/)) | Never shipped; customer licences data |
| LiteLLM, Langfuse, Infisical, SigNoz | MIT core with separately licensed `enterprise/` or `ee/` directories | If used, build from or pull only the MIT portion; treat as external |
| Kuzu, TensorZero, LLM Guard, Azure/PyRIT (old location), Aleph (original) | Archived or support ended | Not adopted; successors noted |
| Model weights and NER/OCR models | Each has its own licence, sometimes non-commercial | Admission checklist includes a licence field; firm's responsibility |
| Map tiles and geodata | Attribution/share-alike data licences; external tile servers leak query context | Self-hosted tiles only; attribution in UI |

**Process controls (Judgement).** (1) An automated licence gate in CI for Python and npm dependency trees with an allow-list of SPDX identifiers and explicit package bans (`ag-grid-enterprise`, `pymupdf`, `python-igraph`, `@blocknote/xl-*`, `langgraph-api`, `tldraw`). (2) An SBOM per release. (3) A quarterly "sponsor health" review of single-vendor components, given how many were archived or relicensed in the last 18 months. (4) Every adopted single-vendor component sits behind a port so it can be replaced within one release.

---

## 10. What we build ourselves, and why

| Build item | Why not adopt | Closest prior art to learn from |
|---|---|---|
| Read-only connector SDK and runtime | No existing plugin framework guarantees absence of write verbs or declares data classification and egress; MCP alone gives hints, not guarantees | MCP specification; data-catalogue connector frameworks |
| Semantic layer and canonical model | BI semantic layers model metrics, not investigations; FtM lacks alerts, orders, settlements and classification | FollowTheMoney; ISO 20022; Tazama typology structure |
| Evidence ledger and citation checker | No reusable component; demos validate citations ad hoc | The open-source copilots in section 3.6 |
| PII vault | Presidio anonymises but does not provide consistent, typed, reversible, policy-governed surrogates across structured and unstructured outputs | Presidio operators; commercial privacy vaults |
| Model admission and domain evaluation harness | Frameworks exist (Inspect AI) but the AML golden sets, disposition scoring and faithfulness metrics do not | L1 AML Bench design (section 4) |
| View-spec generative UI | Existing generative-UI kits are chat-first or let the model/server emit arbitrary UI | Vega-Lite grammar; A2UI catalogue idea; AG-UI events |
| Investigation workbench | Commercial suites are closed; open tools are document-centric | Commercial link-analysis UX; OpenAleph/Datashare |
| MRM documentation pack | Vendor packs are under NDA and product-specific | See [model-risk-governance.md](model-risk-governance.md) |

Everything else is adopted or reached through a connector.

---

## 11. Open items and things not verified

1. Several commercial-vendor rows rely on secondary comparison sites (ComplyAdvantage, Unit21, Feedzai, SymphonyAI, Sardine, Hummingbird, Bretton AI, WorkFusion/UiPath). Re-check against primary sources before any external positioning document quotes them.
2. One vendor's September 2026 announcement page could not be fetched (HTTP 403); its content is taken from a search summary.
3. No specific agentic investigation product announcement was found for one major case-management vendor; absence of evidence is not evidence of absence.
4. Presidio's and Perspective's organisational moves are inferred from repository redirects and secondary reports; confirm governance and release-signing arrangements before pinning.
5. The stability and licence of DuckDB's property-graph extension were not checked.
6. The GitHub "AML copilot" repositories were assessed from READMEs only; their licences and code quality were not audited.
7. The permissibility of using CC BY-NC sanctions data in a non-production evaluation by a commercial firm needs professional review.
8. Model-weight licences for local LLMs, NER and OCR models are out of scope here and must be checked per model at admission.
9. Whether Tazama is light enough to serve as the bundled mock TM needs a Phase 0 spike; the fallback is our own mock.
10. AG Grid Community versus TanStack Table only, and Radix versus React Aria for complex widgets, are deferred to the UI spike in [ui-ux.md](ui-ux.md).
