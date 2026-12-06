# Delivery plan and roadmap

Status: plan, nothing built. Working name ELLA (may change). Everything in this file is the lead architect's
**judgement** unless a link is given. Durations assume the team in section 3; they are estimates, not commitments.

## Contents

1. Phasing at a glance
2. Phases, epics, milestones and acceptance criteria
3. Team shape
4. Success metrics
5. Risks, assumptions and open questions
6. First 30 days: concrete task list
7. Decisions needed from the product owner

---

## 1. Phasing at a glance

```mermaid
gantt
    title Indicative roadmap (calendar months from start)
    dateFormat  YYYY-MM-DD
    axisFormat  %b %Y
    section Phase 0 Foundations and spike
    Licence, name, repo, CI, supply chain        :p0a, 2027-01-04, 6w
    Vertical-slice spike (1 alert end to end)    :p0b, 2027-01-04, 8w
    section MVP (synthetic data only)
    Connector SDK + 4 reference connectors       :m1, after p0b, 12w
    Triage graph + evidence ledger + citation    :m2, after p0b, 12w
    Workbench UI v1                              :m3, after p0b, 14w
    PII vault v1 + model admission v1            :m4, after p0b, 12w
    Self-discovery v1 + mapping review           :m5, after p0b, 14w
    section Beta (first shadow-mode deployment)
    TM knowledge onboarding + scenario replay    :b1, after m3, 12w
    Investigation + hunting + narrative graphs   :b2, after m3, 12w
    Governance pack + shadow-mode tooling        :b3, after m3, 12w
    Helm, air-gap, hardening, pen test           :b4, after m3, 14w
    section v1
    Shadow-mode study and validation evidence    :v1, after b3, 12w
    Registry, docs site, accessibility audit     :v2, after b3, 12w
    v1.0 release                                 :milestone, after v1, 0d
```

| Phase | Duration | Exit milestone |
|---|---|---|
| 0. Foundations and spike | ~8 weeks | One synthetic alert triaged end to end with cited evidence, read-only proven by test, on the eval stack |
| MVP | +14 weeks (month ~5.5) | Demoable product on synthetic data: connect, discover, review mapping, triage in shadow mode, workbench UI |
| Beta | +14 weeks (month ~9) | Deployable inside a firm's perimeter in shadow mode against real read-only sources; governance pack draft complete |
| v1.0 | +12 weeks (month ~12) | Shadow-mode evidence meets the gates in [model-risk-governance.md](model-risk-governance.md); security and accessibility audits closed; docs site live |

## 2. Phases, epics, milestones and acceptance criteria

### Phase 0: foundations and spike

| Epic | Scope | Acceptance criteria |
|---|---|---|
| E0.1 Legal and naming | Licence chosen and reviewed by counsel ([licence-analysis.md](licence-analysis.md)); trademark clearance search for the name; CLA/DCO decision; trademark policy | Signed-off LICENSE, NOTICE, CONTRIBUTING, TRADEMARKS files; clearance memo |
| E0.2 Repository and supply chain | Monorepo skeleton, uv + pnpm lockfiles, CI, SBOM, signing, secret scanning, licence allow-list check that fails the build on a non-permissive dependency | A deliberately added GPL dependency fails CI; images signed; SBOM published per build |
| E0.3 Vertical slice | Synthetic generator (tiny), file-drop and SQL connectors, evidence ledger, a 6-node triage graph, citation checker, one screen | 20 synthetic alerts triaged; 100% of claims carry evidence IDs; replay reproduces stored output byte for byte |
| E0.4 Read-only proof | Connector protocol with read verbs only; SQL validator; egress allow-list; conformance test | Write attempts (SQL DML/DDL, HTTP POST to non-allow-listed path) are blocked at three independent layers and logged |
| E0.5 Threat model and DPIA template | First threat model; DPIA and model-inventory templates | Reviewed by a security engineer and a financial-crime SME |
| E0.6 Design language | Design tokens, typography, colour system, three hi-fi screens, usability test with 3 investigators | Screens tested; keyboard map agreed |

