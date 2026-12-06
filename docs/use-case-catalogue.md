# Use-case catalogue

Status: proposal, 2026-12-06. Companion to [use-case-platform.md](use-case-platform.md) (the design) and
[use-case-sequencing.md](use-case-sequencing.md) (the build order). Planning lead's judgement throughout.

## How to read the tables

- **Tier** is the use-case risk tier from use-case-platform.md section 3.2. A: recommended disposition on a live
  regulated decision. B: judgement on someone's work, or a draft of regulated text. C: leads or analysis over a
  population. D: an answer with no disposition.
- **Engine.** Every row runs on the governed runner unless marked `fixed` (its own graph) or `zero-step` (a runner
  definition with no model-chosen steps).
- **Tools.** Names are from use-case-platform.md section 6. "Core read" means the existing alert, customer,
  transaction and query tools. A T-number is a missing tool from that section's table.
- **Rubric source** is where the judging criteria come from. Someone at the firm still has to approve them.
- **Sensitivity**: tipping-off (TO), restricted class in scope (SAR-R), personal data at population scale (POP),
  staff data (HR), relationship decisions (REL), sanctions liability (SAN). Details in use-case-platform.md
  section 14 and the [regulatory map](regulatory-map.md).
- **Phase**: MVP (needed for the first proof of concept or already built), Phase 2 (first year after), Later.
- **Effort** assumes the platform items it depends on exist: S is up to two engineer-weeks, M three to six, L more
  than six. Every row also needs SME time for the rubric and the evaluation set, typically one to three weeks, which
  is not in the letter.
- "Exists" means in code on 2026-12-06.

Use cases have neutral names. None is named as a role or a worker.

## 1. Alerts: triage and review

| ID | Use case | User | Value | Data needed | Tools | Rubric source | Tier | Sensitivity | Phase | Effort and main dependency |
|---|---|---|---|---|---|---|---|---|---|---|
| TRI-1 | Alert triage and adjudication recommendation | Alert analyst | Evidence assembled and a reasoned recommendation; analyst decides | Alerts, transactions, KYC, screening status, alert history | Core read, indicators | Adjudication rubric (typologies doc section 9), tightened per scenario by the TM profile | A, `fixed` | TO | MVP, exists in slice form | L to finish: mandatory checks M2 to M10 and the remaining floors. Depends on T3, T8 |
| TRI-2 | Evidence pack only (triage with no recommendation shown) | Alert analyst, firms not ready for recommendations | Time saved on gathering, with no steer on the outcome | As TRI-1 | As TRI-1 | Mandatory checks only | D | TO | MVP | S. A reveal setting on TRI-1 |
| TRI-3 | Explain why this alert fired | Alert analyst | Scenario logic and the triggering activity side by side | Alerts, TM profile, transactions | Core read, T18 `get_scenario` | TM profile | D | Low | Phase 2 | S. Depends on an approved TM profile |
| TRI-4 | Related-alert view (same subject, linked parties, repeats) | Alert analyst, team lead | Stops the same activity being worked three times | Alert history, entity links | T3, T16 | None; descriptive | D | TO | Phase 2 | S. Depends on T3 |
| SCR-1 | Sanctions and PEP screening alert review | Screening analyst | Attribute-by-attribute comparison and a match assessment; analyst decides | Screening hits, list entries with versions, customer identifiers | T17, core read | Firm's screening procedure; platform floors on unresolved and confirmed matches | A, `zero-step` | SAN, TO | Phase 2 | L. Depends on a screening connector and T17; shadow period before reveal |
| SCR-2 | Adverse-media hit review | Screening analyst, KYC analyst | Is this article about this customer, and is it relevant | Media hits, customer identifiers | T15, T17, untrusted-text reader | Firm's adverse-media procedure | B | Free text from outside the firm | Later | M. Depends on free-text handling a firm accepts |
| MA-1 | Market-abuse surveillance alert review | Surveillance analyst | As TRI-1 for order and trade alerts | Orders, executions, market data, insider lists | `query_orders`, `query_settlements`, indicators | STOR adjustments in typologies doc section 11.3 | A, `zero-step` or `fixed` | TO, market-sensitive | Later | L. Depends on order-data connector and packs |
| FRD-1 | Fraud and scam case review (mule account, payment scam) | Fraud investigator | Flow of funds and account behaviour in one view, with indicator results | Payments, payee history, account opening data | Core read, indicators, T16 `flow_trace` | Fraud packs; firm's fraud procedure | B | TO; customer outcome decisions excluded | Phase 2 | M. Depends on T8 and fraud packs |

