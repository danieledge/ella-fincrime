# Regulatory Map and Requirement-to-Feature Traceability

Status: draft for review, research date 2026-12-06. Part of the master plan ([../PLAN.md](../PLAN.md)). Companion documents: [model-risk-governance.md](model-risk-governance.md), [privacy-llm-boundary.md](privacy-llm-boundary.md), [security-secrets.md](security-secrets.md).

> **Not legal advice.** This document maps the product design to regulation and supervisory guidance as the authors understand it on the research date. Every section is flagged **needs professional review**: a deploying firm must have its own legal, compliance, data-protection and model-risk functions confirm applicability in its jurisdictions. Items marked `[UNVERIFIED]` could not be confirmed against a primary source in this research pass and must be checked before anyone relies on them.

## Table of contents

1. [How to read this document](#1-how-to-read-this-document)
2. [Ten findings that shaped the design](#2-ten-findings-that-shaped-the-design)
3. [Feature catalogue (F-IDs)](#3-feature-catalogue-f-ids)
4. [The regulatory character of the system](#4-the-regulatory-character-of-the-system)
5. [International standard setters](#5-international-standard-setters) (FATF, Egmont, Wolfsberg, BCBS 239)
6. [United Kingdom](#6-united-kingdom)
7. [European Union](#7-european-union) (AMLR/AMLA, AI Act, DORA, GDPR)
8. [United States](#8-united-states)
9. [Singapore, Hong Kong, Australia, Canada](#9-singapore-hong-kong-australia-canada)
10. [Cross-sector frameworks and standards](#10-cross-sector-frameworks-and-standards) (NIST, ISO, SOC 2, OWASP, MITRE ATLAS)
11. [Tipping-off and SAR confidentiality across UK, EU and US](#11-tipping-off-and-sar-confidentiality-across-uk-eu-and-us)
12. [Regulatory calendar](#12-regulatory-calendar)
13. [Requirement-to-feature traceability matrix](#13-requirement-to-feature-traceability-matrix)
14. [What always remains the deploying firm's responsibility](#14-what-always-remains-the-deploying-firms-responsibility)
15. [Unverified items and professional-review list](#15-unverified-items-and-professional-review-list)

---

## 1. How to read this document

- Each regime has four parts: **Status** (verified by search on the research date, with a link), **What it expects**, **How the design answers** (feature IDs from section 3), **Firm's responsibility** (what no software can discharge).
- **Fact** statements carry a link. **Judgement** statements are labelled as such; they are the authors' reading and are the parts most in need of professional review.
- Requirement IDs (`REQ-<regime>-nn`) are stable and are the keys of the matrix in section 13. Feature IDs (`F-nn`) are stable and are used across all plan documents.
- The product is referred to as "the assistant" or "the platform". It is read-only and advisory: it retrieves evidence, assesses alerts raised by other systems and offers a recommendation; a human takes every action in the source systems.

## 2. Ten findings that shaped the design

1. **The US model-risk baseline changed in 2026, and generative AI fell outside it.** SR 11-7 and OCC Bulletin 2011-12 were superseded on 17 April 2026 by revised interagency guidance (Fed [SR 26-2](https://www.federalreserve.gov/supervisionreg/srletters/SR2602.htm), [OCC Bulletin 2026-13](https://www.occ.gov/news-issuances/news-releases/2026/nr-occ-2026-29.html)). The new text states that generative and agentic AI models "are not within the scope of this guidance" and that a bank's own risk management and governance practices should determine controls for them (footnote 3 of the [attachment](https://www.federalreserve.gov/supervisionreg/srletters/SR2602a1.pdf)). **Judgement:** examiners will still expect controls, but there is no longer an agency template to point to for this class of tool. The product must therefore ship its own governance pack and cannot lean on "SR 11-7 compliance".
2. **The EU AI Act high-risk obligations were delayed, not removed.** Regulation (EU) 2026/1744 (the "Digital Omnibus on AI") moved Annex III high-risk application to 2 December 2027 and Annex I to 2 August 2028 ([EUR-Lex](https://eur-lex.europa.eu/eli/reg/2026/1744/oj/eng)).
3. **A bank-deployed AML investigative assistant is probably not Annex III high-risk, but the argument is conditional** on who deploys it and on intended use (section 7.2). The design meets the high-risk controls (Articles 9 to 15) voluntarily so the classification argument is not load-bearing.
4. **EU AML law itself now regulates AI in AML.** AMLR Article 76(5) permits decisions based on automated processes or AI systems only with "meaningful human intervention" and a right for the customer to obtain an explanation and challenge the decision ([Regulation (EU) 2024/1624](https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=OJ:L_202401624)); it applies from 10 July 2027.
5. **UK data protection law on automated decisions was rewritten.** Articles 22A to 22D UK GDPR replaced Article 22 from 5 February 2026 ([commencement summary](https://bratby.law/data-use-and-access-act-2025-commencement/)); the test is "no meaningful human involvement".
6. **"Human in the loop" is now a legal term of art in three places** (AMLR 76(5), UK GDPR 22A, AI Act Article 14), all of which require the human involvement to be meaningful. Automation-bias controls therefore carry legal weight.
7. **Supervisors are actively encouraging AI in AML while insisting that consequential decisions stay with people** (HKMA [June 2026 paper](https://brdr.hkma.gov.hk/eng/doc-ldg/docId/getPdf/20260622-2-EN/20260622-2-EN.pdf); Wolfsberg [2022 principles](https://wolfsberg-group.org/resources/202/93); FATF [US mutual evaluation 2026](https://www.fatf-gafi.org/content/dam/fatf-gafi/mer/us-mer-2026.pdf.coredownload.inline.pdf)).
8. **Third-party AI is the weak point supervisors see.** In the Bank of England/FCA 2026 survey, 53% of high-materiality AI systems were third-party and 81% of firms relied on vendor assurance and contracts to oversee them ([Bank of England](https://www.bankofengland.co.uk/report/2026/artificial-intelligence-in-uk-financial-services-2026); figures via [secondary summary](https://www.perimeterreport.com/boe-fca-ai-survey-2026-adoption-at-86-but-third-party-oversight-and-post-deployment-monitoring-are-the-weak-points/)). Pluggable providers, model admission testing and local-model operation answer this directly.
9. **Tipping-off law is strict and personal.** The first appellate decision on POCA s.333A (R v Osmond, July 2026) confirmed a wide reading of information received in regulated business ([Norton Rose Fulbright](https://www.nortonrosefulbright.com/en/inside-disputes/blog/202608-first-guidance-from-court-of-appeal-on-tipping-off-offence)). The assistant must have no customer-facing surface at all.
10. **Several regimes are mid-change** (FinCEN programme rule proposed, not final; AMLA technical standards drafted, not adopted; NIST AI RMF under revision; promised US interagency AI request for information not located). The traceability matrix is therefore versioned and must be re-baselined at each release.

## 3. Feature catalogue (F-IDs)

| ID | Feature | One-line description |
|---|---|---|
| F-01 | Read-only connector SDK | Connector interface exposes read verbs only (discover, describe, search, get, aggregate, traverse, stream); no write verb exists to call. |
| F-02 | Read-only scoped credentials | Each connector uses its own least-privilege, read-only, short-lived credential; platform verifies read-only at registration. |
| F-03 | Query validators | SQL and search-DSL requests are parsed and rejected unless provably read-only and within size limits. |
| F-04 | Connector sandbox and egress allow-list | Connectors run out of process with a declared network allow-list; default-deny egress. |
| F-05 | Tool allow-list | Agent graphs can call only registered, read-only tools; external tool servers are admitted individually and treated as untrusted. |
| F-06 | Evidence ledger | Every tool result is stored as an immutable evidence item with ID, content hash, source, query, timestamp and classification. |
| F-07 | Citation checker | Deterministic plus model-assisted node that rejects any claim not supported by cited evidence IDs. |
| F-08 | Recommendation record | Structured disposition, rationale, cited evidence, indicators matched, confidence band, limitations, versions. |
| F-09 | Abstain disposition | The assistant can return INSUFFICIENT_EVIDENCE rather than guess. |
| F-10 | Replay and version pinning | Any past recommendation can be re-run with the pinned model, prompt, indicator pack, connector and mapping versions. |
| F-11 | Tamper-evident audit log | Append-only, hash-chained log of every access, tool call, model call, view and export, with external anchoring option. |
| F-12 | Reasoning and evidence trace | "Explain this alert" view: step trace, evidence chips that open the underlying record, indicator provenance. |
| F-13 | Human decision capture | Analyst's accept/override/modify decision and reasons recorded in the platform's own store (never written to source systems). |
| F-14 | Automation-bias controls | Evidence-first presentation, optional blind (independent-assessment-first) mode, calibrated confidence, mandatory reason on agreement for sampled cases. |
| F-15 | QA sampling workbench | Risk-based and random sampling of recommendations and human decisions for second-line review; disagreement queues. |
| F-16 | Shadow mode | Recommendations are generated and scored against human outcomes without being shown to analysts. |
| F-17 | Kill switch | Global, per-graph, per-model, per-connector and per-tenant disablement with safe degradation to plain evidence browsing. |
| F-18 | Model admission gate | A model/provider cannot be enabled until it passes the validation suite for its tier; results are recorded. |
| F-19 | Evaluation harness | Golden synthetic datasets, below-the-line tests, adjudication precision/recall, citation-faithfulness, consistency tests, CI regression gates. |
| F-20 | Ongoing monitoring | Drift, override rate, abstention rate, latency, cost, citation-failure and injection-detection KPIs/KRIs with thresholds and alerts. |
| F-21 | Bias and fairness testing | Counterfactual and slice tests across protected characteristics, nationality and geography proxies. |
| F-22 | Change control and segregation of duties | Prompts, indicator packs, mappings, policies and connectors are versioned artefacts; author cannot approve; signed releases. |
| F-23 | Documentation pack | Model-inventory entry, intended-use statement, limitations, system card, validation report templates, DPIA and AI-impact-assessment inputs. |
| F-24 | PII vault (tokenisation gateway) | Reversible, per-investigation-consistent surrogate tokens applied before any model sees data; rehydration only for authorised users in the UI. |
| F-25 | Policy-as-code for data release | Per-field, per-classification, per-model-tier rules (OPA/Rego) decide what may reach which model; includes a SAR-restricted class. |
| F-26 | Model tiers and provider controls | T0 in-perimeter, T1 private/zero-retention, T2 general cloud; region pinning and retention settings recorded per provider. |
| F-27 | Pluggable provider port | Thin provider abstraction; any admitted model can replace another without code change (exit and substitution). |
| F-28 | Prompt-injection defences | Retrieved content handled as untrusted data, instruction hierarchy, output schema validation, injection detectors, no write tools to hijack. |
| F-29 | Single sign-on | OIDC/SAML federation to the firm's identity provider; no local passwords in production. |
| F-30 | RBAC, ABAC and need-to-know | Role and attribute policy down to case level; every query is filtered by the user's entitlements. |
| F-31 | Ethical walls | Information-barrier policies that block access and cross-case retrieval across defined groups. |
| F-32 | Tipping-off guards | No customer-facing output or channel; internal-only RFI templates; restricted visibility of SAR existence; export watermarking and controls. |
| F-33 | Secrets by reference | Secrets live in an external manager; never in database, config, logs or model context. |
| F-34 | Retention and legal hold | Configurable retention per record class, deletion jobs, legal hold, deletion evidence. |
| F-35 | Data-subject-request support | Locate personal data in the platform's own store; restriction flags so SAR-related material is not disclosed. |
| F-36 | Residency and tenant isolation | Deployment-level data location control; per-tenant keys, schemas and policy. |
| F-37 | Indicator packs | Declarative, versioned, source-cited, testable red-flag definitions reviewable by non-engineers. |
| F-38 | Semantic layer and lineage | Canonical model with human-approved YAML mappings, field classification, and lineage from source field to evidence item. |
| F-39 | Narrative draft (draft only) | Evidence-cited draft narrative, labelled AI-generated draft, exported for the human to copy into the case system. |
| F-40 | Incident and failure escalation | Model-failure taxonomy, severity routing, hooks to the firm's incident process, post-incident replay. |
| F-41 | Observability and cost controls | OpenTelemetry traces, per-case budgets, rate limits, latency objectives. |
| F-42 | Supply-chain assurance | SBOM, signed artefacts, pinned dependencies, provenance attestations. |
| F-43 | Air-gapped and on-premises operation | Full function with local models and no external calls. |
| F-44 | Third-party and asset register export | Machine-readable inventory of models, providers, connectors, data flows and sub-processors. |
| F-45 | AI disclosure and literacy aids | Persistent labelling of AI-generated content, in-product limitations notice, training material for analysts and reviewers. |

## 4. The regulatory character of the system

Three properties recur in every regime below, so they are stated once.

1. **It supports a human decision; it does not make one.** The statutory decisions in scope (whether there is knowledge or suspicion, whether to report, whether to exit a customer) remain with named humans. The design removes the technical ability to act (F-01 to F-05) rather than relying on instructions to the model.
2. **It is nonetheless a system whose output influences regulated decisions.** **Judgement:** firms should inventory it as a model, or at minimum as a governed AI system, under their model-risk framework. The UK definition is wide enough: PRA SS1/23 covers quantitative methods whose outputs can be qualitative and are used in business decisions (see section 6.6). The US 2026 guidance excludes generative AI from its own scope but tells banks to govern it under their own practices. Treating it as out of scope everywhere would be the wrong reading.
3. **It processes criminal-offence-related personal data about people who cannot be told.** That makes data protection (lawful basis, DPIA, minimisation, transfers) and tipping-off the two legal constraints that most shape the architecture (F-24 to F-26, F-32).

## 5. International standard setters

### 5.1 FATF

**Status (Fact).** The FATF Recommendations were last amended in 2025: Recommendation 1 and its Interpretive Note (proportionality and simplified measures, February 2025, with consequential changes to R.10 and R.15) ([FATF](https://www.fatf-gafi.org/en/publications/Fatfrecommendations/update-standards-promote-financial-conclusion-feb-2025.html)) and Recommendation 16 on payment transparency (June 2025, implementation expected by end 2030) ([FATF](https://www.fatf-gafi.org/en/publications/Fatfrecommendations/update-Recommendation-16-payment-transparency-june-2025.html)). The consolidated text is on the [FATF Recommendations page](https://www.fatf-gafi.org/en/publications/Fatfrecommendations/Fatf-recommendations). On technology, the reference documents remain the 2021 report on opportunities and challenges of new technologies for AML/CFT and the joint FATF/Egmont digital-transformation work ([Egmont announcement](https://egmontgroup.org/news/publication-of-the-joint-eg-fatf-digital-transformation-report/)). In 2026 FATF published a horizon scan on AI and deepfakes ([summary](https://www.lexology.com/library/detail.aspx?g=9fbc8105-989b-4e89-9051-f02f213e62ae)) and its US mutual evaluation, which encourages private-sector use of AI and analytics ([MER](https://www.fatf-gafi.org/content/dam/fatf-gafi/mer/us-mer-2026.pdf.coredownload.inline.pdf)).

**What it expects.**
- REQ-FATF-01: a risk-based approach; resources directed to higher risk (R.1).
- REQ-FATF-02: record keeping sufficient to reconstruct transactions and analysis (R.11).
- REQ-FATF-03: prompt reporting of suspicion (R.20) and prohibition on tipping off (R.21).
- REQ-FATF-04: new technologies assessed for ML/TF risk before use (R.15); technology use should remain explainable and subject to human oversight (2021 new-technologies report) `[UNVERIFIED: exact wording not re-read in this pass]`.
- REQ-FATF-05: internal controls, including independent audit and training (R.18).

**How the design answers.** Risk-based prioritisation is explicit and inspectable (F-08, F-37); every analytic step is reconstructable (F-06, F-10, F-11); the assistant shortens time to a documented human decision without touching reporting (F-13, F-39); tipping-off is prevented structurally (F-32); the governance pack supplies the pre-deployment technology risk assessment inputs (F-23, F-18).

**Firm's responsibility.** The enterprise-wide risk assessment, risk appetite, the reporting decision and the decision to deploy.

### 5.2 Egmont Group

**Status (Fact).** Egmont's most relevant output for AI is the joint report with FATF on digital transformation for operational agencies (adopted October 2021) ([Egmont](https://egmontgroup.org/news/publication-of-the-joint-eg-fatf-digital-transformation-report/)). The 2024-2025 annual report is published ([Egmont](https://egmontgroup.org/wp-content/uploads/2026/05/Egmont_Group_Annual_Report_2024-2025.pdf)). No dedicated Egmont AI standard for reporting entities was found `[UNVERIFIED: absence of evidence]`.

**What it expects (indirectly).** REQ-EGM-01: suspicious-activity reports that are useful to the FIU: clear narrative, the who/what/when/where/why, and identifiable typology indicators. REQ-EGM-02: indicator and typology material from Egmont and FIUs used with attribution.

**How the design answers.** Narrative drafts follow a structured template and cite evidence (F-39, F-07); indicator packs record their source publication and version (F-37).

**Firm's responsibility.** Report content and filing; any licence terms on FIU indicator publications.

### 5.3 Wolfsberg Group

**Status (Fact).** Three documents matter: the *Principles for Using Artificial Intelligence and Machine Learning in Financial Crime Compliance* (2022) ([Wolfsberg](https://wolfsberg-group.org/resources/202/93)), which set five elements: legitimate purpose, proportionate use, design and technical expertise, accountability and oversight, openness and transparency; and the two-part *Statement on Effectiveness through Monitoring for Suspicious Activity*, Part I (July 2024) and Part II (September 2025), the latter giving a framework for a responsible transition from rules-based monitoring to ML and automation with explainability to regulators ([summary](https://fintech.global/2025/09/01/wolfsberg-calls-for-responsible-ai-use-in-financial-crime-checks/)). No Wolfsberg publication specific to generative AI was found `[UNVERIFIED]`.

**What it expects and how the design answers.**

| REQ | Wolfsberg element | Design answer |
|---|---|---|
| REQ-WOLF-01 | Legitimate purpose: use limited to financial-crime compliance; bias risk assessed | Intended-use statement and prohibited uses (F-23); fairness tests (F-21); purpose-bound access (F-30) |
| REQ-WOLF-02 | Proportionate use: benefits weighed against risks; validated | Shadow mode uplift measurement (F-16); evaluation harness (F-19); model admission (F-18) |
| REQ-WOLF-03 | Design and technical expertise: staff understand the system and its limits | System card, limitations notice, training aids (F-23, F-45) |
| REQ-WOLF-04 | Accountability and oversight: humans accountable across the lifecycle, including vendor systems | Human decision capture (F-13); RACI in the governance pack (F-23); kill switch (F-17) |
| REQ-WOLF-05 | Openness and transparency: explainable to regulators, subject to tipping-off limits | Trace, replay and audit (F-12, F-10, F-11); tipping-off guards (F-32) |
| REQ-WOLF-06 | Effectiveness measured by useful outcomes, not alert volume (Statement Part I/II) | Outcome KPIs in monitoring (F-20); QA sampling (F-15) |

**Firm's responsibility.** Proportionality judgement, ethics governance, and being the accountable party to the supervisor.

### 5.4 BCBS 239

**Status (Fact).** *Principles for effective risk data aggregation and risk reporting* (January 2013) remains in force for systemically important banks; the Basel Committee's progress reports continue to find incomplete adoption ([BIS](https://www.bis.org/publ/bcbs239.htm)) `[UNVERIFIED: latest progress-report date not re-checked]`.

**What it expects.** REQ-BCBS-01: accuracy, integrity, completeness and traceability of risk data, with documented lineage and controls on manual processes. **Judgement:** BCBS 239 targets risk reporting rather than investigations, but supervisors and internal audit apply its lineage and data-quality logic to financial-crime data.

**How the design answers.** The semantic layer records mapping lineage from source field to canonical field to evidence item (F-38, F-06); data-quality warnings from connectors are surfaced in the recommendation limitations (F-08).

**Firm's responsibility.** Quality of source data. The assistant will reason faithfully over wrong data; it cannot repair it.

## 6. United Kingdom

### 6.1 Money Laundering Regulations 2017

**Status (Fact).** The MLRs were amended by the Money Laundering and Terrorist Financing (Amendment) Regulations 2026 (SI 2026/621), made 9 June 2026 with most changes in force on 30 June 2026, covering among other things enhanced due diligence, high-risk third countries, pooled client accounts and a duty to notify the FCA of certain material breaches ([summary](https://betterregulation.com/insights/posts/money-laundering-regulations-2017-si-2026-621.html); [Law Society overview](https://www.lawsociety.org.uk/topics/anti-money-laundering/money-laundering-regulations-review)). Further technical amendments were signalled `[UNVERIFIED: status of any later instrument]`.

**What it expects.**
- REQ-MLR-01 (reg. 19): risk-sensitive policies, controls and procedures, including scrutiny of complex or unusual transactions, and assessment of new technology before adoption (reg. 19(4)(c)).
- REQ-MLR-02 (reg. 21): internal controls, a nominated officer, independent audit where appropriate.
- REQ-MLR-03 (reg. 24): staff training.
- REQ-MLR-04 (reg. 28(11)): ongoing monitoring and scrutiny of transactions.
- REQ-MLR-05 (reg. 40): record keeping (five years) and deletion thereafter.
- REQ-MLR-06 (reg. 41): personal data obtained for MLR purposes processed only for preventing ML/TF unless otherwise permitted.

**How the design answers.** New-technology assessment inputs (F-23, F-18, F-16); explained, evidence-cited scrutiny of unusual activity (F-06, F-07, F-12, F-37); internal-control evidence for audit (F-11, F-15, F-22); training aids (F-45); retention and deletion (F-34); purpose limitation enforced in access policy and prohibited-use statement (F-30, F-23).

**Firm's responsibility.** The policies themselves, the nominated officer's decisions, the independent audit function, and setting retention so the platform's own records neither under- nor over-retain.

### 6.2 Proceeds of Crime Act 2002 and Terrorism Act 2000

**Status (Fact).** POCA Part 7 offences are unchanged in structure: failure to disclose in the regulated sector (ss.330-331), tipping off (s.333A, with defences in ss.333B-333D) ([legislation.gov.uk](https://www.legislation.gov.uk/ukpga/2002/29/section/333A)) and prejudicing an investigation (s.342). The Terrorism Act 2000 has parallel offences (ss.21A and 21D) ([legislation.gov.uk](https://www.legislation.gov.uk/ukpga/2000/11/section/21D)). The Court of Appeal's judgment in R v Osmond [2026] EWCA Crim 979 (28 July 2026) is reported as the first appellate guidance on s.333A ([Norton Rose Fulbright](https://www.nortonrosefulbright.com/en/inside-disputes/blog/202608-first-guidance-from-court-of-appeal-on-tipping-off-offence); [Mishcon de Reya](https://www.mishcon.com/news/r-v-osmond-2026-a-closer-look-at-the-tipping-off-offence-under-the-proceeds-of-crime-act-2002?publication=7700)).

**What it expects.**
- REQ-POCA-01: knowledge or suspicion formed by a person must be reported to the nominated officer as soon as practicable; the nominated officer decides on external disclosure. The test attaches to people, not software.
- REQ-POCA-02: no disclosure likely to prejudice an investigation (tipping off); see section 11.
- REQ-POCA-03: defensible record of why a matter was or was not reported (expected by JMLSG; see 6.3).

**Judgement on a novel risk.** An AI output saying "consider SAR" may itself be evidence that the firm had "reasonable grounds for knowing or suspecting" under the objective limb of s.330. A recommendation that sits unread is therefore a liability. The design answers with queue-ageing indicators and a rule that SAR_CONSIDERATION recommendations are routed (inside the platform's own store only) to a role that maps to the nominated officer function, with a visible unacknowledged-recommendation KRI (F-08, F-20, F-13). In shadow mode this risk is acute, because analysts do not see the output: the shadow-mode protocol must define who reviews high-severity shadow outputs (F-16). **Needs professional review.**

**Firm's responsibility.** All disclosure decisions; consent/DAML handling; the shadow-mode review protocol.

### 6.3 JMLSG guidance

**Status (Fact).** JMLSG Part I was revised in 2026: controlled amendments to Chapters 3 and 6 (MLRO role and data protection) published 4 February 2026 ([Ropes & Gray](https://www.ropesgray.com/en/insights/viewpoints/102mok5/revisions-to-jmlsg-guidance)) and further revisions reflecting SI 2026/621 published in September 2026 and submitted for HM Treasury approval ([A&O Shearman](https://finreg.aoshearman.com/jmlsg-publishes-revisions-to-part-1-of-amlcft-guidance); [JMLSG news](https://www.jmlsg.org.uk/latest-news/)). Ministerial approval status of the September revisions is `[UNVERIFIED]`.

**What it expects.** REQ-JMLSG-01: internal reports and the nominated officer's evaluation documented, including reasons for not making an external report (Part I, Chapter 6). REQ-JMLSG-02: senior-management responsibility for systems and controls, including automated ones, with understanding of how they work (Chapter 2 and 5.7 on monitoring) `[UNVERIFIED: paragraph references]`. REQ-JMLSG-03: monitoring systems subject to review of effectiveness.

**How the design answers.** Rationale templates aligned to disposition category with cited evidence (F-08, F-07); human reasons captured on accept and override (F-13); effectiveness evidence (F-19, F-20, F-15).

**Firm's responsibility.** Following the guidance is the firm's route to the statutory defence; the product only produces better records.

### 6.4 FCA: SYSC, SM&CR, Consumer Duty and the AI approach

**Status (Fact).** The FCA has confirmed it will not write AI-specific rules and relies on existing frameworks (SYSC, SM&CR, Consumer Duty); the Mills Review (6 July 2026) reached the same conclusion for retail financial services ([Regulation Tomorrow](https://www.regulationtomorrow.com/2026/07/fca-publishes-mills-review-into-ai-and-the-future-of-retail-financial-services/); [Covington overview](https://www.globalpolicywatch.com/2026/04/uk-financial-services-regulators-approach-to-artificial-intelligence-in-2026/)). The FCA's AI Lab runs AI Live Testing (second cohort testing through end 2026, evaluation report due Q1 2027) ([overview](https://bratby.law/fca-ai-approach-ai-lab/)).

**What it expects.**
- REQ-FCA-01 (SYSC 6.1.1R, 6.3): adequate policies and procedures to counter financial-crime risk, proportionate and regularly assessed ([Handbook SYSC 6.3](https://www.handbook.fca.org.uk/handbook/SYSC/6/3.html)).
- REQ-FCA-02 (SM&CR): a named senior manager (typically SMF17, and the function owning the technology) accountable; reasonable steps evidenced.
- REQ-FCA-03 (SYSC 8 and operational resilience): outsourcing and third-party dependencies controlled.
- REQ-FCA-04 (Consumer Duty and Principle 6, by interplay): outcomes for customers of financial-crime controls (account restriction, exit) must be fair and not discriminatory. The assistant has no customer-facing role, but its recommendations feed decisions that affect customers.
- REQ-FCA-05 (Financial Crime Guide): alert handling and investigation quality, good and poor practice examples.

**How the design answers.** Assessment evidence (F-19, F-20); accountability artefacts and sign-off gates (F-22, F-23); provider substitution and local operation (F-27, F-43, F-44); fairness testing and the rule that no recommendation category addresses customer exit (F-21, F-08); investigation quality through evidence-cited rationale and QA (F-07, F-15).

**Firm's responsibility.** Allocation of senior-manager responsibility, reasonable-steps evidence, Consumer Duty outcomes monitoring for de-risking decisions.

### 6.5 Bank of England/FCA AI survey and public-private engagement

**Status (Fact).** The fourth joint survey, *Artificial intelligence in UK financial services - 2026*, was published on 26 October 2026 ([Bank of England](https://www.bankofengland.co.uk/report/2026/artificial-intelligence-in-uk-financial-services-2026)). Secondary summaries report 86% of respondents using AI, 80% running AI agents with only 2% granting broad autonomy, third-party systems at 39% of all and 53% of high-materiality systems, and model-risk management of vendor models named as a challenge by 54% ([Lewis Silkin](https://www.lewissilkin.com/insights/2026/10/30/key-lessons-from-the-bank-of-england-and-fcas-2026-survey-102o6yl); [summary](https://www.perimeterreport.com/boe-fca-ai-survey-2026-adoption-at-86-but-third-party-oversight-and-post-deployment-monitoring-are-the-weak-points/)). The earlier AI Public-Private Forum final report (2022) grouped its findings under data, model risk and governance ([Bank of England](https://www.bankofengland.co.uk/research/fintech/ai-public-private-forum)). Roundtables reported in February 2026 recorded that firms want SS1/23 applied rather than replaced, and that input/output validation alone will not scale to generative and agentic systems ([secondary](https://www.meilynx.com/reference/pra-ss1-23)) `[UNVERIFIED against the Bank's own summary]`.

**What it signals.** REQ-BOE-01: understanding and oversight of third-party AI beyond contractual assurance. REQ-BOE-02: post-deployment monitoring. REQ-BOE-03: bounded autonomy for agents.

**How the design answers.** Model admission runs the firm's own tests on the vendor model (F-18); continuous monitoring (F-20); autonomy is bounded by construction: read-only tools, step and budget limits, human checkpoints (F-01, F-05, F-41, F-13).

### 6.6 PRA SS1/23: Model risk management principles for banks

**Status (Fact).** SS1/23 was published in May 2023 and took effect on 17 May 2024 ([Bank of England](https://www.bankofengland.co.uk/prudential-regulation/publication/2023/may/model-risk-management-principles-for-banks-ss)). In April 2026 the PRA clarified that its expectations are not conditions for internal-model approval ([secondary](https://www.meilynx.com/reference/pra-ss1-23)) `[UNVERIFIED against PRA text]`. It formally applies to firms with internal-model approval, but the PRA encourages all firms to use it, and it is the UK's reference text for AI model risk.

**What it expects (five principles).**

| REQ | Principle | Design answer |
|---|---|---|
| REQ-SS123-01 | P1 Model identification and risk classification: wide definition, inventory, tiering by materiality and complexity | Inventory entry and tiering worksheet with a reasoned "is this a model" argument (F-23); asset register export (F-44) |
| REQ-SS123-02 | P2 Governance: board-level accountability, SMF for model risk, policy | RACI, sign-off gates, change control (F-22, F-23) |
| REQ-SS123-03 | P3 Development, implementation and use: documented purpose, design, data, testing, limitations, use within intended purpose | Intended-use and limitations (F-23); evaluation harness (F-19); use restricted by policy (F-30); labelled outputs (F-45) |
| REQ-SS123-04 | P4 Independent validation: conceptual soundness, outcomes analysis, ongoing monitoring, periodic revalidation | Validator-runnable harness and replay (F-19, F-10); shadow mode (F-16); monitoring (F-20) |
| REQ-SS123-05 | P5 Model risk mitigants: restrictions on use, overlays, exceptions, escalation when performance degrades | Kill switch and degradation (F-17); abstention (F-09); incident escalation (F-40) |
| REQ-SS123-06 | Third-party models held to the same standard | Admission gate per provider/model version, pinned versions, substitution (F-18, F-10, F-27) |

**Judgement: is the assistant a "model" under SS1/23?** Yes, firms should treat it as one. The language model is a quantitative method; its output (a recommended disposition) is used in a business decision with regulatory consequences; and the surrounding rules, prompts and indicator packs are part of the model system. Its qualitative, non-deterministic output is exactly the case SS1/23's wide definition was written to catch. The detailed argument and tiering proposal are in [model-risk-governance.md](model-risk-governance.md).

**Firm's responsibility.** Owning the model in its inventory, independent validation by its own second line, revalidation frequency, and board reporting.

### 6.7 UK GDPR, Data Protection Act 2018 and the Data (Use and Access) Act 2025

**Status (Fact).** The Data (Use and Access) Act 2025 replaced Article 22 UK GDPR with Articles 22A to 22D from 5 February 2026 (SI 2026/82); wider data-protection provisions were in force by June 2026 ([Bratby Law](https://bratby.law/data-use-and-access-act-2025-commencement/); [explainer](https://www.januscompliance.co.uk/blog/automated-decisions-uk-article-22a-22d-2026)). The ICO consulted on revised automated-decision-making guidance from 31 March 2026 (consultation to 29 May 2026); whether final guidance has issued is `[UNVERIFIED]` ([Handley Gill](https://www.handleygill.co.uk/handley-gill-blog/data-use-and-access-act-2025-consultation-information-commissioner-ico-draft-guidance-automated-decision-making-adm-profiling-article-22-a-d-uk-gdpr)). The Act also introduced a list of "recognised legitimate interests" including crime prevention `[UNVERIFIED: commencement and exact scope for private-sector AML processing]`.

**What it expects.**
- REQ-UKGDPR-01 (Art. 22A-22D): a significant decision is "solely automated" if there is no meaningful human involvement; safeguards (information, representations, human intervention, contest) apply where such decisions are taken; significant decisions based on special-category data are restricted.
- REQ-UKGDPR-02 (Art. 35): DPIA before high-risk processing; innovative technology plus criminal-offence data plus invisible processing makes a DPIA mandatory in practice.
- REQ-UKGDPR-03 (Art. 5): purpose limitation, minimisation, accuracy, storage limitation, security.
- REQ-UKGDPR-04 (Art. 6, 9, 10; DPA 2018 Sch. 1): lawful basis and condition for criminal-offence data (typically legal obligation and the Schedule 1 conditions for preventing unlawful acts and suspicion of terrorist financing or money laundering).
- REQ-UKGDPR-05 (Art. 28, 44-49): processor terms with any model provider; international transfer mechanism.
- REQ-UKGDPR-06 (Art. 15 with DPA 2018 Sch. 2 exemptions): subject access, restricted where disclosure would prejudice crime prevention or amount to tipping off (section 11).
- REQ-UKGDPR-07 (Art. 30, Art. 25): records of processing; data protection by design and default.

**How the design answers.** Meaningful human involvement is engineered: the human sees evidence, can and does disagree, and records reasons (F-13, F-14, F-15); DPIA inputs and data-flow maps (F-23, F-44); minimisation by default through tokenisation and field policy, so cloud models receive surrogates rather than identities (F-24, F-25, F-26); in-perimeter option removes the transfer altogether (F-43); retention (F-34); DSAR location with restriction flags (F-35); accuracy supported by citation checking and lineage (F-07, F-38).

**Judgement.** Pseudonymised data remains personal data in the hands of a party able to re-identify, and the position for a recipient who cannot is contested; the plan does not assume tokenisation takes prompts outside data-protection law. It is a minimisation and security measure. **Needs professional review.**

**Firm's responsibility.** Controller obligations in full: lawful basis, DPIA sign-off, processor contracts, transfer risk assessments, privacy notices, and deciding whether human involvement is in fact meaningful in its operation.

## 7. European Union

### 7.1 AMLR, AMLD6 and AMLA

**Status (Fact).** Regulation (EU) 2024/1624 (AMLR) entered into force on 9 July 2024 and applies from 10 July 2027 (Article 90) ([EUR-Lex](https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=OJ:L_202401624)). AMLA took over the EBA's AML/CFT mandates on 1 January 2026 ([AMLA](https://www.amla.europa.eu/eba-and-amla-complete-handover-amlcft-mandates_en)); it begins selecting directly supervised entities by 1 July 2027 with direct supervision starting in 2028 ([guide](https://financialregulations.eu/blog/eu-aml-package-amla-amlr-guide)). AMLA submitted final draft regulatory technical standards on customer due diligence and related topics to the Commission around 30 September to 1 October 2026; adoption is `[UNVERIFIED]`. Existing EBA guidelines remain applicable until replaced ([financialcrime.lu](https://financialcrime.lu/2026/01/19/EBA-AMLA-Transition/)).

**What it expects.**
- REQ-AMLR-01 (Art. 9-10): internal policies, procedures and controls; business-wide risk assessment.
- REQ-AMLR-02 (Art. 69): report suspicions to the FIU promptly; reply to FIU requests.
- REQ-AMLR-03 (Art. 73): prohibition of disclosure to the customer or third parties that information is being, will be or has been transmitted or that analysis is under way.
- REQ-AMLR-04 (Art. 76(5)): decisions based on automated processes, profiling or AI systems allowed only if the data is limited to that obtained for due diligence, decisions on entering, refusing or maintaining a business relationship are subject to meaningful human intervention, and the customer can obtain an explanation and challenge the decision (text verified at [EUR-Lex](https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=OJ:L_202401624); the listed decision types should be read in full by counsel).
- REQ-AMLR-05 (Art. 77): retain due-diligence documents, records of suspicion assessments and reports for five years, then delete.
- REQ-AMLR-06 (Art. 76(1)-(4)): personal data processed only for ML/TF prevention; special-category and criminal data under safeguards.

**How the design answers.** Human intervention is structural, since the assistant cannot execute any decision (F-01, F-13, F-14); every recommendation has a human-readable explanation with evidence (F-08, F-12), which gives the firm the raw material for an Art. 76(5) explanation, subject to Art. 73 limits (F-32); records of suspicion assessments are exactly what the recommendation record and decision capture preserve (F-08, F-13, F-34); purpose and data scope are bound by connector mapping and policy (F-38, F-25, F-30).

**Judgement.** Art. 76(5) restricts the data used by AI-based decisions to due-diligence data. A tool that also draws on adverse media or network analytics needs a legal view on whether its output is a "decision" in this sense (the design position: it is advice to a human, and customer-relationship decisions are outside the recommendation set). **Needs professional review.**

**Firm's responsibility.** Art. 76(5) explanations to customers, relationship decisions, FIU reporting, and tracking AMLA standards as they are adopted.

### 7.2 EU AI Act (Regulation (EU) 2024/1689 as amended by Regulation (EU) 2026/1744)

**Status (Fact).**
- Prohibitions and AI-literacy provisions have applied since 2 February 2025; obligations for providers of general-purpose AI (GPAI) models since 2 August 2025, with Commission enforcement powers from 2 August 2026 ([Commission, GPAI code of practice](https://digital-strategy.ec.europa.eu/en/policies/contents-code-gpai); [CSA note](https://labs.cloudsecurityalliance.org/wp-content/uploads/2026/08/CSA_research_note_eu_ai_act_gpai_enforcement_20260803-csa-styled.pdf)).
- Regulation (EU) 2026/1744 was published on 24 July 2026 and entered into force on 27 July 2026. It sets fixed dates of **2 December 2027** for Annex III high-risk systems and **2 August 2028** for Annex I systems; recasts Article 4 as a duty to take measures supporting AI literacy; adds Article 4a (special-category data for bias detection under conditions); adds prohibitions; simplifies obligations for smaller companies; and gives a four-month transition for Article 50(2) marking for generative systems already on the market before 2 August 2026 (that is, to 2 December 2026) ([EUR-Lex](https://eur-lex.europa.eu/eli/reg/2026/1744/oj/eng); [Cuatrecasas](https://www.cuatrecasas.com/en/global/intellectual-property/art/digital-omnibus-ai-has-been-published)). The operative amended text of Articles 49, 50, 111 and 113 was read only through the recitals in this pass: `[UNVERIFIED in operative text]`.
- No change to Articles 12, 14 or 26 was visible in the amending text read.

**Classification analysis (Judgement; needs professional review).**

| Question | Analysis |
|---|---|
| Is it an "AI system"? | Yes. |
| Annex III point 6 (law enforcement)? | Point 6 covers systems used "by or on behalf of law enforcement authorities" or Union bodies supporting them ([Annex III](https://artificialintelligenceact.eu/annex/3/)). A bank investigating its own alerts under AML law is an obliged entity, not a law-enforcement authority, and does not act on behalf of one. Recital 59 adds that systems used by financial intelligence units for administrative analysis under Union AML law should not be classified as high-risk law-enforcement systems ([Recital 59](https://artificialintelligenceact.eu/recital/59/)). So point 6 is not engaged for a private-sector deployer. It **could** be engaged if a police or prosecutorial body deployed the product for criminal investigation, or if a firm ran it on behalf of such a body. |
| Annex III point 5(b) (creditworthiness)? | Not a credit-scoring system; and 5(b) itself excepts systems "used for the purpose of detecting financial fraud". Recital 58 says AI systems provided for by Union law for detecting fraud in financial services should not be considered high-risk ([Recital 58](https://artificialintelligenceact.eu/recital/58/)). |
| Annex III point 4 (employment)? | Risk area. Using the assistant to investigate staff conduct or insider activity could fall within monitoring and evaluating workers' behaviour. The intended-use statement excludes employee-monitoring use unless the firm does its own high-risk assessment. |
| Annex III point 5(a)/(c) (public benefits, insurance pricing)? | Not applicable to the intended use. |
| Article 6(3) derogation? | Not needed if no Annex III point applies. If one did apply, the derogation is unavailable where the system profiles natural persons, which AML analysis arguably does; so the safe course is to stay outside Annex III by intended use, not to rely on 6(3). |
| Article 5 prohibitions? | The design excludes social scoring, emotion inference, biometric categorisation and individual predictive-policing uses. Indicator packs assess conduct evidenced by transactions, not personality traits. |
| Conclusion | For a private-sector obliged entity using it for AML/CTF/sanctions/fraud investigation support: **most likely not high-risk**. This is the authors' reading and no authority has ruled on it. The design therefore implements the high-risk control set voluntarily, so a contrary finding would add paperwork (conformity assessment, registration) without changing the architecture. |

**What it expects, and design answer (voluntary alignment to high-risk controls).**

| REQ | Provision | Design answer |
|---|---|---|
| REQ-AIA-01 | Art. 4 AI literacy (as amended: measures to support literacy) | Training aids, in-product limitations notice (F-45) |
| REQ-AIA-02 | Art. 9 risk management system across the lifecycle | Risk register and hazard analysis in the pack (F-23); evaluation and monitoring (F-19, F-20) |
| REQ-AIA-03 | Art. 10 data governance; Art. 4a bias detection | Synthetic golden sets with documented provenance; fairness tests (F-19, F-21); mapping lineage (F-38) |
| REQ-AIA-04 | Art. 11 and Annex IV technical documentation | System card and documentation pack (F-23); SBOM (F-42) |
| REQ-AIA-05 | Art. 12 record-keeping: automatic logging over the system's lifetime enabling traceability | Audit hash-chain, evidence ledger, replay (F-11, F-06, F-10) |
| REQ-AIA-06 | Art. 13 transparency and instructions for use to deployers | Intended use, limitations, performance metrics per admitted model (F-23, F-18) |
| REQ-AIA-07 | Art. 14 human oversight: understand capacities and limits, remain aware of automation bias, correctly interpret output, decide not to use or override, stop the system | Trace and explanation (F-12); bias controls (F-14); override capture (F-13); kill switch (F-17); abstention (F-09) |
| REQ-AIA-08 | Art. 15 accuracy, robustness, cybersecurity | Admission thresholds (F-18); injection defences (F-28); sandboxing (F-04); supply chain (F-42) |
| REQ-AIA-09 | Art. 26 deployer duties (if high-risk): use per instructions, assign competent oversight, monitor, keep logs at least six months, inform workers | Role model and logs retention defaults (F-30, F-34, F-11) |
| REQ-AIA-10 | Art. 50 transparency: people know they are interacting with AI; generated text marked as such in machine-readable form (provider duty), with exceptions | Persistent AI labelling in UI and on exports; machine-readable provenance metadata on exported drafts (F-45, F-39) |
| REQ-AIA-11 | Art. 53-55 GPAI obligations sit with the model provider | Provider records in the asset register: code-of-practice status, documentation links (F-44); admission gate requires them (F-18) |
| REQ-AIA-12 | Art. 72-73 post-market monitoring and serious-incident reporting (if high-risk) | Monitoring and incident hooks (F-20, F-40) |

**Who is the "provider"? (Judgement; needs professional review.)** The AI Act exempts systems released under free and open-source licences from most obligations unless high-risk or within Articles 5 or 50 (Article 2(12)). The project's intended licence restricts selling and is therefore unlikely to qualify as "free and open-source" for this exemption. A firm that deploys the software under its own name or substantially modifies it may itself be the provider. The plan treats the deploying firm as provider-and-deployer for its own instance and supplies documentation to support that; the project should state this plainly in its documentation.

**Firm's responsibility.** Its own classification decision, fundamental-rights and data-protection assessments, any registration, AI-literacy programme, and oversight staffing.

### 7.3 DORA (Regulation (EU) 2022/2554)

**Status (Fact).** DORA has applied since 17 January 2025. The ESAs published the first list of designated critical ICT third-party providers on 18 November 2025 ([overview](https://fintech.global/2026/05/05/dora-ctpps-explained-rules-risks-and-obligations/)). Registers of information for reference date 31 December 2025 were collected by national authorities in March 2026 in xBRL-CSV format ([CSSF](https://www.cssf.lu/en/2026/02/dora-submission-timeframe-for-register-of-information-edesk-portal-open-as-of-11-february-2026/); [Central Bank of Ireland](https://centralbank.ie/regulation/digital-operational-resilience-act-dora/reporting-registers-of-information)). Whether any AI-model provider has been designated critical was not confirmed `[UNVERIFIED]`.

**What it expects.**
- REQ-DORA-01 (Art. 5-16): ICT risk-management framework covering the platform as an ICT asset; identification, protection, detection, response, recovery.
- REQ-DORA-02 (Art. 17-19): ICT incident classification and reporting.
- REQ-DORA-03 (Art. 24-27): resilience testing.
- REQ-DORA-04 (Art. 28): third-party risk strategy, register of information, pre-contract assessment, exit strategies for services supporting critical or important functions.
- REQ-DORA-05 (Art. 30): contractual provisions (locations, audit and access rights, service levels, termination, sub-contracting).

**How the design answers.** A model API is an ICT service; the design lets the firm choose the dependency it can govern: in-perimeter models remove the external provider (F-43), and the provider port makes exit a configuration change that can be rehearsed (F-27, F-18). The asset register export lists every provider, model, region, connector and data flow in a form that can feed the register of information (F-44). Incident hooks, kill switch and degradation support response and recovery (F-40, F-17). Supply-chain evidence supports ICT risk assessment of the software itself (F-42). Because the software is run by the firm and not supplied as a hosted service, the project itself is software supply, not an ICT third-party service provider. **Judgement; needs professional review.**

**Firm's responsibility.** Whether investigation support is a "critical or important function", the contract with the model provider, the register, exit testing, and incident reporting to its authority.

### 7.4 GDPR (Regulation (EU) 2016/679)

**Status (Fact).** Unchanged in the relevant articles. The Court of Justice held in *SCHUFA Holding (Scoring)*, C-634/21 (7 December 2023), that producing a probability score can itself be an automated individual decision under Article 22 where a third party "draws strongly" on it ([CJEU press release](https://curia.europa.eu/jcms/upload/docs/application/pdf/2023-12/cp230186en.pdf)) `[UNVERIFIED: link not re-opened in this pass]`. Status of the EU-US Data Privacy Framework litigation is `[UNVERIFIED]`.

**What it expects.**
- REQ-GDPR-01 (Art. 22): no solely automated decisions with legal or similarly significant effect without a permitted basis and safeguards. After *SCHUFA*, an advisory output that is routinely rubber-stamped can be the decision.
- REQ-GDPR-02 (Art. 35): DPIA.
- REQ-GDPR-03 (Art. 5(1)(b), (c), (e)): purpose limitation, minimisation, storage limitation.
- REQ-GDPR-04 (Art. 6(1)(c)/(f), Art. 10): lawful basis; criminal-offence data only under Union or Member State law.
- REQ-GDPR-05 (Art. 25, 32): by design and default; security of processing.
- REQ-GDPR-06 (Art. 28; Chapter V): processors; international transfers.
- REQ-GDPR-07 (Art. 15-22 with Art. 23 restrictions and AML-law limits): data-subject rights, restricted where needed to avoid prejudicing AML analysis.

**How the design answers.** As for 6.7. The *SCHUFA* risk is the reason F-14 and F-15 exist and why monitoring tracks the override rate: an override rate near zero is treated as a risk indicator of rubber-stamping (F-20). Tokenisation and tiering implement minimisation at the model boundary (F-24 to F-26); in-region or in-perimeter inference addresses Chapter V (F-36, F-43).

**Firm's responsibility.** Controller duties; national derogations; works-council or employee-information duties where analysts' own activity is logged.

## 8. United States

### 8.1 Model risk management: SR 26-2 / OCC Bulletin 2026-13 (replacing SR 11-7 / OCC 2011-12)

**Status (Fact).** On 17 April 2026 the Federal Reserve, OCC and FDIC issued *Revised Guidance on Model Risk Management*. SR 26-2 "supersedes and replaces" SR 11-7 and SR 21-8 (the 2021 interagency statement on model risk management for BSA/AML systems) ([Federal Reserve](https://www.federalreserve.gov/supervisionreg/srletters/SR2602.htm); [OCC news release](https://www.occ.gov/news-issuances/news-releases/2026/nr-occ-2026-29.html)). Verified points from the [attachment](https://www.federalreserve.gov/supervisionreg/srletters/SR2602a1.pdf):
- It is expected to be most relevant to banking organisations with over $30 billion in total assets.
- It states that it does not set enforceable standards and that non-compliance with the guidance will not of itself result in supervisory criticism (unsafe or unsound practices can still attract action).
- "Model" means a complex quantitative method, system or approach applying statistical, economic or financial theories to process input data into quantitative estimates; simple arithmetic and deterministic rule-based processes are excluded.
- Footnote 3: generative AI and agentic AI models "are not within the scope of this guidance"; a bank's risk management and governance practices should guide the determination of appropriate controls for tools not covered; the principles do apply to traditional and non-generative, non-agentic AI models.
- It retains effective challenge, validation (conceptual soundness, ongoing monitoring, outcomes analysis), a model inventory, documentation, and a section on vendor and third-party products requiring validation of vendor models despite limited transparency.
- The agencies signalled a separate request for information on AI; no published RFI was found as of the research date `[UNVERIFIED]` ([CRA commentary](https://www.crai.com/insights-events/publications/model-risk-management-guidance-sr-26-2-in-the-era-of-ai/)). An FDIC request for comment on its IT examination programme covering agentic AI was reported in late November 2026 `[UNVERIFIED]` ([secondary](https://www.beri.net/article/fed-occ-fdic-bank-ai-agent-supervisory-questions-shutdown-audit-trail-chinese-models-sr-26-2-gap)).

**What it expects (as applied by analogy).**

| REQ | Expectation | Design answer |
|---|---|---|
| REQ-USMRM-01 | Governance for generative/agentic tools determined by the bank's own practices (fn. 3) | Complete, adoptable governance pack so the bank has something concrete to adopt or adapt (F-23) |
| REQ-USMRM-02 | Materiality-based tiering (exposure and purpose) | Tiering worksheet (F-23) |
| REQ-USMRM-03 | Effective challenge by informed, independent parties | Validator access to harness, replay and traces (F-19, F-10, F-12); QA sampling (F-15) |
| REQ-USMRM-04 | Validation: conceptual soundness, ongoing monitoring, outcomes analysis | Harness, monitoring, shadow-mode outcomes analysis (F-19, F-20, F-16) |
| REQ-USMRM-05 | Inventory and documentation | Inventory entry, system card, asset register (F-23, F-44) |
| REQ-USMRM-06 | Vendor/third-party products validated and monitored | Model admission gate and pinned versions (F-18, F-10) |
| REQ-USMRM-07 | Controls on use; change management | Policy-bound use, change control (F-30, F-22) |

**Judgement.** A US bank's examiners are likely to ask the same questions SR 11-7 trained them to ask, and third-party risk guidance (the 2023 interagency guidance on third-party relationships) still applies to model providers. The plan keeps the three classic validation pillars as the organising structure for the US audience and labels them as the firm's own practice rather than as a regulatory mandate.

**Firm's responsibility.** Its own model/tool classification policy for generative AI, validation, and tracking the promised AI-specific guidance.

### 8.2 2018 Joint Statement on Innovative Efforts to Combat Money Laundering and Terrorist Financing

**Status (Fact).** Issued 3 December 2018 by the federal banking agencies and FinCEN and not withdrawn as far as found ([FinCEN](https://www.fincen.gov/news/news-releases/treasurys-fincen-and-federal-banking-agencies-issue-joint-statement-encouraging)). It encourages responsible innovation including AI, states that pilot programmes "should not subject banks to supervisory criticism even if the pilot programs ultimately prove unsuccessful", and that gaps a pilot reveals in the existing programme will not necessarily result in supervisory action `[UNVERIFIED: quotations not re-read in this pass]`.

**What it expects.** REQ-US2018-01: pilots run alongside, not instead of, the existing compliant programme. **Design answer:** shadow mode is precisely a parallel pilot (F-16); kill switch returns to the status quo (F-17). **Firm's responsibility:** engaging its examiners early; handling anything the pilot reveals (see the s.330-style point in 6.2, which has a US analogue in SAR timing obligations).

### 8.3 BSA, FinCEN programme rule and SAR rules

**Status (Fact).** FinCEN's 2024 programme proposal was withdrawn and replaced by a new notice of proposed rulemaking issued 7 April 2026 (published 10 April; comments closed 9 June 2026) that keeps the existing pillars, centres the risk assessment, and would require consultation with FinCEN before significant supervisory AML actions ([FinCEN NPRM](https://www.fincen.gov/system/files/2026-04/Program-NPRM.pdf); [Mayer Brown](https://www.mayerbrown.com/en/insights/publications/2026/04/out-with-the-old-in-with-the-risk-based-fincen-proposes-fundamental-reform-of-aml-cft-program-requirements); [BDO tracker](https://www.bdo.com/insights/advisory/2026-u-s-aml-cft-regulatory-developments-tracker)). A related Federal Register document dated 9 July 2026 exists ([Federal Register](https://www.federalregister.gov/documents/2026/07/09/2026-13919/anti-money-laundering-and-countering-the-financing-of-terrorism-programs)). **No final rule was found**; status is `[UNVERIFIED]` and must be re-checked. FinCEN and the banking agencies issued SAR FAQs on 9 October 2025 stating, among other things, that there is no requirement to document a decision not to file a SAR and no requirement for a separate review after filing to check for continuing activity ([FinCEN FAQ](https://www.fincen.gov/resources/frequently-asked-questions-regarding-fincen-suspicious-activity-report-sar); [Davis Polk](https://www.davispolk.com/insights/client-update/fincen-and-banking-agencies-release-updated-sar-guidance)).

**What it expects.**
- REQ-BSA-01 (31 U.S.C. 5318(h); 31 CFR 1020.210): a reasonably designed, risk-based AML/CFT programme with internal controls, independent testing, a designated officer, training and customer due diligence.
- REQ-BSA-02 (31 CFR 1020.320): file SARs within 30 days of initial detection of facts that may constitute a basis for filing (60 if no suspect identified); retain SARs and supporting documentation five years.
- REQ-BSA-03 (31 U.S.C. 5318(g)(2); 31 CFR 1020.320(e)): SAR confidentiality (section 11).
- REQ-BSA-04: SAR narrative quality per FinCEN narrative guidance (who, what, when, where, why, how).

**How the design answers.** Internal-control and independent-testing evidence (F-11, F-15, F-19); faster, documented triage that helps the firm meet filing clocks without the assistant controlling them (F-08, F-13); a timestamped trace that shows when facts were surfaced, which cuts both ways and must be understood by the firm (F-11); narrative draft structured on the FinCEN elements (F-39); SAR-restricted data class (F-25, F-32). The October 2025 FAQs reduce the *obligation* to document no-SAR decisions; the platform still records rationale in its own store, and retention of those records is a firm policy choice (F-34).

**Firm's responsibility.** Programme design, the filing decision and clock, SAR retention in the system of record, and re-checking the final programme rule.

### 8.4 FFIEC BSA/AML Examination Manual

**Status (Fact).** The manual is maintained online; a change log dated 27 February 2026 records removal of reputation-risk references across sections including suspicious activity reporting, stated not to create new requirements ([FFIEC change log](https://bsaaml.ffiec.gov/docs/change_history_log_20260227.pdf); [ABA Banking Journal](https://bankingjournal.aba.com/2026/03/ffiec-removes-references-to-reputational-risk-in-bsm-aml-manual/)).

**What it expects.** REQ-FFIEC-01: examiners assess the suspicious-activity monitoring and reporting system through its components: identification of unusual activity, alert management, SAR decision-making, SAR completion and filing, and continuing-activity monitoring; with documentation of alert dispositions under the bank's policy and adequate staffing ([manual](https://bsaaml.ffiec.gov/manual)). **Design answer:** the assistant sits in alert management and supports decision-making; disposition rationale, evidence and human decision are recorded (F-08, F-13, F-12); QA (F-15); capacity metrics (F-20). **Firm's responsibility:** policies defining dispositions and documentation standards; the assistant's rubric must be configured to match them.

### 8.5 NYDFS Part 504

**Status (Fact).** 3 NYCRR Part 504 has applied since 1 January 2017 and requires an annual compliance finding by the board or a senior officer ([NYDFS](https://www.dfs.ny.gov/industry_guidance/transaction_monitoring); [text of 504.3](https://www.law.cornell.edu/regulations/new-york/3-NYCRR-504.3)).

**What it expects.** REQ-NYDFS-01 (504.3(a)): the transaction-monitoring programme must include, among other attributes, protocols setting out how alerts are investigated, the process for deciding which alerts result in a filing or other action, who is responsible, and how the investigative and decision-making process is documented. REQ-NYDFS-02 (504.3(c)): data identification, integrity and quality validation, governance and change management, vendor selection, qualified personnel, training. REQ-NYDFS-03 (504.3(d)): no changes to the programme to avoid or minimise filing because of resource constraints. REQ-NYDFS-04 (504.4): annual certification.

**How the design answers.** Investigation protocol is explicit in the adjudication rubric and indicator packs, versioned and reviewable (F-37, F-08, F-22); documentation is automatic (F-11, F-13); data lineage (F-38); certification evidence pack (F-23, F-19). On 504.3(d): the product must never be configured to suppress alerts, and it cannot, because it has no write path to the TM platform (F-01); a "recommend close" that reduces analyst effort is still a human decision recorded with reasons.

**Firm's responsibility.** The certification and its supporting findings. NYDFS's October 2024 industry letter on AI-related cybersecurity risk should also be reviewed `[UNVERIFIED: not re-checked]`.

### 8.6 Federal Reserve and OCC statements on AI

**Status.** Beyond SR 26-2, the OCC's Spring 2026 Semiannual Risk Perspective is reported to signal forthcoming AI governance guidance ([Consumer Finance Insights](https://www.consumerfinanceinsights.com/2026/05/19/4745/)), and Fed Vice Chair for Supervision Bowman has called for assessing whether AI-related supervisory guidance is fit for the future `[UNVERIFIED: primary source not read]`. REQ-USAI-01 (emerging): be able to show how an agent is bounded, audited and shut down. **Design answer:** F-01, F-05, F-11, F-17.

## 9. Singapore, Hong Kong, Australia, Canada

### 9.1 MAS (Singapore)

**Status (Fact).** MAS issued the *Guidelines on Artificial Intelligence Risk Management for Financial Institutions* on 7 October 2026, following a November 2025 consultation ([MAS guidelines](https://www.mas.gov.sg/regulation/guidelines/guidelines-on-artificial-intelligence-risk-management-for-financial-institutions); [MAS media release](https://www.mas.gov.sg/news/media-releases/2026/mas-sets-out-supervisory-expectations-on-responsible-ai-adoption-by-financial-institutions)). They take effect from 7 October 2027 ([Rajah & Tann](https://www.rajahtannasia.com/?p=199478)); a secondary source reports later phasing for life-cycle sections to October 2028 `[UNVERIFIED]`. They cover all AI including generative and more autonomous systems, and expect board and senior-management oversight, AI identification and inventory with risk-materiality assessment, life-cycle controls and adequate capability ([Allen & Gledhill](https://www.allenandgledhill.com/sg/publication/articles/34686/mas-publishes-ai-risk-management-guidelines-setting-out-supervisory-expectations-on-responsible-ai-adoption)). Earlier instruments remain reference points: the FEAT principles (2018) ([MAS](https://www.mas.gov.sg/publications/monographs-or-information-paper/2018/feat)), the Veritas toolkit ([MAS](https://www.mas.gov.sg/schemes-and-initiatives/veritas)) and Project MindForge, whose AI risk management toolkit was reported published in March 2026 ([Hogan Lovells](https://www.hoganlovells.com/en/publications/from-principles-to-practice-maturing-ai-supervision-in-singapores-financial-sector)) `[UNVERIFIED: toolkit title and date]`.

**What it expects and design answer.**

| REQ | Expectation | Design answer |
|---|---|---|
| REQ-MAS-01 | Oversight by board and senior management; clear accountability | Governance pack, RACI, sign-off gates (F-23, F-22) |
| REQ-MAS-02 | AI inventory and risk-materiality assessment | Inventory entry, asset register (F-23, F-44) |
| REQ-MAS-03 | Life-cycle controls: data management, fairness, transparency and explainability, human oversight, third-party risk, evaluation and testing, monitoring, change management | F-38, F-21, F-12, F-13/F-14, F-18/F-27, F-19, F-20, F-22 |
| REQ-MAS-04 | Limit, suspend or replace third-party AI that cannot be brought within risk appetite | Kill switch and provider substitution (F-17, F-27) |
| REQ-MAS-05 | FEAT: fairness, ethics, accountability, transparency in AI-driven decisions | Fairness tests, human accountability, trace (F-21, F-13, F-12) |

**Firm's responsibility.** Materiality assessment, capability and capacity, and MAS Notice 626-type AML obligations.

### 9.2 HKMA (Hong Kong)

**Status (Fact).** The HKMA's September 2024 circular asked banks with significant operations to assess and plan AI use in suspicious-activity monitoring; a 22 June 2026 paper, *Supporting AI adoption in AML/CFT*, shares case studies from four banks ([HKMA](https://brdr.hkma.gov.hk/eng/doc-ldg/docId/getPdf/20260622-2-EN/20260622-2-EN.pdf); [regtech.com](https://www.regtech.com/news/hkma-ai-financial-crime-report-banks)). The Generative AI Sandbox was expanded in March 2026 by a joint regulators' circular `[UNVERIFIED]`. In November 2026 an HKMA official publicly encouraged use of AI agents to trace funds between crypto and fiat, with freezing, payment rejection and report filing remaining under staff control ([CoinDesk](https://www.coindesk.com/business/2026/11/18/hong-kong-wants-banks-to-use-ai-to-catch-crypto-crime-before-money-disappears)).

**What it expects.** REQ-HKMA-01: adopt AI in AML proportionately, with governance, explainability and validation. REQ-HKMA-02: consequential decisions remain with bank personnel. REQ-HKMA-03 (GenAI consumer-protection and high-level AI principles circulars): accountability, fairness, transparency, data privacy `[UNVERIFIED: circular references]`.

**Design answer.** F-19, F-12, F-18 for REQ-HKMA-01; F-01, F-13 for REQ-HKMA-02; F-21, F-24, F-45 for REQ-HKMA-03. **Firm's responsibility:** implementation plans owed to the HKMA; sandbox participation.

### 9.3 AUSTRAC and APRA (Australia)

**Status (Fact).** The reformed AML/CTF Act obligations commenced for existing reporting entities on 31 March 2026, with newly regulated sectors from 1 July 2026 and a transition to 2029 for some customer-due-diligence and reporting changes ([Home Affairs](https://www.homeaffairs.gov.au/criminal-justice/Pages/overview-of-the-amlctf-amendment-act.aspx); [AUSTRAC priorities 2026-27](https://www.austrac.gov.au/about-us/policies-and-governance/our-policies/our-regulatory-expectations-and-priorities/our-regulatory-priorities-2026-27)). The reform reframed the tipping-off offence around disclosures that would or could reasonably be expected to prejudice an investigation `[UNVERIFIED: commencement date and wording]`. No AUSTRAC guidance specific to AI was found ([Norton Rose Fulbright primer](https://www.nortonrosefulbright.com/en/knowledge/publications/231921b2/artificial-intelligence-in-the-australian-financial-services-sector)) `[UNVERIFIED: may have changed]`. APRA issued a letter to industry on AI on 30 April 2026 confirming that existing technology-neutral prudential standards apply (including CPS 230 on operational risk and service providers) ([summary](https://certrak.com.au/ai-regulation-australia/apra-letter-to-industry-on-artificial-intelligence/)).

**What it expects.** REQ-AUS-01: risk-based AML/CTF programme with outcomes focus; governing-body oversight. REQ-AUS-02: suspicious matter reports with grounds for suspicion; tipping-off prohibition. REQ-AUS-03 (APRA CPS 230): manage material service providers; resilience of critical operations.

**Design answer.** F-08, F-37, F-23 for programme evidence; F-39, F-32 for reporting support and tipping-off; F-27, F-43, F-44 for service-provider risk. **Firm's responsibility:** programme, reports, CPS 230 register.

### 9.4 OSFI Guideline E-23 (Canada)

**Status (Fact).** The revised *Guideline E-23 - Model Risk Management (2027)* takes effect for all federally regulated financial institutions on **1 May 2027**, applies to all models regardless of technology, explicitly including AI/ML, on a risk-proportionate basis, and expects third-party models to receive validation and monitoring commensurate with risk ([OSFI guideline](https://www.osfi-bsif.gc.ca/node/1893); [OSFI letter](https://osfi-bsif.gc.ca/en/guidance/guidance-library/guideline-e-23-model-risk-management-2027-letter?wbdisable=false)).

**What it expects.** REQ-OSFI-01: enterprise model inventory and risk rating. REQ-OSFI-02: lifecycle governance (rationale, data, development, validation, approval, deployment, monitoring, decommission). REQ-OSFI-03: third-party and black-box models held to equivalent standards; exceptions policy for use before validation is complete. REQ-OSFI-04: explainability and bias considerations for AI/ML.

**Design answer.** F-23, F-44; F-19, F-18, F-22, F-20; F-18, F-16 (shadow mode is the natural "limited use before full validation" pattern); F-12, F-21. **Judgement:** unlike the US guidance, E-23 does not carve out generative AI, so for Canadian firms the assistant is squarely an in-scope model. **Firm's responsibility:** risk rating, validation, approval.

## 10. Cross-sector frameworks and standards

### 10.1 NIST AI RMF 1.0 and the Generative AI Profile (NIST AI 600-1)

**Status (Fact).** AI RMF 1.0 (January 2023) remains current; NIST has said it is under revision, with no published successor found ([NIST](https://www.nist.gov/itl/ai-risk-management-framework); [status tracker](https://vorplabs.com/security-framework-changes/nist-ai-rmf)). NIST AI 600-1 was published 26 July 2024 ([NIST](https://nvlpubs.nist.gov/nistpubs/ai/NIST.AI.600-1.pdf)). A NIST AI Agent Standards Initiative was announced in February 2026 and a Cyber AI Profile was in draft `[UNVERIFIED: both from secondary sources]`.

| REQ | Function / GenAI risk | Design answer |
|---|---|---|
| REQ-NIST-01 | GOVERN: policies, roles, third-party risk, decommissioning | F-22, F-23, F-44, F-17 |
| REQ-NIST-02 | MAP: context, intended use, impacts, limits | F-23, F-45 |
| REQ-NIST-03 | MEASURE: test, evaluate, verify, validate; track over time | F-19, F-18, F-20, F-21 |
| REQ-NIST-04 | MANAGE: prioritise, respond, recover, communicate incidents | F-17, F-40 |
| REQ-NIST-05 | Confabulation | F-06, F-07, F-09 |
| REQ-NIST-06 | Data privacy | F-24, F-25, F-26 |
| REQ-NIST-07 | Information security (prompt injection, data poisoning) | F-28, F-04, F-05 |
| REQ-NIST-08 | Harmful bias and homogenisation | F-21, F-14 |
| REQ-NIST-09 | Human-AI configuration (over-reliance) | F-14, F-15, F-16 |
| REQ-NIST-10 | Value chain and component integration | F-42, F-18, F-27 |
| REQ-NIST-11 | Information integrity; provenance of generated content | F-45, F-39, F-11 |

### 10.2 ISO/IEC 42001:2023 (AI management system)

**Status (Fact).** Published December 2023; certifiable management-system standard for organisations that provide or use AI ([ISO](https://www.iso.org/standard/42001)). **What it expects.** REQ-ISO42-01: an AI management system (policy, roles, risk assessment, AI system impact assessment, objectives, operational controls, monitoring, improvement) with Annex A controls covering lifecycle, data, information for interested parties, use and third-party relationships. **Design answer:** the documentation pack is structured so its artefacts map onto Annex A control evidence (F-23), with operational evidence from F-19, F-20, F-22, F-44. **Firm's responsibility:** the management system is organisational; software cannot be "ISO 42001 compliant" and the project will not claim so. If the project later has a legal entity operating a development organisation, certifying that organisation is a roadmap option.

### 10.3 ISO/IEC 27001:2022 and SOC 2

**Status (Fact).** ISO/IEC 27001:2022 is the current edition ([ISO](https://www.iso.org/standard/27001)); the transition from the 2013 edition ended 31 October 2025 `[UNVERIFIED: date from memory]`. SOC 2 reports are issued against the AICPA Trust Services Criteria (security, availability, processing integrity, confidentiality, privacy) ([AICPA](https://www.aicpa-cima.com/topic/audit-assurance/audit-and-assurance-greater-than-soc-2)).

**What they expect.** REQ-ISO27-01 / REQ-SOC2-01: access control, cryptography and key management, logging and monitoring, secure development, supplier security, change management, incident management, data deletion. **Design answer:** F-29, F-30, F-33, F-11, F-41, F-42, F-22, F-40, F-34, F-36. **Firm's responsibility:** the certification or attestation applies to the operator of the deployment. Because the product is self-hosted software, the deploying firm's own ISMS and SOC scope absorb it; the project supplies a control-mapping sheet and hardening guide, not a report.

### 10.4 OWASP Top 10 for LLM Applications (2025) and Top 10 for Agentic Applications (2026)

**Status (Fact).** The 2025 LLM list and the first agentic list (released 9 December 2025) are published by the OWASP GenAI Security Project ([LLM Top 10](https://genai.owasp.org/llm-top-10/); [Agentic Top 10](https://genai.owasp.org/resource/owasp-top-10-for-agentic-applications-for-2026/)).

| REQ | Risk | Design answer |
|---|---|---|
| REQ-OWASP-L01 | LLM01 Prompt injection | F-28, F-05; blast radius limited by F-01 |
| REQ-OWASP-L02 | LLM02 Sensitive information disclosure | F-24, F-25, F-30, F-33 |
| REQ-OWASP-L03 | LLM03 Supply chain | F-42, F-18 |
| REQ-OWASP-L04 | LLM04 Data and model poisoning | F-37 (signed packs), F-22, F-06 (provenance) |
| REQ-OWASP-L05 | LLM05 Improper output handling | Typed view specs with schema validation; no model output is executed (F-28) |
| REQ-OWASP-L06 | LLM06 Excessive agency | F-01, F-02, F-03, F-05, F-13 |
| REQ-OWASP-L07 | LLM07 System prompt leakage | No secrets or entitlements in prompts (F-33, F-30) |
| REQ-OWASP-L08 | LLM08 Vector and embedding weaknesses | Entitlement filtering applied at retrieval; per-tenant indexes (F-30, F-36) |
| REQ-OWASP-L09 | LLM09 Misinformation | F-07, F-09, F-14 |
| REQ-OWASP-L10 | LLM10 Unbounded consumption | F-41 |
| REQ-OWASP-A01 | ASI01 Agent goal hijack | F-28, deterministic guardrail nodes, F-05 |
| REQ-OWASP-A02 | ASI02 Tool misuse and exploitation | F-01, F-03, F-05 |
| REQ-OWASP-A03 | ASI03 Identity and privilege abuse | F-02, F-30 (agent acts with the requesting user's entitlements, never more) |
| REQ-OWASP-A04 | ASI04 Agentic supply chain vulnerabilities | F-42, F-04 (connector admission, signed manifests) |
| REQ-OWASP-A05 | ASI05 Unexpected code execution | No general code-execution tool; analytics run as parameterised, validated queries (F-03) |
| REQ-OWASP-A06 | ASI06 Memory and context poisoning | Per-investigation state only; no cross-case long-term memory by default; F-06 provenance |
| REQ-OWASP-A07 | ASI07 Insecure inter-agent communication | Sub-agents are in-process graph nodes exchanging typed state; no open agent-to-agent network |
| REQ-OWASP-A08 | ASI08 Cascading failures | Step limits, circuit breakers, F-17, F-41 |
| REQ-OWASP-A09 | ASI09 Human-agent trust exploitation | F-14, F-45, F-07 |
| REQ-OWASP-A10 | ASI10 Rogue agents `[UNVERIFIED: title of ASI10]` | F-11, F-20, F-17 |

### 10.5 MITRE ATLAS

**Status (Fact).** ATLAS is maintained as a living knowledge base and added agent-focused techniques through 2025 and 2026 (for example, poisoned agent tools); version and technique counts differ between sources ([MITRE ATLAS](https://atlas.mitre.org/); [CSA gap analysis](https://labs.cloudsecurityalliance.org/research/csa-research-note-atlas-agentic-gap-analysis-20260327/)). **What it expects.** REQ-ATLAS-01: threat modelling and red-teaming against documented adversary techniques. **Design answer:** the red-team suite in the evaluation harness is indexed to ATLAS technique IDs and OWASP items, and is part of model admission and CI (F-19, F-18, F-28). **Firm's responsibility:** its own penetration testing and threat intelligence.

## 11. Tipping-off and SAR confidentiality across UK, EU and US

### 11.1 The legal position

| Jurisdiction | Rule | Source |
|---|---|---|
| UK | Offence for a person in the regulated sector to disclose that a SAR-type disclosure has been made, or that an investigation is contemplated or under way, where the disclosure is likely to prejudice an investigation and the information came to them in the course of regulated-sector business. Defences for disclosures within the undertaking or group, between certain institutions, to supervisors, and where the person did not know or suspect prejudice. Separate offence of prejudicing an investigation (s.342). Parallel terrorism provisions. | [POCA s.333A](https://www.legislation.gov.uk/ukpga/2002/29/section/333A); ss.333B-333D; [TA 2000 s.21D](https://www.legislation.gov.uk/ukpga/2000/11/section/21D); [Law Society note](https://www.lawsociety.org.uk/topics/anti-money-laundering/tipping-off-a-client) |
| EU | Obliged entities and their directors, employees and agents must not disclose to the customer or third parties that information is being, will be or has been transmitted to the FIU or that ML/TF analysis is being or may be carried out. Exceptions for authorities, group sharing and same-transaction sharing. Applies from 10 July 2027; AMLD national law until then. | [AMLR Art. 73](https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=OJ:L_202401624) |
| US | No bank, director, officer, employee or agent may notify any person involved in the transaction that it has been reported; a SAR and any information that would reveal the existence of a SAR are confidential, with limited sharing permitted (for example with certain affiliates and authorities). | [31 U.S.C. 5318(g)(2)](https://www.law.cornell.edu/uscode/text/31/5318); [31 CFR 1020.320(e)](https://www.ecfr.gov/current/title-31/subtitle-B/chapter-X/part-1020/subpart-C/section-1020.320) |

Data-subject rights do not override these rules. In the UK, DPA 2018 Schedule 2 allows access requests to be refused to the extent that complying would prejudice the prevention or detection of crime ([ICO guidance on exemptions](https://ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/exemptions/a-guide-to-the-data-protection-exemptions/)); EU AML law restricts the right of access to avoid obstructing inquiries (AMLR Art. 76 read with GDPR Art. 23) `[UNVERIFIED: exact paragraph]`. The restriction is not a blanket: it applies "to the extent" necessary, so a DSAR response still needs case-by-case human judgement.

### 11.2 How an AI assistant could tip off, and the control for each path

| Leak path | Example | Control |
|---|---|---|
| Customer-facing output | Generated message to the customer explaining a delay or asking pointed questions | None exists: no customer channel, no outbound messaging, no email tool (F-32, F-01, F-05). REQUEST_INFORMATION produces an internal note for the analyst, with wording guidance that any customer contact is drafted by the firm under its own tipping-off procedure. |
| Internal over-exposure | Relationship manager, or anyone outside the investigation, sees that a customer is under review or that a SAR exists | Case-level need-to-know and ethical walls (F-30, F-31); "SAR exists" and "law-enforcement request" are a separate restricted classification visible only to designated roles (F-25, F-32). |
| Cross-case retrieval | Search or agent memory surfaces another case's suspicion in an unrelated investigation | Entitlement filtering at retrieval; no cross-case memory by default; every retrieval logged (F-30, F-11). |
| Model provider | SAR text or the fact of filing sent to an external model API; provider retention or sub-processor access | SAR-restricted class never leaves tier T0 by default policy; all other data tokenised for T1/T2; zero-retention settings recorded (F-25, F-24, F-26). Whether sending tokenised case data to a contracted processor is a "disclosure" at all is a legal question. **Needs professional review**, particularly for US SAR confidentiality and cross-border affiliate limits. |
| Exports | Narrative draft or evidence pack forwarded outside the team | Watermark, classification banner, export logged with user and purpose, optional approval for bulk export (F-32, F-39, F-11). |
| Logs and telemetry | Customer names or SAR flags in application logs, traces or third-party observability | Logs carry tokens and evidence IDs, not raw values; LLM tracing self-hosted (F-24, F-33, F-41). |
| DSAR response | Platform records returned in a subject-access bundle | DSAR tooling tags restricted material for human review (F-35). |
| Behavioural inference | Customer deduces an investigation from account behaviour | Out of the product's reach: the assistant changes nothing in any source system (F-01). |
| Prompt injection via customer-supplied documents | A document instructs the assistant to reveal case status in an output that later reaches the customer | Retrieved text is untrusted data; no output route to the customer exists (F-28, F-32). |

### 11.3 Residual risk (Judgement)

The largest residual risk is human: an analyst pasting assistant output into a customer email. The controls are labelling, training and export logging; they reduce but do not remove it. The second is the model-provider question above; firms with low appetite should run SAR-adjacent work on in-perimeter models only (F-43).

## 12. Regulatory calendar

| Date | Event | Source |
|---|---|---|
| 2 Dec 2026 | End of AI Act Art. 50(2) transition for generative systems already on the market; new Art. 5 prohibitions apply | [Reg. (EU) 2026/1744](https://eur-lex.europa.eu/eli/reg/2026/1744/oj/eng) (recitals; operative text `[UNVERIFIED]`) |
| Q1 2027 | FCA AI Live Testing evaluation report expected | [Bratby Law](https://bratby.law/fca-ai-approach-ai-lab/) |
| TBD | FinCEN AML/CFT programme final rule (12-month implementation proposed) | [Mayer Brown](https://www.mayerbrown.com/en/insights/publications/2026/04/out-with-the-old-in-with-the-risk-based-fincen-proposes-fundamental-reform-of-aml-cft-program-requirements) |
| TBD | US interagency request for information on AI in banking | [CRA](https://www.crai.com/insights-events/publications/model-risk-management-guidance-sr-26-2-in-the-era-of-ai/) `[UNVERIFIED]` |
| 1 May 2027 | OSFI E-23 (2027) effective | [OSFI](https://www.osfi-bsif.gc.ca/node/1893) |
| 1 Jul 2027 | AMLA begins first selection of directly supervised entities | [guide](https://financialregulations.eu/blog/eu-aml-package-amla-amlr-guide) |
| 10 Jul 2027 | AMLR applies | [EUR-Lex](https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=OJ:L_202401624) |
| 7 Oct 2027 | MAS AI risk management guidelines effective | [Rajah & Tann](https://www.rajahtannasia.com/?p=199478) |
| 2 Dec 2027 | AI Act Annex III high-risk obligations apply | [Reg. (EU) 2026/1744](https://eur-lex.europa.eu/eli/reg/2026/1744/oj/eng) |
| 2028 | AMLA direct supervision begins | [guide](https://financialregulations.eu/blog/eu-aml-package-amla-amlr-guide) |
| 2 Aug 2028 | AI Act Annex I high-risk obligations apply | [Reg. (EU) 2026/1744](https://eur-lex.europa.eu/eli/reg/2026/1744/oj/eng) |

## 13. Requirement-to-feature traceability matrix

Legend: **P** = primary control, **S** = supporting control. "Firm" = residual obligation that the software cannot discharge.

| REQ ID | Requirement (short) | Primary features | Supporting | Firm residual |
|---|---|---|---|---|
| REQ-FATF-01 | Risk-based approach | F-37, F-08 | F-20 | Risk assessment and appetite |
| REQ-FATF-02 | Reconstructable records | F-06, F-11 | F-10, F-34 | Retention policy |
| REQ-FATF-03 | Report suspicion; no tipping off | F-32, F-13 | F-39 | Reporting decision |
| REQ-FATF-04 | New-technology risk assessed; explainable, overseen | F-23, F-18 | F-12, F-16 | Decision to deploy |
| REQ-FATF-05 | Internal controls, audit, training | F-11, F-15 | F-45 | Audit function |
| REQ-EGM-01 | Useful, clear reports | F-39 | F-07 | Report content |
| REQ-EGM-02 | Attributed indicators | F-37 | - | Licence terms |
| REQ-WOLF-01 | Legitimate purpose | F-23, F-30 | F-21 | Ethics governance |
| REQ-WOLF-02 | Proportionate, validated use | F-16, F-19 | F-18 | Proportionality judgement |
| REQ-WOLF-03 | Expertise and understanding | F-23, F-45 | F-12 | Staffing |
| REQ-WOLF-04 | Accountability and oversight | F-13, F-22 | F-17 | Named accountable owners |
| REQ-WOLF-05 | Openness and transparency | F-12, F-10 | F-11 | Regulator dialogue |
| REQ-WOLF-06 | Outcome-based effectiveness | F-20 | F-15 | Metric targets |
| REQ-BCBS-01 | Data accuracy and lineage | F-38 | F-06, F-08 | Source data quality |
| REQ-MLR-01 | Policies; scrutiny; new-tech assessment | F-37, F-12 | F-23, F-07 | Policies |
| REQ-MLR-02 | Internal controls and audit | F-11, F-22 | F-15 | Nominated officer, audit |
| REQ-MLR-03 | Training | F-45 | - | Training programme |
| REQ-MLR-04 | Ongoing monitoring scrutiny | F-06, F-07 | F-08 | Monitoring in TM platform |
| REQ-MLR-05 | Record keeping and deletion | F-34 | F-11 | Retention schedule |
| REQ-MLR-06 | Purpose-limited personal data | F-30, F-25 | F-23 | Lawful use |
| REQ-POCA-01 | Human suspicion and internal reporting | F-13, F-08 | F-20, F-16 | Disclosure decisions |
| REQ-POCA-02 | No tipping off / prejudice | F-32 | F-30, F-31, F-25 | Staff conduct |
| REQ-POCA-03 | Defensible record of decision | F-08, F-13 | F-11 | Nominated officer record |
| REQ-JMLSG-01 | Documented evaluation and reasons | F-08, F-13 | F-07 | Following guidance |
| REQ-JMLSG-02 | Senior-management understanding of systems | F-23 | F-12, F-45 | Senior management |
| REQ-JMLSG-03 | Effectiveness review | F-19, F-20 | F-15 | Review cycle |
| REQ-FCA-01 | Adequate, assessed financial-crime controls | F-19, F-20 | F-11 | SYSC compliance |
| REQ-FCA-02 | Senior-manager accountability | F-22, F-23 | F-13 | SM&CR allocation |
| REQ-FCA-03 | Outsourcing and third-party control | F-27, F-44 | F-43 | Contracts |
| REQ-FCA-04 | Fair customer outcomes downstream | F-21 | F-08, F-14 | Exit decisions |
| REQ-FCA-05 | Investigation quality | F-07, F-15 | F-12 | Staffing, QA policy |
| REQ-BOE-01 | Real oversight of third-party AI | F-18 | F-10, F-44 | Vendor management |
| REQ-BOE-02 | Post-deployment monitoring | F-20 | F-40 | Thresholds |
| REQ-BOE-03 | Bounded agent autonomy | F-01, F-05 | F-41, F-13 | Use policy |
| REQ-SS123-01 | Identify, classify, inventory | F-23 | F-44 | Inventory ownership |
| REQ-SS123-02 | Governance | F-22 | F-23 | Board, SMF |
| REQ-SS123-03 | Development and use within purpose | F-19, F-23 | F-30, F-45 | Use policy |
| REQ-SS123-04 | Independent validation | F-19, F-10 | F-16, F-20 | Second-line validation |
| REQ-SS123-05 | Mitigants and escalation | F-17, F-09 | F-40 | Exceptions process |
| REQ-SS123-06 | Third-party models | F-18 | F-27, F-10 | Vendor due diligence |
| REQ-UKGDPR-01 | Meaningful human involvement | F-13, F-14 | F-15, F-20 | Operational reality |
| REQ-UKGDPR-02 | DPIA | F-23 | F-44 | DPIA sign-off |
| REQ-UKGDPR-03 | Minimisation and other principles | F-24, F-25 | F-34, F-07 | Controller duties |
| REQ-UKGDPR-04 | Lawful basis; offence data | F-30 | F-23 | Legal basis |
| REQ-UKGDPR-05 | Processors and transfers | F-26, F-43 | F-36, F-44 | Contracts, transfer assessments |
| REQ-UKGDPR-06 | Subject access with restrictions | F-35 | F-32 | DSAR decisions |
| REQ-UKGDPR-07 | Records; by design | F-44, F-24 | F-38 | Records of processing |
| REQ-AMLR-01 | Policies and risk assessment | F-37, F-23 | F-20 | Policies |
| REQ-AMLR-02 | FIU reporting | F-39, F-13 | F-08 | Reporting |
| REQ-AMLR-03 | Prohibition of disclosure | F-32 | F-30, F-31 | Staff conduct |
| REQ-AMLR-04 | AI decisions: human intervention, explanation | F-13, F-12 | F-14, F-08 | Explanations to customers |
| REQ-AMLR-05 | Retain records of suspicion assessments | F-08, F-34 | F-11 | Retention schedule |
| REQ-AMLR-06 | Purpose-bound data | F-25, F-30 | F-38 | Controller duties |
| REQ-AIA-01 | AI literacy | F-45 | F-23 | Literacy programme |
| REQ-AIA-02 | Risk management system | F-23, F-19 | F-20 | Own risk process |
| REQ-AIA-03 | Data governance; bias detection | F-21, F-38 | F-19 | Data governance |
| REQ-AIA-04 | Technical documentation | F-23 | F-42 | Maintaining it |
| REQ-AIA-05 | Automatic logging | F-11, F-06 | F-10 | Log retention |
| REQ-AIA-06 | Transparency to deployers | F-23, F-18 | F-45 | Reading it |
| REQ-AIA-07 | Human oversight | F-13, F-14, F-17 | F-12, F-09 | Competent overseers |
| REQ-AIA-08 | Accuracy, robustness, cybersecurity | F-18, F-28 | F-04, F-42 | Environment security |
| REQ-AIA-09 | Deployer duties | F-30, F-11 | F-34 | Deployer obligations |
| REQ-AIA-10 | AI-generated content transparency | F-45, F-39 | - | Downstream use |
| REQ-AIA-11 | GPAI provider obligations upstream | F-44 | F-18 | Provider selection |
| REQ-AIA-12 | Post-market monitoring, incidents | F-20, F-40 | - | Reporting |
| REQ-DORA-01 | ICT risk management | F-42, F-41 | F-33, F-36 | Framework |
| REQ-DORA-02 | Incident management | F-40 | F-17, F-11 | Reporting |
| REQ-DORA-03 | Resilience testing | F-19 | F-17 | Test programme |
| REQ-DORA-04 | Third-party risk, register, exit | F-27, F-44 | F-43, F-18 | Register, exit plan |
| REQ-DORA-05 | Contract terms | F-26 (records) | F-44 | Contracts |
| REQ-GDPR-01 | Art. 22 / SCHUFA | F-13, F-14 | F-15, F-20 | Operational reality |
| REQ-GDPR-02 | DPIA | F-23 | F-44 | DPIA |
| REQ-GDPR-03 | Purpose, minimisation, storage | F-24, F-25, F-34 | F-30 | Controller duties |
| REQ-GDPR-04 | Lawful basis; Art. 10 | F-30 | F-23 | Legal basis |
| REQ-GDPR-05 | By design; security | F-24, F-33 | F-29, F-11 | Environment |
| REQ-GDPR-06 | Processors; transfers | F-26, F-43 | F-36 | Contracts |
| REQ-GDPR-07 | Rights with restrictions | F-35 | F-32 | Decisions |
| REQ-USMRM-01 | Own governance for GenAI | F-23 | F-22 | Policy |
| REQ-USMRM-02 | Materiality tiering | F-23 | - | Tiering decision |
| REQ-USMRM-03 | Effective challenge | F-19, F-10 | F-12, F-15 | Independent staff |
| REQ-USMRM-04 | Validation pillars | F-19, F-20, F-16 | F-10 | Validation |
| REQ-USMRM-05 | Inventory, documentation | F-23, F-44 | - | Inventory |
| REQ-USMRM-06 | Vendor model validation | F-18 | F-10 | Vendor due diligence |
| REQ-USMRM-07 | Use controls; change management | F-22, F-30 | - | Approval |
| REQ-US2018-01 | Parallel pilot | F-16 | F-17 | Examiner engagement |
| REQ-BSA-01 | Reasonably designed programme | F-11, F-19 | F-15 | Programme |
| REQ-BSA-02 | SAR timing and retention | F-08, F-13 | F-11, F-34 | Filing |
| REQ-BSA-03 | SAR confidentiality | F-32, F-25 | F-30, F-24 | Sharing decisions |
| REQ-BSA-04 | Narrative quality | F-39 | F-07 | Final narrative |
| REQ-FFIEC-01 | Alert management and disposition documentation | F-08, F-13 | F-12, F-15, F-20 | Policies, staffing |
| REQ-NYDFS-01 | Investigation and decision protocols documented | F-37, F-08 | F-22, F-11 | Protocol ownership |
| REQ-NYDFS-02 | Data, governance, vendor, people | F-38, F-22 | F-18, F-45 | Programme |
| REQ-NYDFS-03 | No changes to avoid filing | F-01 | F-13 | Conduct |
| REQ-NYDFS-04 | Annual certification | F-23, F-19 | F-11 | Certification |
| REQ-USAI-01 | Bound, audit and stop agents | F-01, F-17 | F-05, F-11 | - |
| REQ-MAS-01 | Oversight and accountability | F-22, F-23 | - | Board |
| REQ-MAS-02 | Inventory and materiality | F-23, F-44 | - | Assessment |
| REQ-MAS-03 | Life-cycle controls | F-19, F-20, F-22 | F-12, F-13, F-21, F-38 | Operation |
| REQ-MAS-04 | Limit, suspend or replace third-party AI | F-17, F-27 | F-18 | Decision |
| REQ-MAS-05 | FEAT | F-21, F-12 | F-13 | Ethics governance |
| REQ-HKMA-01 | Governed AI adoption in AML | F-19, F-18 | F-12 | Plans to HKMA |
| REQ-HKMA-02 | Consequential decisions with staff | F-01, F-13 | - | Staffing |
| REQ-HKMA-03 | Fairness, transparency, privacy | F-21, F-24 | F-45 | Policy |
| REQ-AUS-01 | Risk-based programme | F-37, F-23 | F-08 | Programme |
| REQ-AUS-02 | Reporting; tipping-off | F-32, F-39 | - | Reports |
| REQ-AUS-03 | Service-provider resilience | F-27, F-43 | F-44 | CPS 230 |
| REQ-OSFI-01 | Inventory and rating | F-23, F-44 | - | Rating |
| REQ-OSFI-02 | Lifecycle governance | F-19, F-22, F-20 | F-18 | Approval |
| REQ-OSFI-03 | Third-party models; limited pre-validation use | F-18, F-16 | F-10 | Exceptions policy |
| REQ-OSFI-04 | Explainability and bias | F-12, F-21 | - | Review |
| REQ-NIST-01..04 | Govern, Map, Measure, Manage | F-22, F-23, F-19, F-17 | F-20, F-40, F-44 | Programme |
| REQ-NIST-05..11 | GenAI profile risks | F-07, F-24, F-28, F-21, F-14, F-42, F-45 | F-06, F-09, F-25 | Programme |
| REQ-ISO42-01 | AI management system evidence | F-23 | F-19, F-20, F-22 | The management system |
| REQ-ISO27-01 / REQ-SOC2-01 | Security controls | F-29, F-30, F-33, F-11 | F-42, F-34, F-36, F-40 | Certification scope |
| REQ-OWASP-L01..L10 | LLM application risks | F-28, F-24, F-01, F-07, F-41 | see 10.4 | Pen testing |
| REQ-OWASP-A01..A10 | Agentic risks | F-01, F-05, F-28, F-17 | see 10.4 | Pen testing |
| REQ-ATLAS-01 | Threat-informed red-teaming | F-19 | F-18, F-28 | Own red team |

**Coverage check (features to requirements).** Every feature F-01 to F-45 is cited by at least one requirement. The most heavily relied-on features are F-23 (documentation pack), F-13 (human decision capture), F-19 (evaluation harness), F-11 (audit log), F-18 (model admission) and F-32 (tipping-off guards). **Judgement:** these six should be treated as non-negotiable scope for the first release that is shown to analysts; shadow mode (F-16) must precede it.

## 14. What always remains the deploying firm's responsibility

No configuration of the product transfers these:

1. **The decisions.** Suspicion, reporting, customer exit, consent requests. The assistant recommends; named people decide.
2. **Classification and deployment approval.** Whether the system is a model, which tier, whether it is high-risk under the AI Act in the firm's use, and the sign-off to go live.
3. **Independent validation.** The harness makes validation cheaper; it does not make it independent.
4. **Controller duties.** Lawful basis, DPIA, processor contracts, transfer assessments, privacy notices, DSAR decisions.
5. **Model-provider contracting and due diligence.** Retention terms, sub-processors, audit rights, location, exit.
6. **Source data quality and entitlements.** Read-only credentials must be issued correctly by the firm; the platform verifies but cannot grant.
7. **People.** Training, staffing of oversight, culture that makes overrides normal.
8. **Regulator engagement.** Notifying or consulting supervisors where expected.
9. **Keeping this map current.** Several regimes are in motion (section 12).

## 15. Unverified items and professional-review list

| # | Item | Why it matters | Action |
|---|---|---|---|
| 1 | Operative text of Regulation (EU) 2026/1744 for Arts. 49, 50, 111, 113 | Exact AI Act dates and Art. 50 marking transition | Read consolidated text on EUR-Lex |
| 2 | Whether a FinCEN final AML/CFT programme rule has issued | US programme baseline | Check Federal Register |
| 3 | Whether the US interagency AI request for information has been published; FDIC November 2026 request | Future US expectations for generative/agentic AI | Check agency sites |
| 4 | PRA April 2026 clarification to SS1/23; Bank roundtable summary | UK model-risk baseline | Read PRA publication |
| 5 | HM Treasury approval of September 2026 JMLSG revisions; paragraph references | Statutory-defence value of guidance | Check JMLSG site |
| 6 | Final ICO guidance on Articles 22A-22D; scope of recognised legitimate interests | "Meaningful human involvement" test | Check ICO site |
| 7 | AMLA technical standards adoption | Detailed EU expectations from July 2027 | Track Official Journal |
| 8 | MAS guideline phasing beyond 7 October 2027; MindForge toolkit details | Singapore timing | Read MAS PDF |
| 9 | HKMA circular references for generative-AI sandbox and consumer-protection principles | Hong Kong baseline | Check HKMA site |
| 10 | AUSTRAC AI guidance (none found); reformed tipping-off wording and date | Australian baseline | Check AUSTRAC site |
| 11 | CJEU *SCHUFA* link; EU-US Data Privacy Framework status | Art. 22 reading; transfers | Counsel |
| 12 | OWASP ASI10 title; MITRE ATLAS current version | Threat catalogue indexing | Check primary sites |
| 13 | 2018 US joint innovation statement quotations; FATF 2021 report wording | Pilot protection; oversight wording | Re-read primaries |
| 14 | Whether tokenised case data sent to a model provider is a "disclosure" under SAR-confidentiality and tipping-off law | Decides which model tiers may be used for SAR-adjacent work | Counsel, per jurisdiction |
| 15 | AI Act "provider" status of a firm deploying source-available software; availability of the open-source exemption | Allocation of AI Act duties | Counsel |
| 16 | Whether an unreviewed AI "SAR consideration" output creates objective-limb exposure (POCA s.330) or starts a US SAR clock | Shadow-mode protocol design | Counsel before shadow mode starts |
| 17 | AMLR Art. 76(5) data-scope limit versus use of adverse media and network data | Lawful scope of inputs in the EU | Counsel |
| 18 | DORA status of model providers as ICT third-party service providers and "critical or important function" classification | Register and exit obligations | Firm's DORA function |

**Challenge to baseline decision: none.** One refinement is recommended: add a distinct **SAR-restricted** data classification (existence of a SAR, law-enforcement requests, consent/DAML status) that by default never leaves model tier T0 and is visible only to designated roles. It is reflected above under F-25 and F-32 and should be carried into the privacy and security documents.