### MVP (synthetic data only)

| Epic | Scope | Acceptance criteria |
|---|---|---|
| E1.1 Connector SDK v0.x | Manifest schema, gRPC protocol, Python SDK, test kit, reference connectors: search-index, SQL, TM-alert-feed (mock), case-manager read (mock), file drop | All reference connectors pass the contract and read-only conformance suites ([plugin-framework.md](plugin-framework.md)) |
| E1.2 Canonical model and semantic layer | Canonical model v0.x, YAML mappings, query IR with pushdown, DuckDB workspaces, handle + summary tools | 10M-row synthetic set queried with no tool result above the context budget; p95 summary under 3 s |
| E1.3 Self-discovery v1 | Attempt-free read-only verification, profilers, LLM-assisted mapping proposals, mapping-review UI, coverage report ([self-discovery.md](self-discovery.md)) | On synthetic schemas with renamed/obfuscated fields: mapping top-1 accuracy at or above 85%, nothing activates without approval, discovery refuses a write-capable credential |
| E1.4 Triage graph v1 | Full alert-triage/adjudication graph, deterministic guardrail nodes, indicator engine with 12 indicator packs, dispositions and rationale templates | Golden set gates met (see governance doc); zero unsupported claims pass the citation checker on the red-team set |
| E1.5 PII vault v1 | Field-classification-driven tokenisation, NER backstop, rehydration API, leak scanner on outbound LLM payloads | Seeded-PII leak rate to T1/T2 models at or below the release gate in [privacy-llm-boundary.md](privacy-llm-boundary.md); fail-closed verified |
| E1.6 Provider port and model admission v1 | Adapters: Anthropic, OpenAI-compatible, local (Ollama/vLLM); admission suite; per-tier routing | A model cannot be enabled without a stored, passing admission report; two cloud and one local model admitted or rejected with evidence |
| E1.7 Workbench UI v1 | Alert queue (read-only mirror), triage workspace, explain-this-alert, graph, timeline, data explorer, evidence chips, recommendation panel, feedback capture | Keyboard-only completion of a triage; axe checks clean on shipped screens; 5-investigator usability test |
| E1.8 Own store, audit, replay | Postgres schema, hash-chained audit log, replay endpoint, kill switch | Tamper test detects a modified audit row; kill switch halts all LLM calls within 5 s |
| E1.9 Synthetic world v1 | Generator with 8 typologies plus hard negatives, mock TM, mock case manager, 10 demo scenarios | Deterministic by seed; dataset card published |

### Beta (first shadow-mode deployment inside a firm's perimeter)

| Epic | Scope | Acceptance criteria |
|---|---|---|
| E2.1 TM knowledge onboarding | Knowledge-source plugins, document ingestion, TM profile extraction and review, documented-vs-observed drift, scenario replay where feasible, "bring your own TM" wizard ([tm-knowledge-onboarding.md](tm-knowledge-onboarding.md)) | On synthetic TM documentation: scenario-catalogue extraction F1 at or above 0.9 after review; every profile fact cites document, page and version |
| E2.2 Capability-degradation model | Works with any combination of TM feed, underlying data, case manager, knowledge sources; UI shows what is unavailable or less certain | Capability matrix tests pass for every supported combination |
| E2.3 Remaining graphs | Open-ended investigation, indicator-discovery/hunting, narrative-draft (draft only, tipping-off linter) | Each graph has golden tests and red-team coverage; narrative export is copy/export only and audited |
| E2.4 Entity-resolution/graph-analytics and screening connectors | Generic classes plus an open-source screening reference | Contract tests; graph of 10k nodes interactive at 30 fps or better |
| E2.5 Security and access | OIDC/SAML, RBAC/ABAC, case-level need-to-know mirroring source entitlements, ethical walls, step-up for rehydration/export, secret-manager references | External pen test with no open high findings; entitlement mirroring tests |
| E2.6 Governance pack v1 | Model card, intended use, validation plan, RACI, KPI/KRI dashboards, change-control workflow with segregation of duties, incident runbooks | Reviewed by an independent MRM practitioner; gaps logged |
| E2.7 Shadow-mode tooling | Blind capture of assistant vs human dispositions, disagreement sampling, uplift statistics | Study protocol approved by the pilot firm's MRM and MLRO |
| E2.8 Production deployment | Helm chart, network policies, egress proxy, air-gapped install with local model, backup/restore, upgrade path | Clean install on an offline cluster from mirrored artefacts; restore drill passes |
| E2.9 Rest of the workbench | Sankey/flow, geo map, pivot, saved searches, comparison, evidence board/notebook, order/settlement views, admin and governance screens | WCAG 2.2 AA audit by a third party scheduled |