## 2. Quality assurance and second-line review

| ID | Use case | User | Value | Data needed | Tools | Rubric source | Tier | Sensitivity | Phase | Effort and main dependency |
|---|---|---|---|---|---|---|---|---|---|---|
| QA-1 | Review of an adjudicated alert, blind first | QA reviewer | Gaps in a closed or escalated alert's record, judged on what was known then | Adjudicated alerts with outcome, rationale, timestamps; data with usable dates | T1 to T7, triage as sub-run | Firm's QA standard mapped to rubric criteria; adjudication rubric as at the date | B | HR, SAR-R denied, TO | MVP | L first time (it carries T1 to T6); S after. Depends on decision history in the source |
| QA-2 | Sample design and draw | QA lead | A recorded, repeatable sample by stratum | Population of adjudicated items | T4 | Firm's sampling policy | D | HR if by person | MVP | S. Depends on T4 |
| QA-3 | Agreement and reliance reporting | Head of QA, model owner | Reviewer against ELLA, reviewer against first line, reliance measures | ELLA's own store | T6 | None; statistics | D | HR | MVP | S. Depends on T6 |
| QA-4 | Seeded-error programme | Head of QA | Measures whether reviewers and analysts catch planted errors | Synthetic items in ELLA's own queue | T12 | Planted answer key | D | HR; needs staff-side agreement | Phase 2 | M. Depends on firm policy |
| QA-5 | Review of an investigated case file | QA reviewer, senior investigator | As QA-1 for a level-two case: chronology, evidence, conclusion | Case files, notes, attachments | T2, T3, T15, T5 | Firm's investigation standard | B | SAR-R likely in scope: in-perimeter model only | Phase 2 | M. Depends on QA-1 and case-manager read |
| QA-6 | Thematic review of a closed population | QA lead, internal audit | A pattern across many closures (one scenario, one team, one period) | As QA-1 at volume | QA-1 per item, T4, T6 | As QA-1 plus the theme's question | B | HR, POP | Phase 2 | S after QA-1 |
| QA-7 | Review of decisions not to report | MLRO's office | Whether the recorded reasoning supports the decision | Internal reports and the nominated officer's notes | T2, T15 | Firm's policy; counsel input | B | SAR-R throughout; highest | Later | M. In-perimeter model, counsel sign-off |
| QA-8 | Lookback and remediation review support | Remediation lead, external reviewer | Re-review of a historic population after a control failure | Historic alerts or non-alerted activity, data as at the period | QA-1 or HUNT-1 at scale, T1, T4 | The remediation's terms of reference | B or C | POP, TO, regulator-facing | Later | L. Depends on point-in-time data that old periods rarely have |
| QA-9 | Training and calibration on synthetic cases | New analysts, team leads | Practice cases with a known answer and feedback | Synthetic only | TRI-1, T12 | Planted answer key | D | None | Phase 2 | S. Depends on the synthetic world |

## 3. Detection, hunting and investigation

| ID | Use case | User | Value | Data needed | Tools | Rubric source | Tier | Sensitivity | Phase | Effort and main dependency |
|---|---|---|---|---|---|---|---|---|---|---|
| HUNT-1 | Typology hunt over a population and window | Financial-crime intelligence, investigator | Ranked leads from activity that did not alert, each with its indicator results | Transactions, KYC, alert and case flags for exclusion | T8, T9, T10, T11 | Typology records and lead rule | C | POP, TO; near to monitoring | MVP | L first time (it carries T8 to T10); S per added typology. Depends on packs and planted patterns |
| HUNT-2 | Profile-deviation scan (activity against expected activity) | KYC team, intelligence | Trigger events for review | Transactions, expected-activity fields | T9, T11 | Firm's trigger-event policy | C | POP | Phase 2 | S after HUNT-1. Depends on KYC data quality |
| HUNT-3 | Typology and scenario coverage assessment | MLRO, TM owner | Which typologies in the risk assessment have no scenario and no evaluable indicator | Typology records, TM profile, mapping coverage | T10, T18, `describe_coverage` | The firm's risk assessment | C | Low | Phase 2 | M. Depends on an approved TM profile |
| EXP-1 | Open-ended data exploration | Everyone | Plain-language questions answered with the query and evidence shown. Typed path where approved concepts resolve; generic tools otherwise, labelled exploratory | Any source, mapped or not | Query tools; T21 to T26 | Concept registry for the typed path; none for the open path | D | Entitlements; more of the source reaches the model | MVP; typed path exists | S to port the typed path; L for the open tools and their evaluation suites |
| EXP-3 | Source orientation: "figure this database out" | Compliance tech lead, data owner, anyone on day one | An account of an unmodelled source: entities, grain, joins, units, what is unusable; draft mapping and concept proposals for a person to approve | A read-only account and nothing else | T21 to T25, discovery profiler | None; answer key in evaluation only | D | Unclassified fields treated as most sensitive | MVP | M after EXP-1. Depends on T21 and the orientation evaluation |
| EXP-2 | Customer or counterparty summary | Analyst, investigator, relationship risk | One page of who, what products, what activity, what history | KYC, accounts, transactions, alert history | Core read, T3, T11 | Template sections | D | TO if history is shown | Phase 2 | S. Depends on T3 |
| NET-1 | Network and entity investigation | Investigator | Links, paths, shared attributes and flows around a subject | Entity resolution or link data, transactions | T16 | Hypothesis structure (agent-graphs.md section 12.3) | C | Cross-case exposure, TO | Phase 2 | L. Depends on T16 and an entity or graph source |
| NET-2 | Funds tracing | Investigator, fraud | Where the money came from and went, in time order | Transactions with counterparties | T16 `flow_trace` | None; deterministic | C | TO | Phase 2 | M. Depends on T16 |
| INV-1 | Case summary and chronology | Senior investigator | A cited summary of a case file and what is still open | Case file, notes, evidence | T3, T15, T13 | Firm's case standard | B | SAR-R likely; free text | Phase 2 | M. Depends on case-manager read and free-text handling |
| INV-2 | Data gathering for a law-enforcement or FIU request | MLRO's office | The requested records assembled with a manifest | As requested | Core read, T14 | The request | D | SAR-R throughout | Later | M. In-perimeter model only |
| CORR-1 | Correspondent banking: nested and pass-through activity review | Correspondent banking team | Activity of a respondent's underlying customers that does not fit its profile | Payment messages, respondent due diligence | T8, T9, T16 | Correspondent packs | C | POP | Later | M per pack. Depends on message data |
| TBML-1 | Trade finance transaction review | Trade operations, investigator | Documents against payments and price references | Trade documents, payments | T15, T19, indicators | Trade packs | B | Free text, documents | Later | L. Depends on document handling |

## 4. Narrative and reporting support

| ID | Use case | User | Value | Data needed | Tools | Rubric source | Tier | Sensitivity | Phase | Effort and main dependency |
|---|---|---|---|---|---|---|---|---|---|---|
| NAR-1 | SAR/STR narrative draft support | Investigator, nominated officer | A cited draft with every figure computed; the person edits and files | An investigation's stored evidence | T13, T10, reporting-code reference | Narrative structure (typologies doc section 10) | B | TO highest; SAR-R | Phase 2 | M. Depends on T13 and T20 |
| NAR-2 | Tipping-off wording check on internal text | Analyst, investigator | Flags wording that would disclose an investigation if it reached a customer | The text | T20 | Linter rule set | D | TO | Phase 2 | M. T20 itself is the work |
| NAR-3 | Internal request-for-information wording | Analyst | A neutral internal request that does not reveal the reason | The gap identified in triage | T13, T20 | Firm's template | B | TO | Phase 2 | S after NAR-2 |

## 5. Customer due diligence