### v1.0

| Epic | Scope | Acceptance criteria |
|---|---|---|
| E3.1 Shadow-mode evidence | Run the study, publish the (anonymised) validation report template with results from the pilot | Gates in the governance doc met or deviations formally accepted by the pilot firm |
| E3.2 Assisted mode | Recommendations shown to analysts with assess-before-reveal and QA sampling | Automation-bias controls measured (override rate, time-to-decision, seeded-error catch rate) |
| E3.3 Connector registry | Free community registry, signed plugins, verified publishers, private registries | Signature verification enforced on install |
| E3.4 Hardening and audits | Accessibility audit closed, second pen test, SLSA target reached, performance targets met | Reports published or available under NDA |
| E3.5 Documentation | Docs site, connector author guide, operator guide, MRM adoption guide, regulatory map | Docs build in CI; no dead links |
| E3.6 Indicator packs v1 | Coverage of the typology library incl. market-abuse and settlement packs, each cited and tested | Every pack has fixtures, an owner and an approver |

Post-v1 candidates (not committed): additional languages, cross-investigation precedent memory, TypeScript/Java connector SDKs, federated multi-entity deployments.

## 3. Team shape

| Role | FTE | Notes |
|---|---|---|
| Product owner | 0.5 | Decision authority; owns the list in section 7 |
| Lead architect / tech lead | 1 | |
| Backend / agent engineers (Python, LangGraph) | 3 | One owns evals and the admission suite |
| Connector / data engineer | 1.5 | SDK, semantic layer, self-discovery |
| Front-end engineers | 2 | One with data-visualisation depth |
| Product designer (UX for analyst tools) | 1 | From Phase 0 |
| Security / platform engineer | 1 | Supply chain, Helm, secrets, pen-test liaison |
| Financial-crime SME (ex-investigator or MLRO office) | 0.5 to 1 | Indicator packs, rubrics, golden-set labelling |
| Model-risk / validation specialist | 0.3 to 0.5 | Independent of the builders; reviews the governance pack |
| Legal counsel (licence, data protection, regulatory) | as needed | Mandatory at E0.1, before beta, before v1 |
| Technical writer | 0.5 | From MVP |

About 11 FTE at peak. The two roles that cannot be skipped or merged into engineering are the financial-crime SME and
the independent validator; without them the governance claims are not credible.

## 4. Success metrics

Product (measured in shadow mode first; thresholds are proposals to be set with the pilot firm):

| Metric | Proposed v1 target |
|---|---|
| Recall on truly suspicious alerts (assistant does not recommend closing something a human escalated) | at or above 98% on the golden set; every miss reviewed |
| Agreement with senior-investigator disposition | Cohen's kappa at or above 0.7 |
| Citation faithfulness (claims fully supported by cited evidence) | at or above 99% after the checker; 0 fabricated evidence IDs |
| Time to evidence-complete triage view | p50 under 60 s, p95 under 3 min |
| Investigator time saved per alert (assisted mode, measured) | at or above 30% with no fall in QA pass rate |
| Seeded-error catch rate by analysts (automation-bias control) | at or above 90% |
| PII leak rate to non-local model tiers | at or below the gate in the privacy doc; 0 known direct identifiers |
| Write operations against source systems | 0, proven by audit and source-side logs |