| ID | Use case | User | Value | Data needed | Tools | Rubric source | Tier | Sensitivity | Phase | Effort and main dependency |
|---|---|---|---|---|---|---|---|---|---|---|
| KYC-1 | Periodic refresh and risk-rating review support | KYC analyst | What changed since the last review; rating inputs against the firm's method; gaps | KYC records with history, transactions, screening | T19, T5, T11 | Firm's risk-rating method as a checklist | B | REL: never recommends a relationship outcome | Phase 2 | M. Depends on KYC connector and T19 |
| KYC-2 | File completeness check | KYC analyst, QA | Each required item met, not met or not evaluable | KYC records, document index | T19 | Firm's CDD standard | B | Low | Phase 2 | S after KYC-1 |
| KYC-3 | Enhanced due diligence support (source of wealth and funds) | EDD analyst | Stated wealth against observed activity and documents | KYC, transactions, documents | T15, T11, T19 | Firm's EDD standard | B | Free text, special categories | Later | L. Depends on document handling |
| KYC-4 | Evidence pack for a relationship review | Financial-crime committee | Facts assembled with no recommendation | As KYC-1 plus alert and case history | T14, T3 | Pack template | D | REL, TO, SAR-R | Later | S after MI-2 |

## 6. Monitoring effectiveness and model risk

| ID | Use case | User | Value | Data needed | Tools | Rubric source | Tier | Sensitivity | Phase | Effort and main dependency |
|---|---|---|---|---|---|---|---|---|---|---|
| TUN-1 | Above-the-line analysis: outcomes by scenario, segment and threshold band | TM owner, tuning analyst | Where alerts are unproductive and why, with figures from the data | Alerts with outcomes, scenario ids | T18 `alert_outcomes`, T6 | None; statistics and a commentary template | C | Low | Phase 2, a thin version in MVP | S. Depends on outcome data |
| TUN-2 | Below-the-line and threshold sweep | Tuning analyst, model risk | What a looser or tighter threshold would have raised | Transactions, documented scenario logic | T18 `replay_scenario`, `threshold_sweep` | TM profile | C | POP; may surface missed activity | Phase 2 | L. Depends on replayable scenario logic |
| TUN-3 | Segmentation review | Tuning analyst | Whether peer groups are homogeneous enough for their thresholds | Customers, transactions | T11, T6 | None | C | Proxy-bias risk | Later | M |
| TUN-4 | Scenario prototype and what-if | TM owner | A candidate rule's volume and overlap before anyone builds it | Transactions | T8, T9 | Typology record | C | POP | Later | S after HUNT-1 |
| VAL-1 | Rule and model validation support | Model validator | Reproducible replication of a rule's alerts, sensitivity runs and a working-paper pack | Rule logic, data, alerts | T18, T6, T14 | The validator's own test plan | C | Independence of the validator | Later | M. Depends on TUN-2 |
| VAL-2 | Data completeness and lineage assurance for monitoring inputs | Compliance tech lead, data owner | Do the records in the source reach monitoring, by product and period | Source and monitoring-input data | Query tools, T5 `diff_sets` | Reconciliation rules | C | Low | Phase 2 | M. Depends on access to both sides |
| VAL-3 | Evidence pack on ELLA itself | Model validator, internal audit | Versions, evaluation results, replay of chosen runs | ELLA's own store | T14, replay | Governance pack | D | Low | Phase 2 | S. Depends on the registry |

## 7. Management information and knowledge

| ID | Use case | User | Value | Data needed | Tools | Rubric source | Tier | Sensitivity | Phase | Effort and main dependency |
|---|---|---|---|---|---|---|---|---|---|---|
| MI-1 | Operational MI: volumes, ageing, outcomes | Operations lead, MLRO | Figures by governed definitions, each reproducible | Alerts, cases | Query tools, T6 | Concept registry | D | HR if by person | Phase 2 | S. Depends on approved concepts |
| MI-2 | Regulator-ready evidence pack for a decision or period | MLRO, regulatory liaison | A manifest of evidence with hashes and the rendered record | ELLA's own store plus source reads | T14, T13 | Pack template | D or C | SAR-R; export approval | Phase 2 | M. Depends on T14 |
| MI-3 | Inputs to the MLRO's annual report | MLRO's office | The year's figures and themes with sources | Alerts, cases, QA results | T6, T13 | Report template | D | SAR-R in aggregate | Later | S after MI-1 |
| MI-4 | Inputs to the business-wide risk assessment | MLRO, risk | Exposure by product, geography and customer type from the data | Customers, transactions | Query tools | Firm's method | D | Low | Later | S after MI-1 |
| KNOW-1 | Questions over the firm's procedures and TM documentation | Analyst, QA, new joiner | The passage that answers the question, with its version | Procedure and TM documents | T15, T7 | The documents | D | Low; wrong-version risk | Phase 2, first | M. Depends on T15 and documents being supplied |
| KNOW-2 | Procedure against regulation or guidance: gap check | Policy owner | Where a procedure is silent on a published expectation | Procedures, published texts | T15, T19 | The published text as a checklist | C | Low; must not read as legal advice | Later | M |

## 8. Content, not use cases

Typology families run on HUNT-1 and TRI-1 (and SCR-1, MA-1, FRD-1 where relevant). Adding one means typology and
indicator records, a planted synthetic scenario with hard negatives, and evaluation rows. It does not mean a new
definition. See use-case-platform.md section 10.

| Pack | Typologies (ids from typologies doc section 4.1) | Extra data needed | Phase | Effort |
|---|---|---|---|---|
| Core laundering | Structuring, rapid movement, layering, mule accounts | None beyond transactions and KYC | MVP | M: port the seven coded indicators, add mule fan-in |
| Round-tripping and circular flows | TYP-ML-ROUND | Counterparty links | Phase 2 | S plus a cycle routine |
| Fraud and payment scams | TYP-FR-APP, mule side | Payee history, onboarding data | Phase 2 | M |
| Sanctions evasion | TYP-SAN-EVADE | Screening results, ownership | Phase 2 | M |
| Correspondent banking | Nested and pass-through patterns | Payment messages | Later | M |
| Trade-based laundering | TYP-ML-TBML | Trade documents, price references | Later | L |
| Crypto on and off ramps | TYP-ML-CRYPTO | Analytics results from a third party | Later | M |
| Terrorist and proliferation financing | TYP-TF, TYP-PF | Geography, goods descriptions | Later | M; counsel review of sources |
| Market abuse and settlement | TYP-MA-*, TYP-SET-FRAUD | Order lifecycle, market data | Later | L |
| Predicate offences | Bribery, trafficking, tax | Varies | Later | M each |

## 9. Out of scope

| Request | Why not | What ELLA offers instead |
|---|---|---|
| Closing, hibernating or auto-resolving alerts, at any confidence, including opt-in per alert type | Write access, and it makes the tool the decision-maker | TRI-1 and TRI-2 |
| Filing a report, or stating that one must or must not be made | The nominated officer's decision; a write | NAR-1 draft for a person to copy |
| Writing notes, dispositions or ratings back to the case manager or KYC system | Write access | Copy and logged export |
| Drafting anything sent to a customer, including requests for information | Tipping-off; no outbound channel | NAR-3, internal only |
| Payment screening or fraud scoring in the payment flow; advice on whether a payment may proceed | A real-time decision with sanctions liability | SCR-1 after the fact |
| Recommending that a customer be exited, restricted or refused | A relationship decision needing human judgement and, in the EU, meaningful human intervention | KYC-4 evidence pack |
| Changing a threshold, scenario or list in the TM or screening system | Write access; the TM owner's change control | TUN-1, TUN-2 analysis |
| Scheduled hunts whose leads nobody reviews | That is an unvalidated monitoring system | HUNT-1 with scope approval and an ageing KRI |
| Scoring or ranking named analysts | Staff monitoring with its own legal basis; not this product's purpose | QA-3 by team and by outcome |
| Prioritising the alert queue by ELLA's recommended outcome | Steers work toward closure and hides it from the record | TRI-4 related-alert view |
| Monitoring staff conduct or communications | A different product with a different legal basis | None |
| Being the independent audit function or one of the four eyes | Independence | QA and VAL use cases as support |

## 10. Counts

Forty-nine use cases in sections 1 to 7: nine MVP (TRI-1, TRI-2, QA-1, QA-2, QA-3, HUNT-1, EXP-1, EXP-3, and TUN-1
in thin form), twenty-five Phase 2, fifteen Later. Three are tier A, fourteen tier B, thirteen tier C and nineteen
tier D, counting QA-8 as B and MI-2 as D. Two exist in code today in some form (TRI-1 and the typed path of EXP-1).
The open-exploration loop behind EXP-1 and EXP-3 is reported as in progress in a new package,
`packages/ella-explore`.