Project: time from "credentials supplied" to "first shadow-mode triage" under one working day on a conforming source;
external connector authors able to pass certification without core-team help; MRM pack adopted by a pilot firm
with fewer than 10 material gaps.

## 5. Risks, assumptions and open questions

### 5.1 Risk register (top items)

| # | Risk | L | I | Mitigation |
|---|---|---|---|---|
| R1 | Automation bias: analysts rubber-stamp recommendations; a regulator treats the tool as the de facto decision-maker | M | H | Shadow mode first; assess-before-reveal; seeded errors; QA sampling; asymmetric gates (closing needs more than escalating) |
| R2 | A wrong "close" recommendation contributes to a missed SAR | M | H | Hard floors (never recommend close on defined conditions); recall-first tuning; abstain option; human accountability explicit |
| R3 | PII leaks to a cloud LLM through free text despite tokenisation | M | H | Classification-first design, NER backstop, outbound leak scanner, fail-closed, local tier for raw text, measured leak gate |
| R4 | Prompt injection via documents/adverse media/case notes | H | M | No write tools exist; untrusted-data handling; citation checker; no exfiltration channel in UI; red-team suite in CI |
| R5 | Vendor contracts forbid third-party or AI access to TM/case systems or their underlying stores | M | H | Early contract review per deployment; prefer official read APIs and exports; private notes checklist |
| R6 | Licence: "no selling" is not OSI open source; community and some corporate policies will object; contributions need inbound rights | H | M | Honest "source-available" branding; counsel-reviewed text; CLA; permissive-only dependencies |
| R7 | Regulatory classification shifts (EU AI Act timing and guidance; model-risk guidance revisions) | M | M | Design to the stricter reading (logging, oversight, documentation); regulatory map reviewed quarterly |
| R8 | LLM non-determinism undermines reproducibility expectations | H | M | Store outputs and evidence; replay re-verifies rather than regenerates; pinned versions; consistency metrics |
| R9 | Local models too weak for tool use/structured output, undermining the air-gapped story | M | M | Model admission suite; deterministic engines do the analysis; smaller, constrained tasks for local tier |
| R10 | Discovery or queries load production source systems | M | H | Replica preference, statement timeouts, sampling, rate limits, circuit breakers, source-owner sign-off |
| R11 | Mapping errors silently corrupt analysis | M | H | Human-approved mappings, mapping tests, data-quality scores surfaced in every recommendation, drift detection |
| R12 | Scope creep into workflow/case management | H | M | The hard rule is an architectural invariant with tests; product owner rejects write features |
| R13 | Supply-chain compromise of an LLM gateway or other dependency | M | H | Gateways optional and outside the trust boundary of raw data; pinning, signature verification, SBOM, egress control |
| R14 | Synthetic data unrepresentative, so evals overstate quality | H | M | Hard negatives, SME review, firm-specific golden sets built in shadow mode, never claim real-world performance from synthetic results |
| R15 | Name/trademark clash | M | L | Formal clearance before any public use; name used sparingly until then |
| R16 | Small team cannot sustain breadth (UI richness + governance depth + connectors) | H | M | Vertical slices; MVP on synthetic only; defer registry and extra graphs to beta/v1 |

### 5.2 Assumptions

- The deploying firm supplies read-only credentials and owns its lawful basis, DPIA, model-risk approval and regulatory
  notifications; the project supplies templates and evidence, not compliance.
- Source systems can provide either a read API, a read replica, or an export; UI scraping is out of scope.
- At least one model tier allowed by the firm can pass the admission suite.
- Investigators keep working in their existing case system; the assistant is a second screen.
- English first; other languages after v1.

### 5.3 Open questions

1. Will pilot firms accept a source-available (non-OSI) licence for an internal tool? (Expected yes for use; unknown for contribution.)
2. Is analyst feedback capture (accept/override in the tool's own store) acceptable to the firm's records policy, or must it be exportable to their GRC tooling?
3. How do pilot firms' MRM functions classify the system (model, non-model tool, or AI system outside the model inventory)? The governance pack argues it should be inventoried as a model; firms may differ.
4. Who hosts the community connector registry and under what moderation policy?
5. Which jurisdictions' indicator sets are prioritised after UK/EU/US?
6. Will source-system owners permit scenario replay queries against underlying data stores?

## 6. First 30 days: concrete task list

Week 1
1. Product owner rules on the decisions in section 7 (at least D1 to D5).
2. Instruct counsel on the licence draft and a trademark clearance search for the name.
3. Create the private repository with the planned monorepo layout, `.gitignore`, pre-commit (secret scan, licence check), CODEOWNERS, branch protection.
4. Write ADR-001 to ADR-010 from [architecture.md](architecture.md) as individual files; agree the definition of done.
5. Recruit the financial-crime SME and the independent validator (part-time is fine).

Week 2
6. CI skeleton: lint, type-check, unit tests, SBOM, image build and signing, dependency licence allow-list gate.
7. Freeze connector protocol v0 (read verbs only) and manifest schema v0 as reviewed specifications.
8. Canonical model v0: Party, Account, Transaction, Alert, Evidence only; write the first mapping file by hand.
9. Synthetic generator spike: 1,000 customers, 100k transactions, two typologies, 200 alerts with ground truth, by seed.
10. Design: tokens, type scale, colour system; wireframes for triage workspace and mapping review.

Week 3
11. File-drop and SQL connectors with the read-only validator and conformance tests (write attempts fail at three layers).
12. Evidence ledger tables and hash-chained audit log in Postgres; LangGraph Postgres checkpointer wired.
13. Six-node triage graph (scope check, plan, gather, indicators, recommend, citation check) using one cloud and one local model through the provider port.
14. Tokenisation v0 driven by field classification; outbound payload leak scanner with seeded canaries.
15. Threat-model workshop; first draft of the model card and intended-use statement.

Week 4
16. One screen end to end: alert, evidence chips, recommendation, SSE streaming of typed view specs.
17. Golden set v0 (50 alerts) labelled by the SME; first metrics run; record baselines.
18. Replay test: re-open a stored recommendation and verify byte-identical evidence and outputs.
19. Usability session with three investigators on the prototype; adjust the information architecture.
20. Phase 0 review: go/no-go for MVP, re-estimate, publish the risk register update.

## 7. Decisions needed from the product owner

Each has a recommended default so work can start if no answer arrives. PLAN.md section 16 carries the short
prioritised list and section 4 the rulings made after research; where this table differs, PLAN.md applies.

| # | Decision | Recommended default |
|---|---|---|
| D1 | Licence, the definition of "sell" (is paid consulting/support/integration allowed?), and whether the restriction is permanent | Adopt the recommendation in [licence-analysis.md](licence-analysis.md); allow paid services around it, prohibit selling the software or a paid hosted offering; counsel to review |
| D2 | Name | ELLA, subject to formal trademark clearance; otherwise VERA or LENA (see PLAN.md section 2) |
| D3 | Is analyst feedback capture (accept/override, in the tool's own store only) in scope? | Yes; it is essential for shadow mode, QA and monitoring, and it writes nothing to source systems |
| D4 | First-class model tiers for MVP | One local (open-weight) tier and one zero-retention cloud tier; tokenised data only to cloud |
| D5 | MVP scope: triage only, or triage plus investigation workbench? | Triage plus the core workbench panes (graph, timeline, explorer); other graphs in beta |
| D6 | Contribution model | CLA (needed because of the commercial restriction), DCO sign-off in addition |
| D7 | Public from day one or private until MVP? | Private until the licence and name are cleared, public at MVP |
| D8 | Jurisdictional priority for indicator packs and the regulatory map | UK first, then EU, then US |
| D9 | Pilot route: is there a design-partner firm for shadow mode in beta? | Seek one during MVP; do not build vendor-specific connectors in the public repository before then |
| D10 | Governance of the project itself (who can approve indicator packs and prompts upstream) | Two-person review with an SME approver for any pack or prompt change |
