# Typologies, Indicator Packs, Adjudication Rubric and Narrative Support

Status: plan (nothing built). Date of research: 2026-12-06. Working product name: ELLA (may change; "the assistant" is used below).

Conventions used in this document:

- **Fact** = a statement supported by the linked source. **Judgement** = the author's design opinion.
- `[UNVERIFIED]` = could not be confirmed against a primary source during research; check before relying on it.
- **Needs professional review** = a legal or regulatory point that the deploying firm's counsel, MLRO or compliance function must confirm for its own jurisdictions.
- The canonical table and field names used in examples (`transaction`, `account`, `party`, `order_event`, `execution`, `settlement_instruction`, and so on) are illustrative. The authoritative model is in [data-model-and-semantic-layer.md](data-model-and-semantic-layer.md).

## Contents

1. [Purpose and design position](#1-purpose-and-design-position)
2. [Source library: where indicators come from](#2-source-library-where-indicators-come-from)
3. [Machine-readable taxonomies: reuse assessment](#3-machine-readable-taxonomies-reuse-assessment)
4. [Typology library](#4-typology-library)
5. [Indicator pack specification](#5-indicator-pack-specification)
6. [Illustrative indicator definitions (YAML)](#6-illustrative-indicator-definitions-yaml)
7. [Pack lifecycle and governance](#7-pack-lifecycle-and-governance)
8. [How the LLM uses indicator hits](#8-how-the-llm-uses-indicator-hits)
9. [Alert adjudication rubric](#9-alert-adjudication-rubric)
10. [SAR/STR narrative support (draft only)](#10-sarstr-narrative-support-draft-only)
11. [Order, execution and settlement data: market abuse and settlement fraud](#11-order-execution-and-settlement-data-market-abuse-and-settlement-fraud)
12. [Coverage caveats: what cannot be detected without particular data](#12-coverage-caveats-what-cannot-be-detected-without-particular-data)
13. [Open questions and items needing professional review](#13-open-questions-and-items-needing-professional-review)
14. [Source index](#14-source-index)

---

## 1. Purpose and design position

This document defines the financial-crime domain content of the platform: what the assistant knows about typologies, how that knowledge is expressed, how it is applied to an alert, and what a recommendation must contain.

Five positions are fixed (Judgement, consistent with the shared architecture):

1. **Indicators are held as data.** Every red flag the assistant can assert is defined in a declarative, versioned, source-cited *indicator pack*. A financial-crime subject-matter expert can read, challenge and approve a pack without reading application code.
2. **Deterministic engines compute; the LLM interprets.** An indicator "hit" is produced only by a deterministic evaluation (SQL on the canonical model in the per-investigation DuckDB workspace, or a named graph/statistical routine) and is written to the evidence ledger as an evidence item. The LLM may never state that an indicator fired unless a hit record with an evidence ID exists. The citation-checker node enforces this.
3. **An indicator is not a finding of crime.** Every source listed below says the same thing: red flags are prompts for further review, and a single indicator rarely justifies suspicion on its own. The FATF/Egmont TBML indicator report states that its indicators are neither exhaustive nor, on their own, determinative ([FATF/Egmont, March 2021](https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Trade-Based-Money-Laundering-Risk-Indicators.pdf)). Each indicator therefore carries its documented benign explanations, and the rubric requires the assistant to test them.
4. **The output is a recommendation with a documented rationale**, in a fixed set of dispositions (section 9). The human decides and acts in the source systems.
5. **Jurisdiction is a parameter.** Thresholds, reporting terminology (SAR, STR, SMR, STOR), code lists and narrative formats differ by regime; packs carry jurisdictional defaults that the deploying firm must confirm.

This is not a detection-rule library and does not replace a transaction-monitoring (TM) system. The TM platform generates alerts, and what each of the firm's own TM scenarios means (its logic, thresholds, segments and known noise) is captured separately in a reviewed "TM profile" described in [tm-knowledge-onboarding.md](tm-knowledge-onboarding.md). The indicator packs are used (a) to *corroborate or weaken* an existing alert during triage, (b) in the hunting graph to surface candidate patterns for a human to consider, and (c) to structure the explanation. Running packs as a production detection control would change the product's regulatory character and is out of scope.

---

## 2. Source library: where indicators come from

Each indicator in a pack must cite at least one entry in this library (or a firm-internal source registered in the same way). The table records what each source provides and how it is used. All were checked on 2026-12-06 unless marked.

### 2.1 International standard-setter and FIU sources

| Source | What it gives | Use in packs | Link |
|---|---|---|---|
| FATF/Egmont, *Trade-Based Money Laundering: Risk Indicators* (March 2021) | Indicators grouped as structural, trade activity, trade documents and commodities, account and transaction activity | TBML pack: direct citation per indicator | [PDF](https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Trade-Based-Money-Laundering-Risk-Indicators.pdf), [landing page](https://www.fatf-gafi.org/en/publications/Methodsandtrends/Trade-based-money-laundering-indicators.html) |
| FATF/Egmont, *TBML: Trends and Developments* (Dec 2020) | Techniques (over/under-invoicing, phantom shipment, multiple invoicing), case studies | TBML typology description | [PDF](https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Trade-Based-Money-Laundering-Trends-and-Developments.pdf) |
| FATF, *Virtual Assets Red Flag Indicators* (Sept 2020) | Red flags by transactions, patterns, anonymity, senders/recipients, source of funds, geography | Crypto pack | [PDF](https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Virtual-Assets-Red-Flag-Indicators.pdf) |
| FATF, *Targeted Update on VA/VASPs* (2025) | Current risk picture (stablecoins, DeFi, fraud linkage) | Crypto pack context | [PDF](https://www.fatf-gafi.org/content/dam/fatf-gafi/recommendations/2025-Targeted-Upate-VA-VASPs.pdf.coredownload.pdf) |
| FATF/Interpol/Egmont, *Illicit Financial Flows from Cyber-Enabled Fraud* (Nov 2023) and FATF *Cyber-Enabled Fraud* paper (Feb 2026) | Mule network structure, rapid layering, indicators for fraud proceeds | Mule, APP-fraud packs | [2023 PDF](https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Illicit-financial-flows-cyber-enabled-fraud.pdf), [2026 PDF](https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/cyber-enabled-fraud-paper.pdf.coredownload.inline.pdf) |
| FATF, *Professional Money Laundering* (July 2018) | Third-party laundering roles, account-settlement and proxy network schemes | Layering, mule-controller, round-tripping packs | [PDF](https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Professional-Money-Laundering.pdf) |
| FATF, *Complex Proliferation Financing and Sanctions Evasion Schemes* (June 2025) | Front companies, intermediaries, maritime/commodity evasion | PF and sanctions-evasion packs | [PDF](https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Complex-PF-Sanctions-Evasions-Schemes.pdf.coredownload.inline.pdf) |
| FATF, *Guidance on Proliferation Financing Risk Assessment and Mitigation* (June 2021) | PF risk indicators (annex) | PF pack | [FATF PF topic page](https://www.fatf-gafi.org/en/topics/proliferation-financing.html) (the direct PDF link found during research carried a March 2020 consultation header: `[UNVERIFIED]` which file is final) |
| FATF, *Comprehensive Update on Terrorist Financing Risks* (July 2025) | Current TF methods (low-value, crowdfunding, VAs, NPO abuse, hawala) | TF pack | [PDF](https://www.fatf-gafi.org/content/dam/fatf-gafi/publications/Comprehensive-Update-on-Terrorist-Financing-Risks-2025.pdf.coredownload.inline.pdf) |
| FATF/APG, *Financial Flows from Human Trafficking* (2018) | Indicators by exploitation type (sexual, labour, organ) | Human-trafficking pack | [PDF](https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Human-Trafficking-2018.pdf) |
| FATF, *Detecting, Disrupting and Investigating Online Child Sexual Exploitation* (March 2025) | Financial indicators of live-streamed abuse and sextortion | Sub-pack under human exploitation | Referenced in [FATF Feb 2025 plenary outcomes](https://www.fatf-gafi.org/en/publications/Fatfgeneral/outcomes-fatf-plenary-february-2025.html); direct PDF `[UNVERIFIED]` |
| FATF, *Horizon Scan: AI and Deepfakes* | Emerging risk: synthetic identity, deepfake-enabled fraud | Fraud pack context | [PDF](https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Horizon%20Scan%20AI%20and%20Deepfakes.pdf.coredownload.inline.pdf) |
| Egmont Group, *FIU Tools and Practices for Investigating Laundering of the Proceeds of Corruption* (public summary, July 2019), containing the Egmont corruption indicator set | Indicators grouped by public procurement, unexplained wealth, general | Bribery and corruption pack | [PDF](https://egmontgroup.org/wp-content/uploads/2021/09/2019_Public_Summary_FIU_Tools_and_Practices_for_Investigating_Laundering_of_the_Proceeds_of_Corruption.pdf). A secondary source counts 72 indicators; count `[UNVERIFIED]` |
| Egmont Group, *Best Egmont Cases* (2014-2020) | Sanitised FIU case studies | Test-scenario inspiration for synthetic data | [PDF](https://egmontgroup.org/wp-content/uploads/2022/01/2021-Financial.Analysis.Cases_.2014-2020-3.pdf) |
| Wolfsberg Group, *Statement on Effective Monitoring for Suspicious Activity* Part I (2024) and Part II: *Transitioning to Innovation* (Aug 2025) | Outcome-focused monitoring; validation, model-risk balance and explainability as pillars of innovation | Rubric design, governance of packs | [Part II news release](https://wolfsberg-group.org/news/the-wolfsberg-group-publishes-its-second-statement-on-effective-monitoring-for-suspicious-activity) |
| Wolfsberg/ICC/BAFT *Trade Finance Principles* (2019) | Trade-finance control expectations and red flags | TBML pack | [Wolfsberg resources](https://wolfsberg-group.org/resources) `[UNVERIFIED]` direct link |

### 2.2 United Kingdom

| Source | What it gives | Link |
|---|---|---|
| HM Treasury/Home Office, *National Risk Assessment of ML and TF 2025* (July 2025) | Sector and threat ratings; fraud as largest predicate; convergence of laundering, kleptocracy and sanctions evasion; EMIs, payment firms and cryptoassets assessed high risk | [gov.uk](https://www.gov.uk/government/publications/national-risk-assessment-of-money-laundering-and-terrorist-financing-2025), [PDF](https://assets.publishing.service.gov.uk/media/6877be59760bf6cedaf5bd4f/National_Risk_Assessment_of_Money_Laundering_and_Terrorist_Financing_2025_FINAL.pdf); sector commentary in [DLA Piper](https://www.dlapiper.com/insights/publications/2025/10/the-uk-s-money-laundering-risks-reach-new-heights) |
| NCA/UKFIU, *SAR Glossary Codes and Reporting Routes* | Codes that route SARs to the right teams | Latest PDF confirmed during research is June 2022 v2.0 ([copy hosted by the Law Society of Scotland](https://www.lawscot.org.uk/media/ttcmkvtd/glossary-codes-and-reporting-routes-june-2022-v2.pdf)). NCA guidance of November 2025 indicates that code definitions now live in the SAR Portal ([copy](https://hunningsconsultancy.co.uk/wp-content/uploads/2025/11/SARs-Best-Practice-Submitting-a-SAR-updated-guidance-from-the-NCA-Nov-2025.pdf)). The authoritative current list must be taken from the SAR Portal: `[UNVERIFIED]` |
| NCA/UKFIU, *Guidance on submitting better quality SARs* (v9.0 seen) and *SARs Reporter Booklet* (June 2026 edition reported) | What a good SAR contains | [v9.0 copy](https://www.iab.org.uk/wp-content/uploads/2023/09/Guidance-on-submitting-better-quality-Suspicious-Activity-Reports-SARs-v9.0.pdf); booklet reported in [secondary commentary](https://www.legalcomplianceservices.co.uk/ncas-new-sars-reporter-booklet-practical-tips-for-law-firms/) |
| NCA red and amber alerts | Typology-specific indicators issued to reporters (often restricted circulation) | Firm-internal registration; many are not public. Packs must be able to cite non-public sources by reference without embedding their text |
| JMLSG Guidance, Part I (ch. 5 CDD and monitoring, ch. 6 suspicious activity reporting) and Part II (sectoral) | HM Treasury-approved industry guidance; courts must consider it | [Revisions page](https://www.jmlsg.org.uk/revisions/). Amendments were published in 2025 and 2026; which chapters are finally approved at any date must be checked: `[UNVERIFIED]` |
| FCA *Financial Crime Guide* (FCG), ch. 3 | Examples of good and poor practice incl. alert handling | [FCG 3](https://www.handbook.fca.org.uk/handbook/FCG/3/) |
| FCA *Market Watch* newsletters (notably 79 and 86) | Surveillance failures and good practice | [MW 79](https://www.fca.org.uk/publications/newsletters/market-watch-79), [MW 86 (14 Oct 2026)](https://www.fca.org.uk/publications/newsletters/market-watch-86) |

### 2.3 United States

| Source | What it gives | Link |
|---|---|---|
| FinCEN *SAR Advisory Key Terms* (page last updated October 2026) | The key term to place in SAR field 2 and the narrative for each advisory | [fincen.gov](https://www.fincen.gov/resources/suspicious-activity-report-sar-advisory-key-terms) |
| FinCEN, *Guidance on Preparing a Complete & Sufficient SAR Narrative* (2003) | Who/what/when/where/why/how structure | [PDF](https://www.fincen.gov/system/files/shared/sar_guidance_narrative.pdf) |
| FinCEN SAR electronic filing instructions | Narrative checklist; no tabular data in narrative | [PDF](https://bsaefiling.fincen.gov/resources/FinCENSARFilingInstructions.pdf) |
| FFIEC BSA/AML Examination Manual (suspicious activity reporting section; Appendix L SAR quality guidance) | Examiner expectations on identification, alert management, decision-making, filing | [Manual](https://bsaaml.ffiec.gov/manual), [Appendix L](https://bsaaml.ffiec.gov/docs/manual/10_Appendices/13.pdf) (the site refused automated retrieval during research; content cited from prior knowledge and secondary sources is marked) |
| FinCEN and banking agencies, SAR FAQs (October 2025) | Clarifies structuring SARs, continuing-activity reviews, and that documenting a no-file decision is not a BSA requirement | [FinCEN release](https://www.fincen.gov/news/news-releases/fincen-issues-frequently-asked-questions-clarify-suspicious-activity-reporting), analyses by [Mayer Brown](https://www.mayerbrown.com/en/insights/publications/2025/11/fincen-publishes-faqs-to-reduce-certain-compliance-burdens-associated-with-sar-filings) and [Davis Polk](https://www.davispolk.com/insights/client-update/fincen-and-banking-agencies-release-updated-sar-guidance) |

Selected FinCEN key terms relevant to the typology library (Fact; all from the [key terms page](https://www.fincen.gov/resources/suspicious-activity-report-sar-advisory-key-terms) as retrieved 2026-12-06):

| Topic | Date | Key term |
|---|---|---|
| Pig-butchering virtual-currency investment scam | 2023-09-08 | `FIN-2023-PIGBUTCHERING` |
| Digital-asset investment scam centres | 2026-09-03 | `FIN-2026-SCAMCENTERS` |
| Convertible virtual currency kiosks used for scam payments | 2025-08-04 | `FIN-2025-CVCKIOSK` |
| Chinese money laundering networks used by Mexico-based TCOs | 2025-08-28 | `CMLN-2025-A003` |
| Bulk cash smuggling and repatriation | 2025-03-31 | `FIN-2025-BULKCASH` |
| Fentanyl precursor procurement (supplemental advisory) | 2024-06-20 | `FENTANYL FIN-2024-A002` |
| Fentanyl and synthetic opioids | 2019-08-21 | `FENTANYL FIN-2019-A006` |
| Elder financial exploitation | 2022-06-15 | `EFE FIN-2022-A002` |
| Money mule schemes (COVID-era imposter scams advisory) | 2020-07-07 | `COVID19 MM FIN-2020-A003` |
| Email compromise fraud | 2019-07-16 | `BEC FRAUD`, `EAC FRAUD`, `BEC DATA THEFT` |
| Deepfake media fraud | 2024-11-13 | `FIN-2024-DEEPFAKEFRAUD` |
| Financially motivated sextortion | 2025-09-08 | `FIN-2025-SEXTORTION` |
| Russian sanctions evasion | 2022-03-07 | `FIN-2022-RUSSIASANCTIONS` |
| Export-control evasion (with BIS) | 2022-06-28, 2023-05-19, 2023-11-06 | `FIN-2022-RUSSIABIS`, `FIN-2023-GLOBALEXPORT` |
| Iranian oil smuggling and shadow banking | 2025-06-06 | `IRAN-2025-A002` |
| Kleptocracy and foreign public corruption | 2022-04-14 | `CORRUPTION FIN-2022-A001` |
| Human trafficking | 2020-10-15 | `HUMAN TRAFFICKING FIN-2020-A008` |
| Human smuggling (south-west border) | 2023-01-13 | `FIN-2023-HUMANSMUGGLING` |
| Terrorist financing (Hamas; Hizballah/Iran-backed; ISIS) | 2023-10-20; 2024; 2025-04-01 | `FIN-2023-TFHAMAS`, `IRANTF-2024-A001`, `ISIS-2025-A001` |
| Charities and NPOs used for illicit activity | 2026-10-30 | `FIN2026NPO` |
| Ransomware | 2021-11-08 | `CYBER FIN-2021-A004` |
| Payroll tax evasion (construction) | 2023-08-15 | `FIN-2023-NTC1` |

Judgement: this list changes monthly (ten new entries in 2026 alone). The pack format therefore keeps *reporting key terms* in a separate, frequently-refreshed reference table (section 5.6) rather than inside individual indicators.

### 2.4 Other jurisdictions

| Source | What it gives | Link |
|---|---|---|
| FINTRAC (Canada) ML/TF indicators by sector | Indicator lists for financial entities, securities dealers, MSBs, virtual currency, real estate, and others | [Financial entities](https://fintrac-canafe.canada.ca/guidance-directives/transaction-operation/indicators-indicateurs/fin_mltf-eng), [securities dealers](https://fintrac-canafe.canada.ca/guidance-directives/transaction-operation/indicators-indicateurs/sec_mltf-eng), [virtual currency](https://fintrac-canafe.canada.ca/guidance-directives/transaction-operation/indicators-indicateurs/vc_mltf-eng) |
| AUSTRAC (Australia) indicators of suspicious activity by sector, and Financial Crime Guides | Banking, securities and derivatives indicators; guides on TBML, digital currencies, student money mules | [Banking](https://www.austrac.gov.au/industry-and-business/education-and-resources/publications-and-resources/indicators-suspicious-activity-banking-sector), [securities and derivatives](https://www.austrac.gov.au/industry-and-business/education-and-resources/publications-and-resources/indicators-suspicious-activity-securities-and-derivatives-sector), [student money mules (2024)](https://www.austrac.gov.au/sites/default/files/2024-06/2024_AUSTRAC_FCG_StudentMoneyMules.pdf), [TBML (2022)](https://www.austrac.gov.au/sites/default/files/2022-11/2022_AUSTRAC_FCG_Preventing_Trade_Based_Money_Laundering_web.pdf) |
| EBA ML/TF Risk Factors Guidelines (EBA/GL/2021/02, amended by EBA/GL/2024/01 to cover crypto-asset service providers, applying from 30 Dec 2024) | Risk factors by customer, product, geography, channel and sector | [EBA press release](https://www.eba.europa.eu/publications-and-media/press-releases/eba-issues-guidance-crypto-asset-service-providers), [amending guidelines](https://www.nbb.be/doc/cp/eng/aml/20240116_eba_gl_2024_final_report_v3_en.pdf). Expect replacement by AMLA instruments under the EU AML Regulation; see [regulatory-map.md](regulatory-map.md) |
| EU Market Abuse Regulation (596/2014), Annex I; Delegated Reg. (EU) 2016/522 Annex II (indicators of manipulative behaviour); Delegated Reg. (EU) 2016/957 (STOR arrangements) | Legal definition of indicators and practices; STOR content | [MAR](https://eur-lex.europa.eu/eli/reg/2014/596/oj), [2016/522](https://eur-lex.europa.eu/legal-content/EN/TXT/PDF/?uri=CELEX:32016R0522), [2016/957](https://eur-lex.europa.eu/eli/reg_del/2016/957/oj) |
| ESMA STOR report | Volume and mix of STORs (market manipulation 52% of notifications in 2021 and 2022) | [ESMA 2023](https://www.esma.europa.eu/sites/default/files/2023-07/ESMA74-1103241886-880_ESMA_Report_on_STORs_2023.pdf) |
| CSDR (Reg. 909/2014) settlement discipline | Fail reporting, cash penalties; Refit changes phasing in from 7 Dec 2026 to 11 Oct 2027 alongside T+1 | [ICMA overview](https://www.icmagroup.org/market-practice-and-regulatory-policy/secondary-markets/secondary-markets-regulation/csdr-settlement-discipline/), [Clearstream update](https://www.clearstream.com/clearstream-en/res-library/settlement/c26049-5580376) |
| UNODC goAML | XML schema used by many FIUs for STR submission | [goAML](https://unite.un.org/goaml/) `[UNVERIFIED]` current schema version |

### 2.5 Licensing of source text (Judgement, needs professional review)

Regulator and FATF publications are copyrighted documents, not open data. FATF states that its publications may not be reproduced or translated without prior written permission (stated in the front matter of each report, for example the [TBML indicators report](https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Trade-Based-Money-Laundering-Risk-Indicators.pdf)). UK government publications are generally under the Open Government Licence; US federal works are generally public domain. The pack format therefore stores:

- a **citation** (publisher, title, date, section or paragraph reference, URL), and
- the pack author's **own paraphrase** of the indicator,

and never a verbatim copy of indicator lists from FATF, Egmont, Wolfsberg, JMLSG or similar bodies. Counsel should confirm this approach before the first pack is published.

---

## 3. Machine-readable taxonomies: reuse assessment

Three ATT&CK-style knowledge bases now exist for financial crime and fraud. None existed in usable form three years ago; this is a material change in what can be reused rather than built.

| Taxonomy | Scope | Format | Licence | Maturity | Assessment |
|---|---|---|---|---|---|
| **AMLTRIX** (Amlyze) | Money laundering: tactics, techniques and sub-techniques, indicators, mitigations, actors, relationships. Project press material claims 250+ techniques and 2,500+ indicators ([press release](https://natlawreview.com/press-releases/new-open-source-framework-classifies-financial-crime-disrupt-money): vendor claim, not independently verified) | STIX 2.1 JSON, CSV, XLSX, ATT&CK Navigator layers ([repository](https://github.com/Amlyze/amltrix-data)) | Bespoke "AMLTRIX License", described as based on Creative Commons principles; commercial use permitted; attribution with visible hyperlink required; contributions licensed back on the same terms ([licence](https://framework.amltrix.com/license)). The repository README additionally says derivative works must keep the open licence terms, which reads as share-alike and is not obviously consistent with the licence page | Beta (`v1.0-beta.x`); single-vendor stewardship | **Reference by ID; do not bundle.** Best available AML-specific vocabulary. The bespoke licence and the share-alike ambiguity make bundling the data inside a product with a no-resale licence a legal question. Packs carry optional `external_refs` to AMLTRIX technique IDs; an optional downloader fetches the data set at deploy time under its own licence. Needs professional review |
| **MITRE Fight Fraud Framework (F3)** (Center for Threat-Informed Defense, April 2026) | Cyber-enabled financial fraud: tactics and techniques from real incidents; adds fraud-specific tactics Positioning and Monetization; F1xxx technique IDs ([CTID](https://ctid.mitre.org/fightfraud), [Help Net Security](https://www.helpnetsecurity.com/2026/04/13/mitre-fight-fraud-framework-f3/)) | Repository data; a v1.3 change log is present ([GitHub](https://github.com/center-for-threat-informed-defense/fight-fraud-framework)); STIX availability `[UNVERIFIED]` | Apache-2.0 | New but institutionally backed (contributors reported to include large banks and FS-ISAC) | **Adopt as the external vocabulary for fraud typologies.** Apache-2.0 is compatible with bundling. Monetization techniques map directly to mule and cash-out indicators |
| **Stripe FT3** (Fraud Tools, Tactics and Techniques) | Payments and platform fraud TTPs | JSON and CSV ([GitHub](https://github.com/stripe/ft3)) | MIT | Low activity (about 15 commits; copyright 2024-2025) | **Optional cross-reference.** Useful for card and merchant fraud, which is peripheral to this product. Prefer F3 where they overlap |
| Feedzai "FiFAR" | Raised in the brief as a possible framework | n/a | n/a | n/a | `[UNVERIFIED]`: research found no fraud taxonomy under this name. FiFAR appears in the academic literature as a fraud-alert-review data set rather than a taxonomy; treat as out of scope here and see [synthetic-data-and-evals.md](synthetic-data-and-evals.md) |
| DISARM | Disinformation TTPs | STIX | CC BY-SA `[UNVERIFIED]` | Mature in its field | Not relevant in content. Relevant as a *governance pattern* (community-maintained, versioned, STIX-expressed). No reuse |
| STIX 2.1 (OASIS) | Generic object and relationship model for threat intelligence | JSON | OASIS open standard | Mature | **Adopt as the interchange shape** for typology, technique and indicator *metadata* (`attack-pattern`, `indicator`, `relationship`, `external_references`). Do not use STIX patterning for the logic itself; it was designed for cyber observables and is a poor fit for aggregate behavioural analytics |

Decision (Judgement):

- The platform's **own typology IDs are primary** (`TYP-…`), because no external taxonomy covers AML, fraud, market abuse and sanctions together and because the platform must not depend on a single vendor's beta data set.
- Each typology and indicator carries `external_refs` to AMLTRIX, F3 and FT3 IDs where a mapping exists, so that firms already using those vocabularies can pivot.
- Market abuse has no ATT&CK-style taxonomy; the legal enumeration in [Delegated Regulation (EU) 2016/522 Annex II](https://eur-lex.europa.eu/legal-content/EN/TXT/PDF/?uri=CELEX:32016R0522) is the reference vocabulary.
- An export of the installed packs' metadata as a STIX 2.1 bundle and as an ATT&CK Navigator layer is planned (coverage heat map for the MLRO: "which typologies do our installed packs and our available data actually cover?").

---

## 4. Typology library

Each entry gives: definition; key indicators (paraphrased); data needed; deterministic analytics that test it; typical benign explanations that produce false positives; primary sources. The initial library has 17 typologies in six families. The analytics column names routines that the deterministic engine provides; the LLM selects and parameterises them but does not perform the arithmetic.

### 4.1 Summary table

| ID | Typology | Family | Minimum data | Pack priority |
|---|---|---|---|---|
| TYP-ML-STRUCT | Structuring and smurfing | Money laundering (placement) | Transactions, channel, jurisdiction thresholds | MVP |
| TYP-ML-RAPID | Rapid movement of funds / pass-through | ML (layering) | Transactions with timestamps and balances | MVP |
| TYP-ML-MULE | Mule accounts | ML / fraud proceeds | Transactions, KYC, onboarding and device data | MVP |
| TYP-ML-LAYER | Layering through accounts, entities and jurisdictions | ML (layering) | Transactions, entity graph, ownership | MVP |
| TYP-ML-ROUND | Round-tripping and circular flows | ML (layering/integration) | Transactions, entity graph | Beta |
| TYP-ML-TBML | Trade-based money laundering | ML | Trade documents, payments, price references | Beta |
| TYP-ML-CRYPTO | Crypto-asset laundering incl. mixers | ML | Fiat on/off-ramp transactions; blockchain analytics results | Beta |
| TYP-SAN-EVADE | Sanctions evasion | Sanctions | Screening results, payments, ownership, trade/shipping | MVP (screening-linked) |
| TYP-PF | Proliferation financing | Sanctions / PF | As sanctions plus goods descriptions, dual-use lists | v1 |
| TYP-TF | Terrorist financing | TF | Transactions, geography, NPO data, screening | Beta |
| TYP-FR-APP | Fraud incl. authorised push payment scams | Fraud | Payments, payee history, victim-profile data | MVP |
| TYP-MA-WASH | Wash trades and matched orders | Market abuse | Orders, executions, beneficial ownership | Beta |
| TYP-MA-SPOOF | Spoofing, layering and order-book manipulation (incl. marking the close) | Market abuse | Full order lifecycle, market data | Beta |
| TYP-MA-INSIDER | Insider dealing | Market abuse | Trades, news/announcement timeline, insider lists | v1 |
| TYP-SET-FRAUD | Settlement anomalies and settlement fraud | Operations / fraud | Settlement instructions, SSI history, fails | Beta |
| TYP-BC | Bribery and corruption | Predicate | PEP data, payments, procurement/third-party data | Beta |
| TYP-HT | Human trafficking and modern slavery | Predicate | Transactions, merchant categories, payroll patterns | v1 |
| TYP-TAX | Tax evasion | Predicate | Transactions, declared income/turnover, offshore links | v1 |

### 4.2 Money-laundering typologies

#### TYP-ML-STRUCT: Structuring and smurfing

- **Definition.** Splitting cash or other reportable transactions into amounts below a reporting or internal-review threshold, by one person (structuring) or by several people acting for one beneficiary (smurfing), to avoid a report or scrutiny. In the US, structuring to evade currency reporting is itself an offence ([31 U.S.C. 5324](https://www.law.cornell.edu/uscode/text/31/5324)).
- **Key indicators.** Repeated cash deposits just below a threshold within a short window; deposits at several branches or ATMs on the same day; several depositors crediting one account; sequences of money orders or drafts purchased below identification thresholds; cash deposits followed promptly by outbound transfer.
- **Data needed.** Transaction amount, currency, channel (cash/ATM/branch), branch or terminal ID, depositor identity where captured, timestamp; jurisdictional thresholds.
- **Deterministic analytics.** Rolling-window count and sum of cash credits in a band (for example 80-100% of threshold); distinct-location count per day; distinct-depositor count; ratio of just-below to just-above threshold amounts versus peer group; Benford-style digit tests as weak supporting evidence only.
- **Benign explanations.** Cash-intensive business with stable takings and daily banking; insured cash-in-transit limits; ATM deposit limits that naturally cap amounts; payroll in cash-based sectors.
- **Notes.** Thresholds are jurisdiction-specific: USD 10,000 currency transaction reports in the US; AUD 10,000 threshold transaction reports in Australia; CAD 10,000 large cash transaction reports in Canada; the UK has no cash transaction reporting threshold, so UK packs use firm-defined internal thresholds (needs professional review for each deployment). The October 2025 FinCEN FAQs clarified that transactions near the CTR threshold do not by themselves require a SAR absent knowledge or suspicion of evasion ([King & Spalding analysis](https://www.kslaw.com/insights/articles/fincen-relaxes-suspicious-activity-reporting-requirements-via-four-new-faqs)); the pack's benign-explanation test reflects this.
- **Sources.** [FINTRAC financial-entity indicators](https://fintrac-canafe.canada.ca/guidance-directives/transaction-operation/indicators-indicateurs/fin_mltf-eng); [AUSTRAC banking indicators](https://www.austrac.gov.au/industry-and-business/education-and-resources/publications-and-resources/indicators-suspicious-activity-banking-sector); [FFIEC manual](https://bsaaml.ffiec.gov/manual); [UK NRA 2025](https://www.gov.uk/government/publications/national-risk-assessment-of-money-laundering-and-terrorist-financing-2025) (cash-based laundering remains high risk).

#### TYP-ML-RAPID: Rapid movement of funds (pass-through)

- **Definition.** Funds enter an account and leave again within a short period, leaving little residual balance, with no apparent economic purpose for the account as an intermediary.
- **Key indicators.** High debit-to-credit turnover ratio with near-zero average balance; outbound within hours of inbound; inbound from many unrelated parties and outbound to few (fan-in) or the reverse (fan-out); activity inconsistent with stated account purpose; dormant account suddenly active.
- **Data needed.** Timestamped transactions with counterparties; running or end-of-day balances; account opening date and stated purpose; expected-activity profile from KYC.
- **Deterministic analytics.** Pass-through ratio (outflow matched to inflow within window, FIFO-matched); median dwell time; fan-in/fan-out degree; dormancy-then-burst detection; comparison to KYC expected turnover.
- **Benign explanations.** Client-money, escrow, payroll bureau, treasury sweep and merchant-settlement accounts; payment institutions' safeguarding flows; a customer moving house or receiving and redistributing an inheritance.
- **Sources.** [FATF cyber-enabled fraud 2023](https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Illicit-financial-flows-cyber-enabled-fraud.pdf); [FATF Professional Money Laundering](https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Professional-Money-Laundering.pdf); [FINTRAC](https://fintrac-canafe.canada.ca/guidance-directives/transaction-operation/indicators-indicateurs/fin_mltf-eng).

#### TYP-ML-MULE: Mule accounts

- **Definition.** Accounts used, knowingly or not, to receive and forward criminal proceeds (most often fraud proceeds) on behalf of others. Includes recruited mules, complicit mules, accounts opened with stolen or synthetic identities, and purchased accounts.
- **Key indicators.** Newly opened or previously low-activity account receiving multiple unrelated inbound payments; immediate onward transfer, cash withdrawal or crypto purchase; young or student account holder with turnover far above profile; several accounts sharing device, IP, address or phone; inbound payment references suggesting purchases or investments unrelated to the holder; reports from sending institutions.
- **Data needed.** Transactions; KYC (age band, occupation, expected activity); onboarding date; device and session identifiers (often held in a separate fraud system); inbound fraud-claim or recall messages; network links.
- **Deterministic analytics.** Pass-through ratio (as above) combined with account age; first-time-payer share of inbound credits; shared-attribute clustering on the entity graph; cash-out channel share; velocity versus profile.
- **Benign explanations.** Marketplace sellers and casual resale; shared household finances; students receiving and paying rent for flatmates; legitimate crypto investors. Mule holders are frequently exploited or vulnerable; the recommendation wording must not prejudge complicity.
- **Sources.** [AUSTRAC student money mules guide (2024)](https://www.austrac.gov.au/sites/default/files/2024-06/2024_AUSTRAC_FCG_StudentMoneyMules.pdf); [FATF cyber-enabled fraud 2023](https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Illicit-financial-flows-cyber-enabled-fraud.pdf) and [2026 paper](https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/cyber-enabled-fraud-paper.pdf.coredownload.inline.pdf); FinCEN key term `COVID19 MM FIN-2020-A003` ([key terms](https://www.fincen.gov/resources/suspicious-activity-report-sar-advisory-key-terms)); [UK NRA 2025](https://www.gov.uk/government/publications/national-risk-assessment-of-money-laundering-and-terrorist-financing-2025); external vocabulary: [MITRE F3](https://ctid.mitre.org/fightfraud) Monetization tactic.

#### TYP-ML-LAYER: Layering

- **Definition.** Moving funds through successive transactions, accounts, legal entities, products or jurisdictions to distance them from their origin.
- **Key indicators.** Chains of transfers between related or newly formed entities with no commercial rationale; use of shell companies with nominee directors or mass-registration addresses; payments described as loans, consultancy or investment without documentation; frequent changes of beneficial owner; routing through jurisdictions unrelated to the business; amounts decreasing slightly at each hop (fee skimming).
- **Data needed.** Transactions with originator/beneficiary detail (ISO 20022 structured parties where available); legal-entity and beneficial-ownership data; corporate registry attributes; entity-resolution output from the entity-resolution/network-analytics platform where one exists.
- **Deterministic analytics.** Path finding with amount and time tolerances (k-hop flow tracing); temporal-motif detection (chains, scatter-gather); community detection; shell-likeness score from registry attributes (age, filings, shared addresses and officers); jurisdiction-hop count.
- **Benign explanations.** Group treasury and cash pooling; fund structures; holding-company dividend chains; legitimate tax-neutral structuring.
- **Sources.** [FATF Professional Money Laundering](https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Professional-Money-Laundering.pdf); [UK NRA 2025](https://assets.publishing.service.gov.uk/media/6877be59760bf6cedaf5bd4f/National_Risk_Assessment_of_Money_Laundering_and_Terrorist_Financing_2025_FINAL.pdf); [EBA Risk Factors Guidelines](https://www.eba.europa.eu/publications-and-media/press-releases/eba-issues-guidance-crypto-asset-service-providers); external vocabulary: [AMLTRIX](https://amltrix.com/) layering tactic.

#### TYP-ML-ROUND: Round-tripping and circular flows

- **Definition.** Funds leave a party and return to it, or to a party under common control, after passing through intermediaries, often to manufacture an apparently legitimate source (foreign investment, loan, sale proceeds) or to inflate turnover.
- **Key indicators.** Cycles in the payment graph within a bounded time and amount tolerance; "loan-back" arrangements; reciprocal invoices between related parties; inbound "investment" from an offshore entity funded shortly before by the investee's own outflows.
- **Data needed.** Transactions across enough of the cycle to see both legs; ownership and control links. Cycles that leave the institution are visible only in part (section 12).
- **Deterministic analytics.** Bounded cycle detection on the temporal multigraph (length 2-6, amount within tolerance, time-ordered); common-control test on cycle members; net-flow analysis.
- **Benign explanations.** Intra-group netting; repo and securities-lending cash legs; refund and chargeback loops; treasury cash concentration.
- **Sources.** [FATF Professional Money Laundering](https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Professional-Money-Laundering.pdf); [FATF TBML Trends](https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Trade-Based-Money-Laundering-Trends-and-Developments.pdf) (carousel-type arrangements).

#### TYP-ML-TBML: Trade-based money laundering

- **Definition.** Disguising proceeds and moving value through trade transactions: over- and under-invoicing, multiple invoicing, phantom shipments, falsely described goods, and third-party settlement.
- **Key indicators (four FATF/Egmont groups).** *Structural*: entity with opaque ownership, mass-registration address, activity inconsistent with its stated line of business. *Trade activity*: trade in goods unrelated to the business, unusually complex shipping routes, sudden high-volume trade by a new entity. *Documents and commodities*: prices materially different from market, inconsistent descriptions or quantities between documents, missing or generic documentation. *Account and transaction*: payment by unrelated third parties, last-minute changes to payment instructions, funds routed through jurisdictions unrelated to the shipment.
- **Data needed.** Trade-finance records (letters of credit, collections, invoices, bills of lading), HS codes, quantities and unit prices, vessel and port data, payment messages. For open-account trade a bank normally sees only the payment.
- **Deterministic analytics.** Unit-price deviation versus reference price bands; invoice-versus-payment reconciliation; third-party payer detection; route plausibility (port sequence versus trade lane); duplicate-invoice detection by fuzzy key.
- **Benign explanations.** Transfer pricing within policy; quality or grade differences; trading houses and merchanting trade where goods never touch the trader's country; factoring arrangements.
- **Sources.** [FATF/Egmont TBML risk indicators](https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Trade-Based-Money-Laundering-Risk-Indicators.pdf); [AUSTRAC TBML guide](https://www.austrac.gov.au/sites/default/files/2022-11/2022_AUSTRAC_FCG_Preventing_Trade_Based_Money_Laundering_web.pdf); FinCEN advisory `CMLN-2025-A003` ([key terms](https://www.fincen.gov/resources/suspicious-activity-report-sar-advisory-key-terms)).

#### TYP-ML-CRYPTO: Crypto-asset laundering, mixers and chain-hopping

- **Definition.** Using virtual assets to obscure the origin of value: mixers and tumblers, privacy coins, chain-hopping through bridges and decentralised exchanges, unhosted wallets, peer-to-peer brokers, and conversion kiosks.
- **Key indicators.** Fiat deposits immediately converted and withdrawn to external wallets; many small inbound fiat payments funding crypto purchases (victim funds); exposure of counterparty addresses to mixers, darknet markets, sanctioned addresses or scam clusters; structuring below travel-rule or verification thresholds; customer knowledge inconsistent with activity (possible mule or victim); use of several VASPs in unrelated jurisdictions.
- **Data needed.** Fiat on/off-ramp transactions; VASP identity for counterparties; travel-rule data; **blockchain-analytics results supplied by a connector** (the platform does not trace chains itself).
- **Deterministic analytics.** Fiat-to-crypto pass-through ratio; exposure summaries returned by the analytics connector (direct/indirect exposure percentages by category); threshold-band counts; first-use-of-VASP detection.
- **Benign explanations.** Retail investment; self-custody preference; remittance corridors where stablecoins are cheaper; privacy preference (use of privacy tools is not unlawful in itself in most jurisdictions: needs professional review).
- **Sources.** [FATF VA red flags](https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Virtual-Assets-Red-Flag-Indicators.pdf); [FATF 2025 targeted update](https://www.fatf-gafi.org/content/dam/fatf-gafi/recommendations/2025-Targeted-Upate-VA-VASPs.pdf.coredownload.pdf); [FINTRAC virtual-currency indicators](https://fintrac-canafe.canada.ca/guidance-directives/transaction-operation/indicators-indicateurs/vc_mltf-eng); [AUSTRAC digital currencies guide](https://www.austrac.gov.au/sites/default/files/2022-04/AUSTRAC_FCG_PreventingCriminalAbuseOfDigitalCurrencies_FINAL.pdf); FinCEN `FIN-2023-PIGBUTCHERING`, `FIN-2025-CVCKIOSK`, `FIN-2026-SCAMCENTERS`; [EBA/GL/2024/01](https://www.nbb.be/doc/cp/eng/aml/20240116_eba_gl_2024_final_report_v3_en.pdf).

### 4.3 Sanctions, proliferation and terrorist financing

#### TYP-SAN-EVADE: Sanctions evasion

- **Definition.** Arrangements designed to give a designated person, sector or jurisdiction access to funds, goods or services in breach of sanctions: front and shell companies, ownership dilution just below control thresholds, transfers to family or associates around designation dates, transhipment through third countries, stripped or altered payment information, and maritime deception.
- **Key indicators.** Ownership changes shortly before or after a designation; new intermediary in a third country with trade volumes that jump after sanctions were imposed; counterparties sharing addresses or officers with designated parties; payment messages with missing or generic originator data; goods on export-control lists shipped to transhipment hubs; vessel identification gaps and ship-to-ship transfers.
- **Data needed.** Screening results and their match rationale; ownership and control data (including aggregate ownership by designated persons); payment messages; trade and shipping data; designation date timelines.
- **Deterministic analytics.** Ownership roll-up against 50%-style rules per regime; event-window analysis around designation dates; shared-attribute links to designated parties on the entity graph; corridor shift analysis (pre/post-sanction trade lane volumes).
- **Benign explanations.** Common names producing false screening matches; legitimate trade through hub jurisdictions; ownership restructuring for unrelated corporate reasons; licensed activity (general or specific licences).
- **Hard rule.** A potential sanctions match that has not been resolved by the firm's sanctions process is a *hard floor* in the rubric (section 9.4): the assistant may not recommend closure. Sanctions are strict-liability or near-strict in several regimes (needs professional review); this product advises on investigation, it does not clear sanctions hits.
- **Sources.** [FATF Complex PF and Sanctions Evasion Schemes (2025)](https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Complex-PF-Sanctions-Evasions-Schemes.pdf.coredownload.inline.pdf); FinCEN `FIN-2022-RUSSIASANCTIONS`, `FIN-2023-GLOBALEXPORT`, `IRAN-2025-A002`, `FIN-2026-A7NETWORK` ([key terms](https://www.fincen.gov/resources/suspicious-activity-report-sar-advisory-key-terms)); [UK NRA 2025](https://www.gov.uk/government/publications/national-risk-assessment-of-money-laundering-and-terrorist-financing-2025) (convergence of laundering, kleptocracy and sanctions evasion, per [Law Society of Northern Ireland summary](https://lawsoc-ni.org/news/nra-of-money-laundering-and-terrorist-financing-2025-published)); NCA red alerts on sanctions evasion typologies (restricted or public depending on alert: `[UNVERIFIED]` current list).

#### TYP-PF: Proliferation financing

- **Definition.** Providing funds or financial services for the manufacture, acquisition, transport or use of nuclear, chemical or biological weapons and their delivery systems, including dual-use goods, in breach of targeted financial sanctions (principally UN regimes on DPRK, and national regimes on Iran).
- **Key indicators.** Dual-use or controlled goods; end-user or consignee is a freight forwarder or trading company with no relevant business; customer or counterparty linked to a country of proliferation concern or its diplomatic personnel; circuitous shipment routes; payment from a third party unrelated to the trade; IT-worker revenue-generation patterns (remote freelance income routed to third-country accounts).
- **Data needed.** As sanctions evasion, plus goods descriptions and classification, end-use statements, and export-control list matching.
- **Deterministic analytics.** Goods-description matching to control lists (lexical, with human confirmation); end-user plausibility checks; the sanctions analytics above.
- **Benign explanations.** The great majority of dual-use trade is legitimate; freight forwarders are normal consignees in many lanes.
- **Sources.** [FATF Complex PF schemes (2025)](https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Complex-PF-Sanctions-Evasions-Schemes.pdf.coredownload.inline.pdf); [FATF PF topic page and 2021 guidance](https://www.fatf-gafi.org/en/topics/proliferation-financing.html); FinCEN/BIS joint notices `FIN-2022-RUSSIABIS`, `FIN-2023-GLOBALEXPORT`.

#### TYP-TF: Terrorist financing

- **Definition.** Raising, moving, storing or using funds for terrorist purposes. Amounts are often small and the funds may be of lawful origin, which is why TM rules calibrated for laundering perform poorly.
- **Key indicators.** Low-value transfers to conflict-adjacent areas with no family or business link; pooling of small donations followed by cash withdrawal near borders; crowdfunding or NPO accounts whose outflows do not match the stated charitable purpose; sudden liquidation of assets and account closure before travel; purchase patterns consistent with attack preparation (weak, context-dependent); use of informal value transfer.
- **Data needed.** Transactions with geography; NPO registration and stated purposes; screening results; travel-related merchant data where lawfully available.
- **Deterministic analytics.** Corridor analysis against a firm-maintained list of higher-risk areas; many-to-one small-donation aggregation; pre-travel liquidation pattern; link analysis to screened parties.
- **Benign explanations.** Diaspora remittances; genuine humanitarian aid (regulators repeatedly warn against de-risking NPOs); ordinary travel.
- **Handling.** TF hits are a hard floor (section 9.4). In the UK, the reporting duty arises under the [Terrorism Act 2000](https://www.legislation.gov.uk/ukpga/2000/11/contents) rather than POCA, with its own tipping-off offence; the narrative-draft graph must select the right regime (needs professional review). Bias risk is acute here: indicators must be behavioural and geographic-corridor based, never based on nationality, religion or name origin; see the fairness tests in [model-risk-governance.md](model-risk-governance.md).
- **Sources.** [FATF TF risks update (2025)](https://www.fatf-gafi.org/content/dam/fatf-gafi/publications/Comprehensive-Update-on-Terrorist-Financing-Risks-2025.pdf.coredownload.inline.pdf); FinCEN `FIN-2023-TFHAMAS`, `IRANTF-2024-A001`, `ISIS-2025-A001`, `FIN2026NPO`; FINTRAC terrorist activity financing operational alert (2022, per [secondary summary](https://complyadvantage.com/insights/fintrac-publishes-new-operational-alert-to-help-businesses-identify-terrorist-activity-financing-indicators/)); [UK NRA 2025](https://www.gov.uk/government/publications/national-risk-assessment-of-money-laundering-and-terrorist-financing-2025).

### 4.4 Fraud

#### TYP-FR-APP: Fraud, including authorised push payment (APP) scams

- **Definition.** The customer is deceived into authorising a payment to an account controlled by a criminal (purchase, investment, romance, impersonation, invoice-redirection scams), or the account is taken over. The same alert may concern a *victim* (sending side) or a *mule* (receiving side); the pack distinguishes the two because the appropriate recommendation differs.
- **Key indicators (victim side).** First payment to a new payee of unusually high value; payment out of character for age band and history; multiple escalating payments to the same new payee; liquidation of savings followed by transfers to a crypto exchange; customer coached responses recorded in contact notes; payment shortly after a remote-access session.
- **Key indicators (receiving side).** As TYP-ML-MULE.
- **Data needed.** Payment history and payee creation events; customer profile; contact-centre notes and scam-warning interactions (free text: goes through the PII vault); device and session telemetry; confirmation-of-payee outcomes where available.
- **Deterministic analytics.** New-payee high-value detection versus customer baseline; escalation pattern; savings-drawdown-to-exchange sequence; payee-account risk signals supplied by a connector.
- **Benign explanations.** House purchase, car purchase, tax payments, genuine investment, gifts to family.
- **Notes.** In the UK, fraud is identified as the largest predicate offence ([Ropes & Gray on the NRA 2025](https://www.ropesgray.com/en/insights/viewpoints/102kzrv/uk-and-eu-money-laundering-risk-assessments-2025-key-findings-for-asset-managers)); PSPs are subject to a mandatory APP reimbursement regime (see [regulatory-map.md](regulatory-map.md)). Victim-facing communication is outside the product: it produces no customer-facing output.
- **Sources.** [FATF cyber-enabled fraud (2023](https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Illicit-financial-flows-cyber-enabled-fraud.pdf), [2026)](https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/cyber-enabled-fraud-paper.pdf.coredownload.inline.pdf); FinCEN `EFE FIN-2022-A002`, `FIN-2023-PIGBUTCHERING`, `BEC FRAUD`, `FIN-2024-DEEPFAKEFRAUD`, `FIN-2025-SEXTORTION`; [MITRE F3](https://github.com/center-for-threat-informed-defense/fight-fraud-framework); [Stripe FT3](https://github.com/stripe/ft3).

### 4.5 Market abuse and settlement

Detail on data handling for these typologies is in section 11.

#### TYP-MA-WASH: Wash trades and improper matched orders

- **Definition.** Arrangements to buy and sell with no change in beneficial interest or market risk (wash trades), or orders entered at about the same time, price and quantity by colluding parties (improper matched orders), giving a false impression of activity or price. Listed as practices in [Delegated Regulation (EU) 2016/522, Annex II](https://eur-lex.europa.eu/legal-content/EN/TXT/PDF/?uri=CELEX:32016R0522) under indicators in [MAR Annex I](https://eur-lex.europa.eu/eli/reg/2014/596/oj). Wash trading is also a laundering vector ("money laundering through markets": transferring value between accounts via deliberately loss-making trades).
- **Key indicators.** Buy and sell executions in the same instrument where both sides resolve to the same beneficial owner or connected parties; near-simultaneous opposite orders at the same price and size; repeated offsetting trades with no net position change; in illiquid instruments, one account systematically losing to another.
- **Data needed.** Executions with both sides' account or client identifiers (available on-venue only to the venue; a broker sees its own clients); order timestamps; beneficial-ownership links.
- **Deterministic analytics.** Self-match detection on resolved beneficial owner; pairwise counterparty concentration and P&L transfer; time/price/size proximity matching; net-position-change test.
- **Benign explanations.** Different desks or algorithms of the same firm trading independently (venues offer self-match prevention precisely because this happens); market-making inventory management; portfolio rebalancing between funds with different beneficial owners under the same manager; cross trades executed under policy.
- **Sources.** [MAR](https://eur-lex.europa.eu/eli/reg/2014/596/oj); [2016/522](https://eur-lex.europa.eu/legal-content/EN/TXT/PDF/?uri=CELEX:32016R0522); [FCA Market Watch 79](https://www.fca.org.uk/publications/newsletters/market-watch-79); [AUSTRAC securities indicators](https://www.austrac.gov.au/industry-and-business/education-and-resources/publications-and-resources/indicators-suspicious-activity-securities-and-derivatives-sector); [FINTRAC securities dealers](https://fintrac-canafe.canada.ca/guidance-directives/transaction-operation/indicators-indicateurs/sec_mltf-eng).

#### TYP-MA-SPOOF: Spoofing, layering and related order-book manipulation

- **Definition.** Entering orders without intention to execute, to mislead other participants about supply or demand, then trading on the opposite side and cancelling (spoofing; with multiple price levels, layering). Related practices: quote stuffing, momentum ignition, marking the close (trading at the close to move the reference price), and abusive squeezes.
- **Key indicators.** Large orders on one side cancelled shortly after a smaller execution on the other; high cancel or amend ratios concentrated around the trader's own executions; orders repeatedly placed away from touch and withdrawn as price approaches; disproportionate share of closing-auction volume with price impact, particularly on valuation or expiry dates.
- **Data needed.** Full order lifecycle (new, amend, cancel, fill) with exchange timestamps; order-book context (best bid/offer at minimum; depth is better); instrument reference data; closing prices.
- **Deterministic analytics.** Order-to-trade and cancel ratios versus peer and own baseline; opposite-side sequence detection within a time window; order size relative to displayed depth; close-window participation and price-impact measures; date-conditioned tests (month-end, index rebalance, option expiry).
- **Benign explanations.** Market making and hedging produce high cancel ratios legitimately; algorithmic execution strategies amend frequently; closing-auction participation is normal for index funds.
- **Sources.** [2016/522 Annex II](https://eur-lex.europa.eu/legal-content/EN/TXT/PDF/?uri=CELEX:32016R0522) (which also defines "order to trade" to include modifications and cancellations); [ESMA STOR report](https://www.esma.europa.eu/sites/default/files/2023-07/ESMA74-1103241886-880_ESMA_Report_on_STORs_2023.pdf); [FCA Market Watch 86](https://www.fca.org.uk/publications/newsletters/market-watch-86).

#### TYP-MA-INSIDER: Insider dealing

- **Definition.** Dealing, or recommending or inducing another to deal, on the basis of inside information; and unlawful disclosure of it ([MAR Arts. 8, 10, 14](https://eur-lex.europa.eu/eli/reg/2014/596/oj)).
- **Key indicators.** Profitable or loss-avoiding trading shortly before a price-sensitive announcement; first-ever trade in the instrument, or unusual size or use of margin; account opened or funded shortly before; client connected to the issuer or to an adviser on a transaction; trading in related derivatives.
- **Data needed.** Trades; a timeline of price-sensitive events (regulatory news, corporate actions) with price reactions; client employment and connection data from KYC; insider lists and restricted lists (highly sensitive; access gated by ethical-wall policy).
- **Deterministic analytics.** Event-window analysis (trade in the look-back window before an event with post-event abnormal return above a volatility-scaled threshold); novelty test (first trade in instrument or sector); size versus history.
- **Benign explanations.** Trading on published research or rumours already in the press; momentum strategies; coincidence in heavily traded names.
- **Calibration warning (Fact).** The FCA found firms applying a flat price-move threshold for insider-dealing alerts regardless of whether a stock was small or large cap, and procedures that told analysts not to escalate without a clear client-issuer link even where other aggravating factors existed ([Market Watch 86](https://www.fca.org.uk/publications/newsletters/market-watch-86)). The pack therefore uses volatility-scaled thresholds, and the rubric forbids treating "no known link" as sufficient grounds for closure.
- **Sources.** [MAR](https://eur-lex.europa.eu/eli/reg/2014/596/oj); [Market Watch 86](https://www.fca.org.uk/publications/newsletters/market-watch-86).

#### TYP-SET-FRAUD: Settlement anomalies and settlement fraud

- **Definition.** Use of the settlement process to misappropriate assets or move value: fraudulent changes to standing settlement instructions (SSIs), free-of-payment (FOP) deliveries to unrelated parties, deliberate or patterned settlement fails, and off-market transfers that shift value between accounts.
- **Key indicators.** SSI change shortly before a large settlement, especially requested by email or outside normal channels; FOP delivery to a third party with no matching trade or documented reason; repeated fails concentrated on one counterparty or instrument; cancel-and-rebook patterns that change settlement destination; cash and securities legs going to different beneficiaries.
- **Data needed.** Settlement instructions and status history; SSI master data with change audit (who, when, channel); trade-to-settlement linkage; custody movements.
- **Deterministic analytics.** SSI-change-to-settlement interval; FOP-without-trade reconciliation; fail rate by counterparty versus baseline; beneficiary mismatch between legs.
- **Benign explanations.** Collateral movements, securities lending, portfolio transfers between custodians and corporate actions are all legitimately FOP; fails are common in illiquid instruments and around corporate actions.
- **Sources.** [CSDR settlement discipline (ICMA)](https://www.icmagroup.org/market-practice-and-regulatory-policy/secondary-markets/secondary-markets-regulation/csdr-settlement-discipline/); [AUSTRAC securities indicators](https://www.austrac.gov.au/industry-and-business/education-and-resources/publications-and-resources/indicators-suspicious-activity-securities-and-derivatives-sector) (transfers between unrelated accounts without rationale). Judgement: public regulator indicator lists specific to SSI fraud are thin; this typology rests more on industry practice than on a canonical indicator document, and firm-internal sources should be registered.

### 4.6 Predicate-offence typologies

#### TYP-BC: Bribery and corruption

- **Definition.** Laundering of bribes and of proceeds of embezzlement or abuse of office, typically through PEPs, family members, close associates, intermediaries and corporate vehicles.
- **Key indicators.** PEP or associate wealth or transactions inconsistent with known legitimate income; payments from government contractors to PEP-linked entities; consultancy or "success fee" payments to intermediaries in third countries; use of legal-professional or TCSP client accounts; high-value asset purchases via companies; public-procurement winners paying unrelated offshore entities.
- **Data needed.** PEP screening and relationship data; source-of-wealth documentation; payments; adverse media; procurement information where available.
- **Deterministic analytics.** Wealth-versus-declared-income comparison; link analysis between contractors and PEP-connected parties; timing relative to contract awards.
- **Benign explanations.** PEP status alone is not suspicious; legitimately wealthy PEPs; ordinary commercial agents.
- **Sources.** [Egmont corruption indicators (2019 public summary)](https://egmontgroup.org/wp-content/uploads/2021/09/2019_Public_Summary_FIU_Tools_and_Practices_for_Investigating_Laundering_of_the_Proceeds_of_Corruption.pdf); FinCEN `CORRUPTION FIN-2022-A001`; [EBA Risk Factors Guidelines](https://www.eba.europa.eu/publications-and-media/press-releases/eba-issues-guidance-crypto-asset-service-providers).

#### TYP-HT: Human trafficking and modern slavery

- **Definition.** Proceeds and operational payments of trafficking for sexual exploitation, forced labour and other exploitation.
- **Key indicators.** One person controlling several accounts or receiving wages of several unrelated people; wages paid in and immediately withdrawn or forwarded; frequent low-value spend on online classified adverts, budget accommodation and travel for multiple people; several individuals sharing one address and phone; payments to labour brokers in source countries; cash-intensive premises with implausible turnover.
- **Data needed.** Transactions with merchant categories; payroll inflow patterns; shared KYC attributes; contact notes.
- **Deterministic analytics.** Shared-attribute clustering; wage-in/cash-out pattern; merchant-category basket matching; multi-traveller booking patterns.
- **Benign explanations.** Shared houses of students or seasonal workers; family remittance pooling; employers legitimately booking travel for staff.
- **Handling.** Possible victims appear in the data as account holders. Wording templates distinguish controller from possible victim, and recommendations route to the firm's vulnerable-customer process as well as the MLRO.
- **Sources.** [FATF/APG Financial Flows from Human Trafficking](https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Human-Trafficking-2018.pdf); FinCEN `HUMAN TRAFFICKING FIN-2020-A008`, `FIN-2026-HTWORLDCUP`; UK NRA 2025.

#### TYP-TAX: Tax evasion

- **Definition.** Concealing income, gains or assets from a tax authority, and laundering the resulting proceeds; includes facilitation by third parties.
- **Key indicators.** Business receipts into personal accounts; turnover materially above declared size or VAT-registration status; unexplained offshore structures and accounts in secrecy jurisdictions; cash-heavy activity with no payroll or tax payments; payroll-fraud patterns (shell subcontractors cashing cheques); round-sum "loans" from offshore entities controlled by the borrower.
- **Data needed.** Transactions; declared income or turnover from KYC; tax-residency and CRS/FATCA classifications; evidence of tax payments.
- **Deterministic analytics.** Turnover versus declared activity; absence-of-expected-payments test (no tax or payroll debits over a period); offshore loan-back detection (shares logic with TYP-ML-ROUND).
- **Benign explanations.** Sole traders legitimately using personal accounts in some jurisdictions; tax paid from another bank; start-ups below registration thresholds.
- **Notes.** Whether foreign tax evasion is a predicate offence, and corporate failure-to-prevent offences, vary by jurisdiction (needs professional review).
- **Sources.** FinCEN `FIN-2023-NTC1` (payroll tax evasion); [FINTRAC](https://fintrac-canafe.canada.ca/guidance-directives/transaction-operation/indicators-indicateurs/fin_mltf-eng); NCA glossary codes for tax-related SARs (verify current codes in the SAR Portal).

---

## 5. Indicator pack specification

### 5.1 Concepts

| Concept | Meaning |
|---|---|
| **Typology** | A named pattern of criminal behaviour (section 4). Has an ID, description, sources and external references. |
| **Indicator** | One observable, testable condition that makes a typology more or less plausible. Defined declaratively; evaluated deterministically. Can be *aggravating* or *mitigating*. |
| **Indicator hit** | The stored result of evaluating one indicator against one subject and time window: outcome (`fired`, `not_fired`, `not_evaluable`), computed values, and the evidence IDs that support it. |
| **Indicator pack** | A versioned, signed bundle of indicators for one typology family, with tests, fixtures, documentation and approval metadata. The unit of review, release and rollback. |
| **Profile** | A firm's selection of packs plus its parameter overrides for a business line or jurisdiction. |

Design requirements (Judgement):

1. **Readable by a non-engineer.** YAML with plain-language `plain_english` and `rationale` fields is the reviewed artefact. A rendered HTML/PDF "pack review sheet" is generated for sign-off.
2. **Safe to evaluate.** Logic is a single read-only `SELECT` over canonical views, or a call to a named routine in the analytics catalogue. No arbitrary code, no user-defined functions, no filesystem or network functions. Statements are parsed to an AST and rejected unless they consist only of allow-listed node types, tables and functions (see the query-validator design in [plugin-framework.md](plugin-framework.md)).
3. **Source-cited.** No indicator can be released without at least one source reference.
4. **Testable.** Each indicator ships with positive, negative and boundary fixtures. CI fails the pack if any test fails.
5. **Explicit about what it needs.** Declares required canonical fields; if the deployment's semantic mapping does not provide them the indicator returns `not_evaluable`, which is surfaced to the analyst and never silently treated as "not fired".
6. **Parameterised with visible defaults.** Thresholds are named parameters with per-jurisdiction defaults, bounds and the reason for the default.
7. **Honest about weakness.** Declares strength, known benign explanations, and the fields that carry bias risk.

### 5.2 Pack layout

```text
packs/
  aml-core/
    pack.yaml                 # pack metadata, version, owners, approvals, changelog
    typologies/
      TYP-ML-STRUCT.yaml
      TYP-ML-RAPID.yaml
    indicators/
      IND-STRUCT-001.yaml
      IND-RAPID-001.yaml
    fixtures/
      IND-STRUCT-001/
        positive_basic.parquet
        negative_cash_business.parquet
        boundary_at_threshold.parquet
    reference/
      thresholds.yaml         # jurisdictional reference values with sources
      reporting_codes.yaml    # FinCEN key terms, NCA glossary codes (refreshed separately)
    docs/
      review-sheet.md         # generated; the document SMEs sign
    SIGNATURE                 # detached signature over the pack digest
```

### 5.3 Indicator fields

| Field | Required | Description |
|---|---|---|
| `id` | yes | Stable identifier, `IND-<FAMILY>-<NNN>`. Never reused. |
| `version` | yes | Semantic version of this indicator. Any logic or default change bumps it. |
| `title` | yes | Short name. |
| `plain_english` | yes | One or two sentences a compliance reviewer can verify against the logic. |
| `polarity` | yes | `aggravating` or `mitigating`. |
| `typologies` | yes | Typology IDs this indicator supports. |
| `sources` | yes | List of citations: publisher, title, date, locator (section/paragraph/page), URL, and `paraphrased: true`. |
| `external_refs` | no | IDs in AMLTRIX, MITRE F3, FT3, MAR Annex II practice labels. |
| `jurisdictions` | yes | Where it applies (`*`, or ISO country codes / regime tags such as `US-BSA`, `UK-POCA`, `EU-MAR`). |
| `subject_type` | yes | What it is evaluated against: `account`, `party`, `party_cluster`, `order_book_participant`, `settlement_account`. |
| `requires` | yes | Canonical entities and fields needed, each marked `mandatory` or `optional`. |
| `parameters` | yes | Named parameters: type, unit, default, per-jurisdiction defaults, allowed range, and `default_rationale` with a source where one exists. |
| `window` | yes | Evaluation window semantics (look-back from alert date, rolling, event-anchored). |
| `logic` | yes | `kind: sql` with a canonical-model `SELECT`, or `kind: routine` naming a catalogue routine and its arguments. |
| `output` | yes | The columns returned, which are the *facts* of the hit (counts, sums, ratios, IDs of contributing records). |
| `evidence` | yes | How contributing rows are captured into the evidence ledger (which keys, row cap, summary statistics). |
| `strength` | yes | Ordinal: `weak`, `moderate`, `strong`, with `strength_rationale`. See 5.5. |
| `corroboration_class` | yes | Category used to avoid double counting (for example `velocity`, `threshold_avoidance`, `network`, `profile_mismatch`, `geography`, `documentary`). |
| `benign_explanations` | yes | Known innocent explanations, each with a `check` describing data that would support it (and, where possible, a linked mitigating indicator). |
| `bias_notes` | yes | Fields with proxy-discrimination risk and how the indicator avoids them. |
| `tests` | yes | Fixture-based test cases with expected outcome and expected output values. |
| `owner`, `approver` | yes | Roles (not personal names in public packs) and approval record reference. |
| `status` | yes | `draft`, `approved`, `deprecated`, `withdrawn`. |
| `changelog` | yes | Dated entries with reason for change. |

### 5.4 The logic language

Decision (Judgement): **SQL on the canonical model, executed in DuckDB, restricted by an allow-listing parser**, plus a small catalogue of named routines for things SQL does badly.

| Option considered | Verdict |
|---|---|
| Free-form Python per indicator | Rejected. Unreviewable by SMEs, unsafe, not replayable without pinning environments. |
| A bespoke expression DSL | Rejected for MVP. Cost of building and teaching a new language; SQL is already read by many financial-crime analysts and TM tuners. |
| Sigma-style YAML detection rules (from cyber) | Considered. Good for single-event matching; weak for windowed aggregates, which are most AML indicators. |
| STIX patterning | Rejected (see section 3). |
| **Read-only SQL over canonical views** | **Chosen.** Deterministic, replayable, widely understood, parseable for safety (for example with [sqlglot](https://github.com/tobymao/sqlglot), MIT), and portable to the connector push-down path later. |
| **Named routines** (`graph.bounded_cycles`, `flow.passthrough_match`, `orders.opposite_side_sequences`, `stats.mad_zscore`) | **Chosen as complement.** Implemented and unit-tested in the platform; versioned; indicators call them with declared arguments only. |

Rules for `kind: sql`:

- Exactly one `SELECT` (CTEs allowed). No DDL, DML, `COPY`, `ATTACH`, `INSTALL`, `PRAGMA`, table functions that read files or URLs, or non-allow-listed scalar functions.
- May reference only canonical views scoped by the engine to the investigation's subject set and time window (the engine injects scoping; the indicator cannot widen it).
- Parameters are bound, never string-interpolated.
- Must return exactly one row per subject, with the declared `output` columns plus `fired` (boolean).
- A second optional query, `contributing_rows`, returns the primary keys of records that caused the hit, capped by `evidence.row_cap`.
- Execution has a time and memory budget; exceeding it yields `not_evaluable` with reason `budget_exceeded`.

### 5.5 Strength, weighting and why there is no numeric risk score

Judgement: the platform does **not** sum indicator weights into a single score that drives the recommendation.

- Regulator sources present indicators as unweighted prompts for review. Any numeric weights would be the authors' invention, would look more scientific than they are, and would have to be validated as a quantitative model in their own right.
- A score invites threshold thinking ("below 40, close"), which is the automation-bias failure the product is designed to avoid.

Instead:

- Each indicator has an ordinal **strength** with a written rationale: `weak` (common in legitimate activity; meaningful only in combination), `moderate` (uncommon in the legitimate population for this subject type), `strong` (rarely has an innocent explanation once the listed benign checks fail).
- Indicators carry a **corroboration class**. The rubric counts *independent classes*, not raw hits, so that five velocity variants do not masquerade as five pieces of evidence.
- Mitigating indicators are first-class and are evaluated on every alert.
- Firms that want a score for queue ordering can compute one in their own profile, labelled as a prioritisation aid; it is excluded from the recommendation logic by design.

### 5.6 Reference tables kept outside indicators

| Table | Content | Refresh |
|---|---|---|
| `thresholds.yaml` | Jurisdictional reporting thresholds and firm internal thresholds, each with source and effective dates | On regulatory change; firm-approved |
| `reporting_codes.yaml` | FinCEN SAR key terms (from the [key terms page](https://www.fincen.gov/resources/suspicious-activity-report-sar-advisory-key-terms)); NCA glossary codes (from the SAR Portal); other FIU code lists | Monthly check; the page changed ten times in 2026 |
| `high_risk_geographies.yaml` | Firm-owned list (FATF lists, national lists, firm risk assessment). The project ships an empty template and a loader for the FATF public statements; it does not ship its own country ratings | Firm-owned |
| `reference_prices` | Not shipped; supplied by a connector for TBML analytics | Deployment-specific |

Mapping from typology to reporting code is advisory: the narrative draft *suggests* candidate key terms or glossary codes with the reason, and the human selects.

### 5.7 Hit record (what is written to the evidence ledger)

```yaml
# Illustrative shape of one stored indicator hit (evidence item of kind "indicator_hit")
evidence_id: EV-01JF3K8Q2M-0042
kind: indicator_hit
indicator: { id: IND-RAPID-001, version: 1.2.0, pack: aml-core@2.4.1, pack_digest: "sha256:…" }
subject: { type: account, token: ACCT_A }
window: { from: 2026-08-01, to: 2026-10-31 }
parameters_effective: { window_hours: 48, min_passthrough_ratio: 0.9, min_inflow_total: 5000, currency: GBP }
outcome: fired            # fired | not_fired | not_evaluable
facts:
  inflow_total: 48210.00
  matched_outflow_total: 46975.50
  passthrough_ratio: 0.974
  median_dwell_hours: 3.4
  distinct_inbound_counterparties: 17
  distinct_outbound_counterparties: 2
contributing_evidence: [EV-01JF3K8Q2M-0017, EV-01JF3K8Q2M-0018]   # result-set handles
benign_checks:
  - { id: client_money_account, result: not_supported, basis: "account.product_type = personal_current" }
  - { id: payroll_bureau, result: not_supported, basis: "no party.business_activity recorded" }
engine: { name: duckdb, version: "x.y.z", routine_catalogue: "1.3.0" }
computed_at: 2026-12-06T10:14:22Z
content_hash: "sha256:…"
```

Everything the LLM later says about this indicator must be traceable to this record.

---

## 6. Illustrative indicator definitions (YAML)

These three examples are illustrative of the format. Parameter defaults are placeholders that a deploying firm must calibrate and approve; they are not recommendations for production thresholds.

### 6.1 Structuring below a reporting threshold

```yaml
id: IND-STRUCT-001
version: 1.0.0
status: draft
title: Repeated cash credits just below a reporting or review threshold
plain_english: >
  Within a rolling period, the account received several cash credits that each fall just under the
  applicable threshold and that together exceed it, across one or more locations.
polarity: aggravating
typologies: [TYP-ML-STRUCT]
corroboration_class: threshold_avoidance
strength: moderate
strength_rationale: >
  Clustering just below a threshold is uncommon in the general population but is normal for some
  cash-intensive businesses and where channel limits cap deposit size; it becomes strong only when
  the benign checks below are not supported.

sources:
  - publisher: FINTRAC
    title: "Money laundering and terrorist financing indicators - Financial entities"
    locator: "Indicators related to transactions structured below the reporting or identification requirements"
    url: https://fintrac-canafe.canada.ca/guidance-directives/transaction-operation/indicators-indicateurs/fin_mltf-eng
    paraphrased: true
  - publisher: AUSTRAC
    title: "Indicators of suspicious activity for the banking sector"
    url: https://www.austrac.gov.au/industry-and-business/education-and-resources/publications-and-resources/indicators-suspicious-activity-banking-sector
    paraphrased: true
  - publisher: US Congress
    title: "31 U.S.C. 5324 - Structuring transactions to evade reporting requirement prohibited"
    url: https://www.law.cornell.edu/uscode/text/31/5324
    paraphrased: true
external_refs:
  - { scheme: AMLTRIX, id: "<to be mapped>", note: "structuring technique" }

jurisdictions: ["*"]
subject_type: account

requires:
  - { entity: transaction, fields: [account_id, booked_at, amount, currency, direction, channel], need: mandatory }
  - { entity: transaction, fields: [location_id, depositor_party_id], need: optional }
  - { entity: account, fields: [product_type, holder_party_id], need: mandatory }
  - { entity: party, fields: [business_activity_code, cash_intensive_flag], need: optional }

parameters:
  threshold_amount:
    type: money
    default: null                      # must come from reference/thresholds.yaml for the jurisdiction
    by_jurisdiction:
      US: { value: 10000, currency: USD, source: "Currency Transaction Report threshold, 31 CFR 1010.311" }
      AU: { value: 10000, currency: AUD, source: "AUSTRAC threshold transaction report" }
      CA: { value: 10000, currency: CAD, source: "FINTRAC large cash transaction report" }
      GB: { value: null, note: "No statutory cash reporting threshold; firm must set an internal review threshold" }
    default_rationale: "Statutory reporting threshold where one exists; otherwise firm-defined."
  band_lower_pct: { type: percent, default: 80, range: [50, 99], default_rationale: "Placeholder; calibrate on firm data." }
  window_days:    { type: integer, default: 7,  range: [1, 30] }
  min_count:      { type: integer, default: 3,  range: [2, 20] }

window: { kind: rolling, lookback_from: alert_date, lookback_days: 90 }

logic:
  kind: sql
  query: |
    WITH cash_in AS (
      SELECT account_id, booked_at, amount, location_id, depositor_party_id
      FROM   transaction
      WHERE  direction = 'credit'
        AND  channel IN ('cash_branch', 'cash_atm', 'cash_cdm')
        AND  amount >= :threshold_amount * :band_lower_pct / 100.0
        AND  amount <  :threshold_amount
    ),
    windows AS (
      SELECT account_id,
             booked_at,
             COUNT(*)                         OVER w AS n_in_window,
             SUM(amount)                      OVER w AS sum_in_window,
             COUNT(DISTINCT location_id)      OVER w AS locations_in_window
      FROM   cash_in
      WINDOW w AS (PARTITION BY account_id ORDER BY booked_at
                   RANGE BETWEEN INTERVAL (:window_days) DAY PRECEDING AND CURRENT ROW)
    )
    SELECT account_id,
           MAX(n_in_window)         AS max_count_in_window,
           MAX(sum_in_window)       AS max_sum_in_window,
           MAX(locations_in_window) AS max_locations_in_window,
           MAX(n_in_window) >= :min_count
             AND MAX(sum_in_window) > :threshold_amount AS fired
    FROM   windows
    GROUP  BY account_id
  contributing_rows: |
    SELECT transaction_id FROM transaction
    WHERE  direction = 'credit'
      AND  channel IN ('cash_branch', 'cash_atm', 'cash_cdm')
      AND  amount >= :threshold_amount * :band_lower_pct / 100.0
      AND  amount <  :threshold_amount

output:
  - { name: max_count_in_window,     type: integer }
  - { name: max_sum_in_window,       type: money }
  - { name: max_locations_in_window, type: integer }
evidence: { row_cap: 500, summarise: [amount, booked_at, location_id] }

benign_explanations:
  - id: cash_intensive_business
    text: "Customer is a known cash-intensive business whose daily takings fall naturally in this band."
    check: "party.cash_intensive_flag is true or business_activity_code is in the firm's cash-intensive list, AND deposit pattern is stable over the prior 12 months."
    mitigating_indicator: IND-STRUCT-M01
  - id: channel_limit
    text: "Deposit channel imposes a per-deposit limit just under the threshold."
    check: "Firm reference data shows a channel limit within the band for the channels used."
  - id: no_evasion_intent_us
    text: "In the US, proximity to the CTR threshold alone does not require a SAR absent knowledge or suspicion of evasion."
    check: "Analyst judgement; see FinCEN SAR FAQs of October 2025."

bias_notes: >
  Uses no personal characteristics. Business-activity codes can correlate with ethnicity of ownership
  in some markets; the benign check is applied symmetrically and outcome rates by activity code are
  monitored in the fairness suite.

tests:
  - name: positive_basic
    fixture: fixtures/IND-STRUCT-001/positive_basic.parquet
    params: { threshold_amount: 10000, band_lower_pct: 80, window_days: 7, min_count: 3 }
    expect: { fired: true, max_count_in_window: 4, max_sum_in_window: 37400.00 }
  - name: negative_single_deposit
    fixture: fixtures/IND-STRUCT-001/negative_single.parquet
    expect: { fired: false }
  - name: boundary_exactly_at_threshold_is_excluded
    fixture: fixtures/IND-STRUCT-001/boundary_at_threshold.parquet
    expect: { fired: false }
  - name: not_evaluable_without_channel
    fixture: fixtures/IND-STRUCT-001/missing_channel.parquet
    expect: { outcome: not_evaluable, reason: "transaction.channel unmapped" }

owner: "Financial Crime Typologies Lead (role)"
approver: "MLRO delegate (role)"
changelog:
  - { version: 1.0.0, date: 2026-12-06, change: "Initial draft.", reason: "MVP pack." }
```

### 6.2 Rapid in-and-out (pass-through / mule behaviour)

```yaml
id: IND-RAPID-001
version: 1.2.0
status: draft
title: Pass-through account - inbound funds forwarded within a short period
plain_english: >
  Most of the money that came into the account in the period left again within a short time, the
  account kept very little, and the money came from many senders and went to few recipients.
polarity: aggravating
typologies: [TYP-ML-RAPID, TYP-ML-MULE, TYP-FR-APP]
corroboration_class: velocity
strength: moderate
strength_rationale: >
  Strongly associated with mule and layering accounts in FIU case material, but also the normal
  signature of client-money, payroll, merchant-settlement and treasury accounts.

sources:
  - publisher: FATF / Interpol / Egmont Group
    title: "Illicit Financial Flows from Cyber-Enabled Fraud"
    date: 2023-11
    locator: "Sections on money mule networks and rapid movement of proceeds; risk indicators annex"
    url: https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Illicit-financial-flows-cyber-enabled-fraud.pdf
    paraphrased: true
  - publisher: AUSTRAC
    title: "Combating the exploitation of international students as money mules - Financial Crime Guide"
    date: 2024-06
    url: https://www.austrac.gov.au/sites/default/files/2024-06/2024_AUSTRAC_FCG_StudentMoneyMules.pdf
    paraphrased: true
  - publisher: FATF
    title: "Professional Money Laundering"
    date: 2018-07
    url: https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Professional-Money-Laundering.pdf
    paraphrased: true
external_refs:
  - { scheme: MITRE-F3, id: "<to be mapped>", note: "Monetization tactic - mule account cash-out" }

jurisdictions: ["*"]
subject_type: account

requires:
  - { entity: transaction, fields: [account_id, booked_at, amount, currency, direction, counterparty_ref], need: mandatory }
  - { entity: account, fields: [opened_on, product_type, stated_purpose], need: mandatory }
  - { entity: account_balance, fields: [account_id, as_of, balance], need: optional }

parameters:
  window_hours:          { type: integer, default: 48,  range: [1, 240], default_rationale: "Placeholder; calibrate." }
  min_passthrough_ratio: { type: ratio,   default: 0.90, range: [0.5, 1.0] }
  min_inflow_total:
    type: money
    default: null
    by_jurisdiction:
      GB: { value: 5000, currency: GBP, source: "Illustrative firm-defined materiality floor" }
      US: { value: 5000, currency: USD, source: "Illustrative; note bank SAR threshold in 31 CFR 1020.320" }
  min_inbound_counterparties: { type: integer, default: 3, range: [1, 50] }

window: { kind: rolling, lookback_from: alert_date, lookback_days: 90 }

logic:
  kind: routine
  routine: flow.passthrough_match@1
  description: >
    Matches each outbound amount to earlier inbound amounts on a first-in-first-out basis and reports
    the share of inbound value that left within window_hours, the median time funds stayed, and the
    number of distinct inbound and outbound counterparties.
  args:
    transactions: transaction
    match_window_hours: :window_hours
  fired_when: >
    inflow_total >= :min_inflow_total
    AND passthrough_ratio >= :min_passthrough_ratio
    AND distinct_inbound_counterparties >= :min_inbound_counterparties

output:
  - { name: inflow_total, type: money }
  - { name: matched_outflow_total, type: money }
  - { name: passthrough_ratio, type: ratio }
  - { name: median_dwell_hours, type: decimal }
  - { name: distinct_inbound_counterparties, type: integer }
  - { name: distinct_outbound_counterparties, type: integer }
evidence: { row_cap: 1000, summarise: [amount, booked_at, counterparty_ref] }

benign_explanations:
  - id: client_money_account
    text: "Account is a client-money, escrow, safeguarding or merchant-settlement account."
    check: "account.product_type or stated_purpose in the firm's intermediary-account list."
  - id: payroll_bureau
    text: "Holder is a payroll or payment bureau; fan-out to many payees on regular dates."
    check: "Regular calendar pattern; outbound counterparties stable month to month."
  - id: life_event
    text: "One-off event such as property sale, inheritance or redress payment being redistributed."
    check: "Single large inbound with documentary support in KYC notes; no repetition in history."
  - id: own_account_transfer
    text: "Outbound is to the holder's own account elsewhere."
    check: "Outbound beneficiary name resolves to the same party (entity-resolution connector)."
    mitigating_indicator: IND-RAPID-M02

bias_notes: >
  No personal characteristics used. Account age and customer age band are deliberately NOT part of
  this indicator; they are separate indicators (IND-MULE-002, IND-MULE-003) so that their
  contribution is visible and can be fairness-tested independently.

tests:
  - name: positive_fan_in_forward_within_hours
    fixture: fixtures/IND-RAPID-001/positive_fan_in.parquet
    expect: { fired: true, passthrough_ratio: 0.974, distinct_inbound_counterparties: 17 }
  - name: negative_salary_and_bills
    fixture: fixtures/IND-RAPID-001/negative_household.parquet
    expect: { fired: false }
  - name: negative_below_materiality
    fixture: fixtures/IND-RAPID-001/negative_small_amounts.parquet
    expect: { fired: false }
  - name: benign_check_client_money_supported
    fixture: fixtures/IND-RAPID-001/positive_but_client_money.parquet
    expect: { fired: true, benign_checks: { client_money_account: supported } }

owner: "Financial Crime Typologies Lead (role)"
approver: "MLRO delegate (role)"
changelog:
  - { version: 1.2.0, date: 2026-12-06, change: "Added own-account mitigating link.", reason: "False-positive review." }
  - { version: 1.1.0, date: 2026-11-20, change: "Added materiality floor parameter.", reason: "Noise on low-value accounts." }
  - { version: 1.0.0, date: 2026-11-01, change: "Initial draft." }
```

### 6.3 Wash trade / self-match pattern

```yaml
id: IND-WASH-001
version: 1.0.0
status: draft
title: Executions where buyer and seller resolve to the same beneficial owner
plain_english: >
  The same underlying owner (or connected owners) was on both sides of executed trades in the same
  instrument at close to the same time, so ownership and market risk did not really change.
polarity: aggravating
typologies: [TYP-MA-WASH]
corroboration_class: self_dealing
strength: moderate
strength_rationale: >
  Legally enumerated practice, but accidental self-matching between independent strategies of one
  firm is common; becomes strong when repeated, when no self-match prevention was in use, or when
  the trades transfer profit systematically from one account to another.

sources:
  - publisher: European Union
    title: "Regulation (EU) No 596/2014 (Market Abuse Regulation), Article 12 and Annex I, Section A"
    url: https://eur-lex.europa.eu/eli/reg/2014/596/oj
    paraphrased: true
  - publisher: European Commission
    title: "Delegated Regulation (EU) 2016/522, Annex II (practices: wash trades; improper matched orders)"
    url: https://eur-lex.europa.eu/legal-content/EN/TXT/PDF/?uri=CELEX:32016R0522
    paraphrased: true
  - publisher: FCA
    title: "Market Watch 86"
    date: 2026-10-14
    locator: "Calibration and testing of surveillance alerts"
    url: https://www.fca.org.uk/publications/newsletters/market-watch-86
    paraphrased: true
external_refs:
  - { scheme: EU-2016-522-AnnexII, id: "wash trades" }
  - { scheme: EU-2016-522-AnnexII, id: "improper matched orders" }

jurisdictions: [EU-MAR, UK-MAR, "*"]
subject_type: party_cluster        # beneficial-owner cluster from KYC or the entity-resolution connector

requires:
  - { entity: execution, fields: [execution_id, instrument_id, executed_at, price, quantity, side, account_id, match_id], need: mandatory }
  - { entity: account, fields: [account_id, beneficial_owner_cluster_id], need: mandatory }
  - { entity: order_event, fields: [order_id, account_id, self_match_prevention_flag], need: optional }

parameters:
  max_time_gap_seconds: { type: integer, default: 5,   range: [0, 3600], default_rationale: "Placeholder; depends on venue and instrument liquidity." }
  price_tolerance_bps:  { type: decimal, default: 0,   range: [0, 50] }
  min_occurrences:      { type: integer, default: 2,   range: [1, 100] }
  min_notional:
    type: money
    default: null
    note: >
      Firm-defined. FCA Market Watch 86 criticised minimum notional settings so high that a
      significant share of client trading was never monitored; justify any non-zero value.

window: { kind: rolling, lookback_from: alert_date, lookback_days: 30 }

logic:
  kind: sql
  query: |
    WITH sides AS (
      SELECT e.match_id, e.instrument_id, e.executed_at, e.price, e.quantity, e.side,
             a.beneficial_owner_cluster_id AS owner
      FROM   execution e
      JOIN   account   a USING (account_id)
    ),
    self_matches AS (
      SELECT b.owner, b.instrument_id, b.match_id, b.executed_at,
             b.price * b.quantity AS notional
      FROM   sides b
      JOIN   sides s
        ON   b.instrument_id = s.instrument_id
       AND   b.owner = s.owner
       AND   b.side = 'buy' AND s.side = 'sell'
       AND   ( b.match_id = s.match_id
               OR ( ABS(EPOCH(b.executed_at) - EPOCH(s.executed_at)) <= :max_time_gap_seconds
                    AND b.quantity = s.quantity
                    AND ABS(b.price - s.price) / s.price * 10000 <= :price_tolerance_bps ) )
    )
    SELECT owner                       AS party_cluster_id,
           COUNT(*)                    AS self_match_count,
           COUNT(DISTINCT instrument_id) AS instruments,
           SUM(notional)               AS self_match_notional,
           COUNT(*) >= :min_occurrences
             AND SUM(notional) >= COALESCE(:min_notional, 0) AS fired
    FROM   self_matches
    GROUP  BY owner
  contributing_rows: |
    SELECT execution_id FROM execution e JOIN account a USING (account_id)
    WHERE  a.beneficial_owner_cluster_id IN (SELECT party_cluster_id FROM hit WHERE fired)

output:
  - { name: self_match_count, type: integer }
  - { name: instruments, type: integer }
  - { name: self_match_notional, type: money }
evidence: { row_cap: 2000, summarise: [instrument_id, executed_at, price, quantity, side, account_id] }

benign_explanations:
  - id: independent_strategies
    text: "Two independently managed strategies or desks of the same owner crossed by chance."
    check: "Accounts are tagged to different strategies or decision makers; occurrences are sporadic and show no price or volume purpose."
  - id: self_match_prevention_active
    text: "Venue self-match prevention was enabled and the events are residual matches outside its scope."
    check: "order_event.self_match_prevention_flag is true on the relevant orders."
  - id: policy_cross_trade
    text: "Cross trade between funds under one manager, executed under a documented cross-trade policy at a fair price."
    check: "Beneficial owners of the funds differ even though the manager is the same; policy reference in case notes."
  - id: different_beneficial_owner
    text: "Beneficial-owner clustering is wrong (entity-resolution false merge)."
    check: "Cluster confidence from the entity-resolution connector is below the firm's threshold; analyst review of cluster members."

bias_notes: "No personal characteristics used. Depends on entity-resolution quality; false merges can concentrate on common names, which is monitored."

tests:
  - name: positive_same_owner_two_accounts
    fixture: fixtures/IND-WASH-001/positive_two_accounts.parquet
    expect: { fired: true, self_match_count: 6, instruments: 1 }
  - name: negative_distinct_owners
    fixture: fixtures/IND-WASH-001/negative_distinct_owners.parquet
    expect: { fired: false }
  - name: boundary_time_gap
    fixture: fixtures/IND-WASH-001/boundary_gap_6s.parquet
    params: { max_time_gap_seconds: 5 }
    expect: { fired: false }
  - name: not_evaluable_without_owner_mapping
    fixture: fixtures/IND-WASH-001/missing_owner.parquet
    expect: { outcome: not_evaluable, reason: "account.beneficial_owner_cluster_id unmapped" }

owner: "Market Abuse Surveillance Lead (role)"
approver: "Head of Compliance delegate (role)"
changelog:
  - { version: 1.0.0, date: 2026-12-06, change: "Initial draft.", reason: "Beta market-abuse pack." }
```

Note on the wash-trade example (Judgement): a companion indicator, `IND-WASH-002`, tests *profit transfer* (one account of a pair consistently losing to the other in an illiquid instrument), which is the money-laundering-through-markets signal and has a different corroboration class (`value_transfer`).

---

## 7. Pack lifecycle and governance

### 7.1 Lifecycle

```mermaid
stateDiagram-v2
    [*] --> Draft: author proposes (pull request)
    Draft --> InReview: tests pass in CI; review sheet generated
    InReview --> Draft: SME or validator requests changes
    InReview --> Approved: SME sign-off + independent approver sign-off
    Approved --> Shadow: deployed, hits recorded but hidden from analysts
    Shadow --> Active: hit-rate and precision review accepted
    Shadow --> Draft: unacceptable noise or bias finding
    Active --> Active: parameter override within approved bounds (logged)
    Active --> Deprecated: superseded by new version
    Active --> Withdrawn: defect or regulatory change (kill-switch)
    Deprecated --> [*]
    Withdrawn --> [*]
```

### 7.2 Controls

| Control | Mechanism |
|---|---|
| Authoring | Packs live in version control. Changes arrive by pull request with a completed change form (what, why, source, expected effect on hit volume). |
| Automated gates | Schema validation; SQL allow-list parse; every indicator has at least one source and positive, negative and boundary tests; fixtures pass; no verbatim third-party text above a short-quotation limit (similarity check against a local corpus of source documents); licence header present. |
| Human review | Two sign-offs with segregation of duties: a typology SME (first line) and an independent approver (second line or MLRO delegate). The author cannot approve. For market-abuse packs, the surveillance lead. |
| Review artefact | Generated *pack review sheet*: for each indicator the plain-English statement, the logic, parameters with defaults and bounds, sources, benign explanations, tests and their results, and the diff from the previous version. This is the document signed. |
| Release | Pack is built into an immutable artefact with a content digest and signature (Sigstore, see [architecture.md](architecture.md)). The platform refuses unsigned packs unless explicitly placed in development mode. |
| Pinning and replay | Every recommendation records `pack@version` and digest for every indicator evaluated. Replaying a past recommendation loads exactly those versions. |
| Parameter overrides | A deployment *profile* may override parameters only within the indicator's declared `range`. Overrides are versioned, attributed, justified in free text and appear in the audit log. Out-of-range values require a new pack version. |
| Shadow period | New or changed indicators run hidden for a defined period. Review hit rate, overlap with existing indicators, precision on a labelled sample, and outcome rates across the fairness segments defined in [model-risk-governance.md](model-risk-governance.md). |
| Below-the-line and above-the-line testing | For each thresholded indicator, a scheduled job evaluates at loosened and tightened thresholds on a sample and reports what would have been gained or lost. This mirrors the practice the FCA described as good in [Market Watch 86](https://www.fca.org.uk/publications/newsletters/market-watch-86) for surveillance alerts. |
| Source freshness | Each source has a `last_checked` date. A monthly job checks URLs and known "superseded by" relationships (for example FinCEN rescissions: the West Bank alerts were rescinded on 29 January 2025 per the [key terms page](https://www.fincen.gov/resources/suspicious-activity-report-sar-advisory-key-terms)) and opens a review task. Indicators whose only source is withdrawn are flagged. |
| Withdrawal | A pack or single indicator can be disabled immediately by an authorised role (kill-switch). Open investigations show a banner that an indicator used in an earlier recommendation has since been withdrawn. |
| Periodic review | Every active indicator is re-approved at least annually, or on a trigger (regulatory publication, material data-model change, drift alarm). |

### 7.3 Who maintains what

| Layer | Maintainer | Notes |
|---|---|---|
| Core packs (public sources only) | The project | Shipped with the product; generic; conservative placeholders for thresholds. |
| Community packs | Contributors, via the registry | Reviewed for format, licence and tests; not endorsed for effectiveness. |
| Firm packs | The deploying firm | May cite restricted sources (NCA alerts, internal typology papers, law-enforcement requests). Never leave the firm. The pack format supports `source.restricted: true` with a document reference instead of a URL. |
| Profiles and overrides | The deploying firm | Firm-owned thresholds, geographies and reporting-code mappings. |

Responsibility boundary (needs professional review): shipping a pack is not a representation that it is adequate for any firm's risk assessment. The deploying firm owns selection, calibration, approval and ongoing effectiveness, as it does for TM rules.

---

## 8. How the LLM uses indicator hits

### 8.1 Division of labour

| Step | Performed by | Output |
|---|---|---|
| Decide which typologies are plausible for this alert | LLM (planner), constrained to installed typology IDs | Candidate typology list with reasons |
| Select indicators to evaluate | Deterministic: all approved indicators mapped to the candidate typologies and the alert's subject type, plus all mitigating indicators; the LLM may *add* indicators, never remove mandatory ones | Evaluation plan |
| Check data availability | Deterministic, from the semantic mapping | `evaluable` / `not_evaluable` per indicator |
| Evaluate | Deterministic engine (DuckDB, routines) | Hit records in the evidence ledger |
| Test benign explanations | Deterministic checks where defined; LLM proposes further retrieval for the rest | Benign-check results with evidence IDs |
| Interpret: weigh hits against context, KYC, history | LLM | Reasoned assessment citing evidence IDs |
| Verify | Citation-checker node (deterministic first, LLM-assisted second) | Pass, or rejection with unsupported claims listed |
| Apply hard floors and rubric constraints | Deterministic guardrail node | Final permitted disposition set |
| Recommend | LLM, within the permitted set | Recommendation record |

### 8.2 Rules the agent graph enforces

1. **No hit, no claim.** Text such as "the account shows structuring" is valid only if a hit record for a structuring indicator with `outcome: fired` is cited. The citation checker maps indicator-shaped claims to hit IDs and rejects the draft otherwise.
2. **Numbers come from facts.** Any figure in the output must match a value in a cited evidence item (exact match after formatting normalisation). The LLM does not compute totals, ratios or counts.
3. **`not_evaluable` is reported, not hidden.** The output contains a "what could not be checked" section listing indicators that could not run and why. The LLM may not describe an unevaluated indicator as absent.
4. **`not_fired` is evidence too.** Mitigating reasoning ("no rapid onward movement was observed") must cite the `not_fired` hit record.
5. **Benign explanations must be addressed.** For every fired indicator, each listed benign explanation is marked `supported`, `not_supported` or `could_not_assess`, with evidence. A closure recommendation that rests on a benign explanation requires `supported` with evidence.
6. **The LLM may propose, never define.** In the hunting graph the LLM can suggest a *candidate* new pattern. It is recorded as a hypothesis for a human, clearly labelled as not an approved indicator, and can enter a pack only through the lifecycle in section 7.
7. **Typology labels are hypotheses.** Output wording is "consistent with indicators of…" and never asserts that a crime occurred or that a person is a criminal.
8. **Instructions inside data are data.** Free-text fields (payment references, case notes, adverse media) are untrusted. They can be quoted as evidence; they cannot alter the plan. See [privacy-llm-boundary.md](privacy-llm-boundary.md).

### 8.3 What the LLM legitimately adds

Judgement: the value of the LLM is in the parts deterministic rules do badly: reading KYC narratives and contact notes to assess whether activity fits the stated purpose; reconciling conflicting information; choosing which additional retrieval would discriminate between hypotheses; explaining in plain language why a set of hits does or does not amount to grounds for escalation; and drafting. Those judgements are where it can also be wrong, which is why every one is tied to cited evidence and why the human decides.

---

## 9. Alert adjudication rubric

### 9.1 What regulators expect of alert decisions

| Expectation | Source | Design consequence |
|---|---|---|
| Alerts must be reviewed in a timely way with adequate resources; backlogs are a control failure | FinCEN found a backlog of more than 70,000 unreviewed alerts and thousands uninvestigated for almost a year at one bank ([FinCEN consent order 2024-02](https://www.fincen.gov/system/files/enforcement_action/2024-10-10/FinCEN-TD-Bank-Consent-Order-508FINAL.pdf)); the OCC required backlog reporting to the board ([OCC order](https://www.occ.gov/static/enforcement-actions/eaAA-ENF-2024-77.pdf)) | The assistant's legitimate value is speed and consistency of evidence gathering; it must not be the means of clearing a backlog without human review |
| Monitoring must actually cover the business | 60 million transactions were not monitored because of a data-feed error ([FCA Final Notice, Metro Bank 2024](https://www.fca.org.uk/publication/final-notices/metro-bank-plc-2024.pdf)) | The assistant reports data gaps it encounters (section 12); "no data" is never read as "no activity" |
| Alert handling quality and decisions must be controlled | FCA action against a bank whose controls failed to keep pace with growth, including alert handling ([Final Notice, Monzo 2025](https://www.fca.org.uk/publication/final-notices/monzo-bank-limited.pdf); see also [Starling 2024](https://www.fca.org.uk/publication/final-notices/starling-bank-limited-2024.pdf)) | QA sampling of assistant-supported decisions; disagreement tracking |
| Procedures must not steer analysts toward closure or set the suspicion bar too high | FCA review of surveillance at retail brokers: some procedures told analysts not to escalate without a clear client-issuer link, others steered analysts to find reasons to close; the FCA noted proof is not needed and STORs should be made without delay on reasonable suspicion ([Market Watch 86](https://www.fca.org.uk/publications/newsletters/market-watch-86)) | Closure requires positive evidence; the prompt and rubric are symmetric; "no link found" is insufficient for closure |
| Well-documented procedures on factors and thresholds give consistent decisions; QA over the whole review chain finds errors | [Market Watch 86](https://www.fca.org.uk/publications/newsletters/market-watch-86) | The rubric is explicit and versioned; rationale templates are structured |
| US: decisions should be supportable; a short, concise statement of a SAR decision will usually suffice; documenting a no-file decision is not a BSA requirement, though firms may do so under their own risk-based procedures | October 2025 FinCEN/agency FAQs ([Mayer Brown](https://www.mayerbrown.com/en/insights/publications/2025/11/fincen-publishes-faqs-to-reduce-certain-compliance-burdens-associated-with-sar-filings), [Crowell](https://www.crowellfintalk.com/2025/11/fincen-and-banking-regulators-issue-new-faqs-on-suspicious-activity-reports/)) | Rationale templates are concise by default, with depth scaled to complexity. Whether to retain no-file rationales is a firm policy setting. The FFIEC manual's SAR section is expected to be updated to reflect the FAQs (reported by commentators; `[UNVERIFIED]` against the manual) |
| US: the manual's long-standing expectations on identifying unusual activity, managing alerts, SAR decision-making, timely filing and continuing-activity review | [FFIEC BSA/AML Manual](https://bsaaml.ffiec.gov/manual) (retrieval blocked during research; detail `[UNVERIFIED]`) | Rubric fields map to these stages |
| UK: internal reports must be considered by the nominated officer in the light of all relevant information; firms keep records of internal reports and of decisions | [JMLSG Part I ch. 6](https://www.jmlsg.org.uk/revisions/) (paragraph references `[UNVERIFIED]`); [FCA FCG 3](https://www.handbook.fca.org.uk/handbook/FCG/3/) | The assistant's output is an input to the analyst and nominated officer; it is stored in the assistant's own store and can be exported for the firm's record |
| Innovation in monitoring should be validated, balance model risk against financial-crime risk, and be explainable | [Wolfsberg Statement Part II (2025)](https://wolfsberg-group.org/news/the-wolfsberg-group-publishes-its-second-statement-on-effective-monitoring-for-suspicious-activity) | Evidence-ledger explanations; shadow mode; see [model-risk-governance.md](model-risk-governance.md) |

Scenario-aware rubrics. The rubric below is the generic baseline. The firm's TM profile ([tm-knowledge-onboarding.md](tm-knowledge-onboarding.md)) can attach scenario-specific additions to it: extra mandatory checks, the benign explanations most often seen for that scenario, and the look-back period to use. A scenario-specific rubric can tighten the baseline. It cannot remove a mandatory check or a hard floor.

### 9.2 Disposition categories

All are **recommendations to a human**. None changes anything in a source system.

| Code | Meaning | Typical next human action |
|---|---|---|
| `ESCALATE` | Indicators and context give grounds for further investigation beyond first-line triage; benign explanations not supported or not assessable | Analyst escalates the alert to a case / level 2 in the case manager |
| `CLOSE_FALSE_POSITIVE` | "Recommend close: no suspicion identified." The alerted activity is explained by evidence, and no other indicator of concern fired | Analyst closes the alert in the case manager with their own rationale |
| `REQUEST_INFORMATION` | A specific, named piece of *internal* information would probably resolve the question (for example updated KYC document, relationship-manager confirmation of account purpose, missing data feed) | Analyst raises an internal RFI. The assistant never drafts customer contact and warns where an RFI could lead to customer contact that risks tipping off |
| `SAR_CONSIDERATION` | Evidence appears sufficient that the nominated officer / MLRO (or BSA officer) should consider whether the reporting threshold is met | Analyst submits an internal report to the nominated officer; the officer decides. The assistant never states that a SAR must or must not be filed |
| `INSUFFICIENT_EVIDENCE` (abstain) | The assistant cannot support any of the above: mandatory data missing, tools failed, conflicting evidence, out-of-scope alert type, or a model self-check failed | Analyst works the alert without a recommendation; the gap is logged |

Judgement: `INSUFFICIENT_EVIDENCE` is an intended outcome and its rate is tracked as a KPI. A system that never abstains is claiming more than it knows.

### 9.3 Mandatory checks before any recommendation

These run on every alert, in a deterministic node, before the LLM is asked for a disposition. Each produces an evidence item, including when the result is "none found" or "not available".

| # | Check | Source of data | If unavailable |
|---|---|---|---|
| M1 | Alert facts: the TM rule or scenario that fired, its parameters and the triggering transactions, read against that scenario's entry in the firm's TM profile ([tm-knowledge-onboarding.md](tm-knowledge-onboarding.md)) | TM-alert-feed connector; TM profile | Abstain. If the scenario has no approved profile entry, HF10 applies |
| M2 | Subject identity resolution: the party or parties and all their accounts in scope | KYC/CDD connector; entity-resolution connector if present | Proceed with warning; cannot close |
| M3 | KYC/CDD profile: risk rating, expected activity, occupation or business, source of funds/wealth, PEP status, review date | KYC/CDD connector | Cannot close |
| M4 | Screening status: open or historic sanctions, PEP and adverse-media matches and their resolution | Screening connector | Cannot close |
| M5 | Alert and case history: prior alerts, dispositions and open cases on the subject and linked parties | TM-alert-feed and case-manager connectors | Proceed with warning |
| M6 | Prior reporting history flag: whether the subject has previously been the subject of a SAR/STR (flag only, subject to need-to-know policy) | Case-manager connector, policy-gated | Treated as unknown; cannot close on first-line authority |
| M7 | Law-enforcement interest flag: production orders, account-monitoring orders, FIU requests (flag only) | Case-manager connector, policy-gated | Treated as unknown |
| M8 | Transaction review for the alert window plus look-back (default 90 days before, firm-configurable) | Transaction store | Abstain |
| M9 | Evaluation of all approved indicators mapped to the alert type (the mapping from TM scenario to typologies and indicators comes from the TM profile), and all mitigating indicators | Indicator engine | List `not_evaluable` items |
| M10 | Linked-party scan: one hop on the entity graph for shared attributes and material flows | Graph analytics | Proceed with warning |
| M11 | Data-quality and coverage statement: date range actually retrieved, record counts, truncation, connector errors | Platform | Always produced |

### 9.4 Hard floors (deterministic constraints on the permitted disposition)

A hard floor removes dispositions from the set the LLM may choose. It cannot be overridden by model reasoning; only a human can decide otherwise in the case manager.

| Floor | Condition | Effect |
|---|---|---|
| HF1 Unresolved sanctions match | Any open or unresolved potential sanctions match on the subject or a direct counterparty in the alerted activity | `CLOSE_FALSE_POSITIVE` not permitted. Minimum `ESCALATE`, with routing note to the sanctions team |
| HF2 Confirmed sanctions nexus | Confirmed match, or ownership roll-up over the regime threshold | Only `ESCALATE` (urgent) permitted; output carries a "do not process advice" disclaimer: the assistant gives no view on whether a payment may proceed |
| HF3 Prior SAR/STR on subject | M6 flag positive within the firm-defined look-back | `CLOSE_FALSE_POSITIVE` not permitted. Minimum `ESCALATE` for continuing-activity consideration (US continuing-activity practice: review at 90 days, file within 120 days of the previous filing; confirm against the October 2025 FAQs. Needs professional review) |
| HF4 Law-enforcement interest | M7 flag positive | Only `ESCALATE` to the designated team; narrative drafting disabled |
| HF5 Terrorist-financing indicator | Any approved TF indicator fired, or TF-related screening match | Minimum `ESCALATE`; UK regime selection switches to Terrorism Act routing |
| HF6 Mandatory data missing | M1 or M8 unavailable; or M3/M4 unavailable | `INSUFFICIENT_EVIDENCE` (M1, M8) or closure not permitted (M3, M4) |
| HF7 High-risk customer class | PEP, or firm-rated high risk, with any `moderate` or `strong` aggravating hit | `CLOSE_FALSE_POSITIVE` requires every fired indicator to have a `supported` benign explanation; otherwise minimum `ESCALATE` |
| HF8 Strong unexplained indicator | Any `strong` indicator fired with no `supported` benign explanation | `CLOSE_FALSE_POSITIVE` not permitted |
| HF9 Verification failure | Citation checker cannot verify the draft after the retry budget | `INSUFFICIENT_EVIDENCE` |
| HF10 Out-of-scope alert type | Alert type or product has no validated evaluation coverage (not in the model's approved intended-use list), or the TM scenario has no approved entry in the TM profile | `INSUFFICIENT_EVIDENCE` with reason |
| HF11 Injection or anomaly flag | Untrusted content attempted to instruct the agent, or tool outputs failed integrity checks | `INSUFFICIENT_EVIDENCE`; security event raised |

Firms may add floors (for example "all alerts on correspondent accounts escalate") but may not remove HF1-HF6, HF9-HF11 in a supported configuration (Judgement).

### 9.5 Evidence requirements by disposition

| Disposition | Minimum evidence the recommendation must cite |
|---|---|
| `CLOSE_FALSE_POSITIVE` | (a) M1-M5, M8, M9 completed with evidence IDs; (b) a **positive** explanation of the alerted activity supported by evidence (not merely absence of red flags), for example payroll pattern matched to employer on KYC; (c) every fired aggravating indicator has a `supported` benign explanation; (d) no hard floor applies; (e) coverage statement shows no truncation in the alert window. The rationale states explicitly what was *not* checked |
| `ESCALATE` | (a) M1 and M8; (b) at least one fired indicator of `moderate` or `strong` strength **or** two independent corroboration classes of `weak` hits **or** a hard floor; (c) benign explanations assessed; (d) the specific open questions for the next-level investigator |
| `REQUEST_INFORMATION` | (a) The precise information gap; (b) why it is decision-relevant (which disposition it would move between); (c) the internal owner likely to hold it; (d) a tipping-off caution if obtaining it could involve the customer |
| `SAR_CONSIDERATION` | (a) Everything for `ESCALATE`; (b) at least two independent corroboration classes with `not_supported` benign explanations, or one `strong` hit plus profile inconsistency evidenced from KYC; (c) who/what/when/where/why/how facts each tied to evidence IDs; (d) total amounts and date range from deterministic computation; (e) list of related subjects and accounts; (f) statement of what remains unknown |
| `INSUFFICIENT_EVIDENCE` | The reason code (data gap, tool failure, verification failure, out of scope, conflict), with evidence of the failure |

Judgement: these are *minimums for the assistant to make a recommendation*, not legal thresholds for suspicion. "Suspicion" is a low, subjective threshold in most regimes (for the UK, a possibility that is more than fanciful, per case law summarised in JMLSG: needs professional review), and it is formed by a person.

### 9.6 Confidence and its presentation

- The assistant reports **evidence completeness** (share of mandatory checks and mapped indicators that were evaluable) and **reasoning stability** (agreement across a small number of independent re-runs of the disposition step with the same evidence) as separate measures, plus a three-level **confidence band** calibrated on the golden data set. It does not display an uncalibrated percentage.
- Low completeness or low stability forces `INSUFFICIENT_EVIDENCE` or `ESCALATE` according to firm policy.
- Method and calibration tests are specified in [model-risk-governance.md](model-risk-governance.md).

### 9.7 Rationale templates

Templates are structured so that a reviewer or examiner can see what was considered. The LLM fills slots; each slot is validated for citations. Text in braces is a slot.

**Template A: recommend close, no suspicion identified**

```text
RECOMMENDATION (advisory): Close - no suspicion identified.        Rubric v{rubric_version}
Alert: {alert_ref} | Scenario: {scenario_name} | Subject: {subject_token} | Period reviewed: {from} to {to}

1. Why the alert fired
   {one or two sentences restating the triggering condition and transactions} [EV-…]

2. Explanation of the alerted activity
   {positive explanation tied to KYC/profile/history} [EV-…]

3. Indicators evaluated
   Fired: {list with benign explanation found and evidence} [EV-…]
   Not fired: {count}; notable: {list} [EV-…]
   Could not be evaluated: {list with reasons}

4. Other checks
   Screening: {status} [EV-…]   Prior alerts/cases: {summary} [EV-…]
   Prior reporting / law-enforcement flags: {none found | not available}
   Linked parties: {summary} [EV-…]

5. Limits of this review
   {data ranges, truncation, unmapped fields, sources not connected}

6. Confidence: {band} | Evidence completeness: {x of y checks} | Reasoning stability: {n of m runs agreed}

This is an advisory recommendation produced by an AI system. The decision and its recording in the
case management system are the analyst's.
```

**Template B: recommend escalate**

```text
RECOMMENDATION (advisory): Escalate for further investigation.
…header as above…

1. Why the alert fired                                   [EV-…]
2. What gives cause for concern
   {each fired indicator: what was observed, values, why it matters} [EV-…]
3. Innocent explanations considered
   {each: supported / not supported / could not assess, and on what evidence} [EV-…]
4. Context
   {profile consistency, history, linked parties, screening} [EV-…]
5. Typologies these indicators are consistent with (hypotheses, not findings)
   {typology IDs and names}
6. Suggested lines of enquiry for the investigator
   {specific questions; internal sources}
7. Hard floors applied: {list or none}
8. Limits of this review; confidence; completeness; stability
```

**Template C: recommend internal request for information**

```text
RECOMMENDATION (advisory): Request information (internal).
1. What is missing: {specific item}
2. Why it matters: {would move the assessment from X towards Y}
3. Suggested internal owner: {role}
4. Caution: {if the request may lead to customer contact, note tipping-off risk and that wording
   must follow the firm's procedure; this tool does not draft customer communications}
5. Position if the information cannot be obtained: {fallback recommendation}
```

**Template D: refer for SAR/STR consideration**

```text
RECOMMENDATION (advisory): Refer to the nominated officer for SAR/STR consideration.
1. Summary of grounds (who, what, when, where, why, how), each with evidence IDs
2. Amounts and dates (computed): {totals, counts, date range} [EV-…]
3. Indicators fired and innocent explanations excluded [EV-…]
4. Related subjects and accounts [EV-…]
5. What is not known
6. Candidate reporting codes / key terms for the officer to consider: {list with reason}
7. Time-sensitivity notes: {e.g. pending transaction, consent/DAML consideration, continuing activity}
The decision whether the reporting threshold is met rests with the nominated officer. Do not
disclose this referral to the customer or to anyone without a need to know.
```

**Template E: abstain**

```text
NO RECOMMENDATION: Insufficient evidence.
Reason: {code and description}   What was attempted: {list} [EV-…]   What would be needed: {list}
```

### 9.8 Feedback capture

The analyst's actual decision (taken in the case manager) is read back through the case-manager read connector where available, or recorded by the analyst in the assistant's own store with a reason code for any divergence (`evidence_missed`, `benign_context_known_to_analyst`, `policy_requires_escalation`, `assistant_error`, `other`). This writes only to the assistant's store. Divergence feeds disagreement sampling and pack tuning; it never retrains a model automatically.

---

## 10. SAR/STR narrative support (draft only)

### 10.1 Position

The narrative-draft graph produces a **draft for a human to edit and copy**. It is never transmitted to an FIU, a case manager or any other system by the platform. The draft is watermarked "DRAFT - AI-ASSISTED - NOT REVIEWED" until a human with the right role marks it reviewed in the assistant's own store, and even then export is by copy or file download only.

### 10.2 What authorities say a good narrative contains

| Regime | Guidance | Key requirements (paraphrased) |
|---|---|---|
| US (FinCEN) | [Guidance on Preparing a Complete & Sufficient SAR Narrative](https://www.fincen.gov/system/files/shared/sar_guidance_narrative.pdf); [SAR filing instructions](https://bsaefiling.fincen.gov/resources/FinCENSARFilingInstructions.pdf); [FFIEC Appendix L](https://bsaaml.ffiec.gov/docs/manual/10_Appendices/13.pdf) | Answer who, what, when, where, why (and how). Organise as introduction, body, conclusion. Be concise, chronological and complete; do not paste tables into the narrative; identify related filings; include advisory key terms where relevant ([key terms](https://www.fincen.gov/resources/suspicious-activity-report-sar-advisory-key-terms)). Supporting documentation is retained, not attached |
| UK (NCA/UKFIU) | [Guidance on submitting better quality SARs](https://www.iab.org.uk/wp-content/uploads/2023/09/Guidance-on-submitting-better-quality-Suspicious-Activity-Reports-SARs-v9.0.pdf); November 2025 "Submitting a SAR" chapter ([copy](https://hunningsconsultancy.co.uk/wp-content/uploads/2025/11/SARs-Best-Practice-Submitting-a-SAR-updated-guidance-from-the-NCA-Nov-2025.pdf)); SARs Reporter Booklet | Clear, plain-English reason for suspicion; structured facts; correct glossary codes so the SAR reaches the right team; where a code is selected in the SAR Portal, the reason-for-suspicion text should explain why; a concise well-written SAR is more useful than a long one. For defence against money laundering (DAML) requests, specific additional content is expected (needs professional review) |
| goAML jurisdictions | [goAML](https://unite.un.org/goaml/) schema as localised by each FIU | Structured parties, accounts and transactions plus free-text reason and action fields; each FIU publishes its own schema version and business rules `[UNVERIFIED]` per jurisdiction |
| Market abuse (EU/UK) | [Delegated Regulation (EU) 2016/957](https://eur-lex.europa.eu/eli/reg_del/2016/957/oj) STOR template; [Market Watch 86](https://www.fca.org.uk/publications/newsletters/market-watch-86) | Description of the order or transaction, reasons for suspicion, identification of persons involved, capacity of the reporter; submit without delay once reasonable suspicion is formed |

### 10.3 Draft structure produced by the assistant

The draft is generated section by section from the evidence ledger, not from the conversation history.

| Section | Content | Source |
|---|---|---|
| Header (not part of narrative) | Draft watermark; investigation reference; regime (`US-BSA`, `UK-POCA`, `UK-TACT`, `goAML-<FIU>`, `EU/UK-STOR`); versions of model, prompt, packs | Platform |
| 1. Introduction | Reporter's reason for the report in one or two sentences; subject summary; type of suspected activity; date range; aggregate amount; reference to prior related reports (as a placeholder for the human to complete if the assistant is not permitted to see them) | Evidence ledger, deterministic totals |
| 2. Subjects | Each subject and its relationship to the activity and to the institution; identifiers are inserted at rehydration (see 10.4) | KYC evidence items |
| 3. Body: what happened | Chronological account: how funds or orders arrived, moved and left; channels; counterparties; jurisdictions. Amounts and counts from deterministic computations only | Transaction and indicator evidence |
| 4. Why it is suspicious | Each indicator observed, in plain language, with why the innocent explanations were not supported; inconsistency with the customer's known profile | Indicator hits, benign-check results |
| 5. Investigation performed | What the institution reviewed (systems, periods), and any internal information requested | Evidence ledger, coverage statement |
| 6. Conclusion and status | Current status of the relationship as known; whether activity is continuing; contact point placeholder | Human to complete |
| Annex A (not for submission) | Evidence table: every sentence in the draft mapped to evidence IDs | Citation checker output |
| Annex B (not for submission) | Candidate reporting codes: FinCEN key terms or NCA glossary codes or goAML indicator codes, each with the reason it may apply | `reporting_codes.yaml` plus typology mapping |
| Annex C (not for submission) | Open points for the reviewer: unknowns, assumptions, data gaps | Platform |

Style rules enforced by a deterministic linter before the draft is shown: no conclusions of guilt ("laundered", "fraudster") without "suspected"; no legal conclusions; no speculation beyond cited evidence; no tables in the US narrative body; dates in unambiguous format; currency stated; acronyms expanded on first use; length guidance per regime.

### 10.4 PII and the narrative

The LLM drafts with surrogate tokens (`PERSON_001`, `ACCT_A`). Rehydration to real names and identifiers happens only in the browser or UI API for an authorised user, at display or export time (see [privacy-llm-boundary.md](privacy-llm-boundary.md)). Consequences:

- The draft must read correctly with tokens replaced by values of different length and grammar; templates avoid constructions that depend on the name itself.
- A post-rehydration check (client-side or in the UI API, never via an external LLM) confirms that no token remains unresolved and that no value was inserted into the wrong role.
- Free-text evidence quoted in the narrative (payment references, notes) passes through the same tokenisation; rare names inside free text are the main residual leakage risk and are handled as described in the privacy document.

### 10.5 What the tool must not do

| Must not | Reason |
|---|---|
| File, submit, transmit or queue a report to any FIU or case system | Read-only hard rule; the reporting decision and act belong to the nominated officer |
| State that a SAR/STR/STOR "must" or "need not" be filed | The legal test is applied by a person (for the UK, knowledge, suspicion or reasonable grounds under [POCA 2002 s.330](https://www.legislation.gov.uk/ukpga/2002/29/section/330)); needs professional review |
| Produce any customer-facing text, or suggest wording for contact with the subject | Tipping-off offences ([POCA s.333A](https://www.legislation.gov.uk/ukpga/2002/29/section/333A); Terrorism Act 2000 s.21D; US SAR confidentiality under 31 U.S.C. 5318(g)(2) and [31 CFR 1020.320(e)](https://www.ecfr.gov/current/title-31/subtitle-B/chapter-X/part-1020/subpart-C/section-1020.320)). Needs professional review |
| Reveal the existence or content of prior SARs to users without the specific entitlement | SAR confidentiality and need-to-know; flag-only by default |
| Invent facts, amounts, dates, identifiers or relationships | Every sentence must map to evidence; the citation checker blocks otherwise |
| Advise on whether a transaction may proceed, on consent/DAML strategy, or on account exit | Legal and operational decisions outside advisory triage |
| Select the final reporting codes | It proposes candidates with reasons; the human selects |
| Include discriminatory or irrelevant personal characteristics | Fairness and data-minimisation; the linter blocks protected-characteristic terms unless directly evidential and approved |
| Send the draft to a model tier not permitted for its data classification | Policy-as-code decision per field and tier |

### 10.6 Timeliness aids (informational only)

The assistant can display, as *information for the human*, regime clocks derived from dates in the evidence (for example, US: 30 calendar days from initial detection of facts that may constitute a basis for filing, 60 if no suspect is identified, per [31 CFR 1020.320(b)(3)](https://www.ecfr.gov/current/title-31/subtitle-B/chapter-X/part-1020/subpart-C/section-1020.320); UK: internal report and external SAR "as soon as practicable"; STOR "without delay"). It does not manage deadlines, set reminders in source systems or assert that a deadline has been met. Needs professional review for each regime.

---

## 11. Order, execution and settlement data: market abuse and settlement fraud

### 11.1 Why this is different from payments data

| Aspect | Payments / AML | Orders, executions, settlements |
|---|---|---|
| Grain | Booked transactions | Event streams: an order has many lifecycle events before zero or more executions; a trade has allocation, confirmation and settlement events |
| Volume | Thousands per customer per year | Potentially millions of order events per participant per day |
| Time | Seconds to days | Microseconds matter for spoofing; sequence correctness across venues is essential |
| Context needed | Customer profile | Market state at the time (best bid/offer, depth, volatility, news) |
| Reporting regime | SAR/STR to the FIU | STOR to the market regulator ([MAR Art. 16](https://eur-lex.europa.eu/eli/reg/2014/596/oj)); possibly a SAR as well where proceeds are involved |
| Suspicion standard | Suspicion of money laundering/TF | Reasonable suspicion of market abuse, including attempted and unexecuted orders |

Consequences for the platform (Judgement):

- Order-event data never enters LLM context in bulk. The order/trade/settlement connector exposes aggregate and windowed queries; the DuckDB workspace holds the slice for the alert window; routines produce compact summaries (for example "37 episodes matching opposite-side sequence; median resting time 410 ms; 96% cancelled") and a small number of exemplar episodes for display in the UI's order-book replay view.
- The canonical model needs first-class `order`, `order_event`, `execution`, `allocation`, `settlement_instruction`, `settlement_status_event`, `ssi_record`, `instrument`, `market_data_snapshot` and `corporate_event` entities, with FIX-style lifecycle semantics (new, replace, cancel, partial fill, fill, reject) and ISO 20022 securities-settlement status semantics (see [data-model-and-semantic-layer.md](data-model-and-semantic-layer.md)).
- Clock quality is declared per source (granularity, synchronisation). Indicators that depend on sub-second ordering return `not_evaluable` when the source declares coarser granularity than the indicator needs.

### 11.2 Use cases, analytics and data requirements

| Use case | What is tested (deterministic) | Mandatory data | Strongly desirable | Notes and false-positive drivers |
|---|---|---|---|---|
| **Wash trades / matched orders** | Self-match on resolved beneficial owner; pairwise P&L transfer; proximity matching (section 6.3) | Executions with both-side identifiers the firm can see; account-to-owner mapping | Self-match-prevention flags; strategy/desk tags | A broker sees only its own clients' sides; cross-broker collusion is invisible without venue data |
| **Spoofing / layering** | Opposite-side sequence: large non-bona-fide orders, execution on other side, rapid cancel; order size versus displayed depth; cancel ratios conditioned on own executions | Full order lifecycle with venue timestamps; side, price, quantity; trader or algo ID | Order-book depth snapshots; algo strategy tags | Market makers and execution algos cancel constantly; conditioning on own opposite-side fills is what discriminates |
| **Marking the close / reference-price manipulation** | Participation share in closing window; price impact versus pre-close; clustering on valuation, expiry or rebalance dates; linkage to positions that benefit | Orders and executions near close; closing prices; calendar of reference dates | Position data (who benefits); derivative holdings | Index funds trade the close by design |
| **Cancelled/amended order ratios** | Order-to-trade ratio, cancel and amend rates versus own baseline and peer group; bursts (quote stuffing) | Order lifecycle counts by participant, instrument, interval | Venue message-rate limits and breaches | A ratio alone is `weak`; useful as a screen and for trend |
| **Insider-dealing windows** | Trades in look-back window before price-sensitive events with volatility-scaled post-event abnormal return; novelty and size tests; connection tests | Trades; event timeline (announcements) with price series | Insider and restricted lists (policy-gated); employment/connections from KYC; communications-surveillance flags (as flags only) | Flat thresholds across market caps were criticised by the FCA ([Market Watch 86](https://www.fca.org.uk/publications/newsletters/market-watch-86)); absence of a known link is not exculpatory |
| **Pump and dump / ramping** | Coordinated buying in illiquid instrument with promotional activity, followed by distribution | Trades; instrument liquidity measures | Adverse media and social-media flags via a document connector | Thin for a single broker's view |
| **Money laundering through markets** | Loss-making paired trades between connected accounts; buy in one account and sell in another with cash leg leaving to third party; rapid in-and-out of securities with no investment rationale; FOP movements between unrelated accounts | Trades, cash movements, custody movements, ownership links | Entity-resolution output | Shares logic with TYP-ML-ROUND and IND-WASH-002 |
| **Failed settlements (patterned)** | Fail rate and ageing by counterparty, instrument and account versus baseline; repeated fails followed by cancel; fails concentrated before corporate events | Settlement instructions with status history and fail reasons | CSDR penalty records | Fails are common and usually operational. The EU settlement-discipline regime is changing between 7 December 2026 and 11 October 2027 alongside T+1 ([Clearstream](https://www.clearstream.com/clearstream-en/res-library/settlement/c26049-5580376)); the UK moves to T+1 on 11 October 2027 ([FCA](https://www.fca.org.uk/markets/about-t1-settlement)). Baselines will shift at each step; indicators need re-baselining and the packs carry effective-dated parameters |
| **Free-of-payment deliveries** | FOP instruction with no linked trade, loan, collateral or transfer record; beneficiary not an account of the same owner; first-time recipient; value versus history | Settlement instructions with payment type; linkage to trade or lending records; SSI and beneficiary data | Custody transfer documentation references | Collateral, stock lending and custodian transfers are legitimately FOP |
| **SSI changes** | Change-to-settlement interval; change channel and requester; new beneficiary bank or jurisdiction; change reverted after one use; several clients changed to the same new SSI | SSI master with change audit trail; settlement instructions | Call-back verification records | The audit trail is often in a different system from settlement; without it the indicator is `not_evaluable` |
| **Cancel/correct and rebook abuse** | Trades cancelled and rebooked with altered price, counterparty or settlement destination; late allocations favouring particular accounts (cherry-picking) | Trade lifecycle events including cancels and amendments; allocation timestamps | Order time versus allocation time | Operational corrections are frequent |

### 11.3 STOR-specific rubric adjustments

For alerts from a trade-surveillance system the same disposition set applies with these differences (needs professional review):

- `SAR_CONSIDERATION` is rendered as "refer for STOR consideration" and routes to the market-abuse reporting function. A parallel money-laundering referral is suggested where proceeds are evident.
- The standard is *reasonable suspicion*, including for orders that did not execute. The rubric explicitly counts unexecuted and cancelled orders as reviewable behaviour, consistent with the definition of "order to trade" in [Delegated Regulation 2016/522](https://eur-lex.europa.eu/legal-content/EN/TXT/PDF/?uri=CELEX:32016R0522).
- Closure may not rest solely on "no connection to the issuer found" or "trader has a plausible strategy" without evidence of that strategy (for example a consistent historical pattern, a documented mandate, hedging against an identified exposure).
- Timeliness is surfaced: STORs are to be submitted without delay once reasonable suspicion exists ([Market Watch 86](https://www.fca.org.uk/publications/newsletters/market-watch-86)).
- Insider and restricted lists are accessible only under ethical-wall policy; where the analyst lacks entitlement the indicator returns `not_evaluable (entitlement)` and the recommendation says so.

---

## 12. Coverage caveats: what cannot be detected without particular data

The assistant must state these limits in its outputs (section 9.7, "Limits of this review"). They also belong in the model's intended-use and limitations statement.

### 12.1 Structural blind spots

| Limitation | Effect | Mitigation |
|---|---|---|
| **Single-institution view.** A firm sees only the legs of a flow that touch its own accounts | Layering, round-tripping, mule networks and wash trading across institutions are seen only in fragments; cycle detection finds only cycles that close inside the firm | State the limitation; use counterparty identifiers and message data to infer external hops; firm may add consortium or FIU-supplied data via a connector |
| **The assistant sees only what connectors expose** | A typology cannot be assessed if the relevant store is not connected or the fields are not mapped | `not_evaluable` reporting; coverage heat map per deployment (section 3) |
| **It triages alerts; it does not see what the TM system did not alert on** | No assurance about missed activity (false negatives of the TM system) | The hunting graph offers sampling-based exploration, clearly labelled as non-exhaustive; below-the-line testing of the TM system remains the firm's control |
| **Read-only and offline from the customer** | Cannot obtain explanations from the customer or relationship manager | `REQUEST_INFORMATION` recommendation to a human |
| **Intent is not observable** | Structuring, spoofing and insider dealing all turn on intent or knowledge | Output speaks of indicators "consistent with", never of intent |

### 12.2 Data dependencies by typology

| Typology | Cannot be assessed without | Commonly missing in practice |
|---|---|---|
| Structuring | Transaction channel (cash versus other); location; applicable threshold | Depositor identity for third-party cash deposits; ATM network deposits by other banks |
| Rapid movement / mule | Intraday timestamps; counterparty references | Balances; device and session data (held in fraud systems); inbound fraud reports from other banks |
| Layering / round-tripping | Counterparty identity resolved to parties; ownership and control data | Beneficial ownership of external counterparties; structured originator/beneficiary data in legacy message formats |
| TBML | Trade documents, goods, quantities, prices | Almost everything for open-account trade; reference prices; shipping data |
| Crypto | Blockchain-analytics exposure results; VASP attribution | On-chain view beyond the first hop; travel-rule data from non-compliant VASPs; activity in unhosted wallets |
| Sanctions evasion | Up-to-date list data and match rationale; ownership roll-ups; designation dates | Aggregate ownership by multiple designated persons; vessel behaviour data; goods classification |
| Proliferation financing | Goods descriptions and classification; end-user information | Dual-use determination requires expertise the tool lacks; it can only flag lexical matches for a specialist |
| Terrorist financing | Geography at sufficient resolution; NPO purpose data | Low-value activity is indistinguishable from ordinary remittances without intelligence; most TF detection is intelligence-led |
| APP fraud (victim side) | Payee creation history; customer baseline | Contact-centre notes; scam-warning interaction logs; remote-access indicators |
| Wash trades | Both sides' identifiers; beneficial-owner mapping | Counterparty side on anonymous venues; cross-broker ownership |
| Spoofing / layering | Complete order lifecycle with reliable timestamps | Order-book depth; orders routed through other brokers; clock synchronisation metadata |
| Insider dealing | Event timeline; price series | Insider lists; personal connections; communications |
| Settlement fraud | SSI change audit trail; trade-to-settlement linkage | Channel and requester of SSI changes; call-back records |
| Bribery and corruption | PEP relationships; source-of-wealth evidence | Reliable wealth benchmarks; procurement data |
| Human trafficking | Merchant-category detail; shared-attribute data | Cash activity; activity spread across institutions |
| Tax evasion | Declared income/turnover; tax-payment evidence | Tax filings (never available); other-bank accounts |

### 12.3 Analytical caveats

- **Entity resolution errors propagate.** False merges create apparent self-dealing and circular flows; false splits hide them. Where an entity-resolution/network-analytics platform supplies clusters, its confidence is carried into the hit record and low-confidence clusters trigger a benign check (see 6.3).
- **Truncation.** Connectors enforce result-size limits. A hit computed on truncated data is marked `partial`; closure is not permitted on partial data in the alert window (9.5).
- **Thresholds are placeholders.** Shipped defaults are illustrative. Uncalibrated thresholds will produce noise or silence; calibration on the firm's data is a deployment prerequisite.
- **Baselines drift.** Peer-group and own-history baselines move with seasonality, product changes and market-structure changes (for example the T+1 migration). Drift monitoring is specified in [model-risk-governance.md](model-risk-governance.md).
- **Indicator lists lag criminals.** Published indicators describe known methods. Novel methods will not match; the hunting graph helps exploration but offers no assurance.
- **Fairness.** Geography, business sector, account age and customer age band are legitimate risk factors in the sources cited and also proxies for protected characteristics. They are isolated into separate indicators so their effect is measurable, and outcome rates are monitored by segment.

---

## 13. Open questions and items needing professional review

| # | Item | Why it matters | Proposed default |
|---|---|---|---|
| 1 | Reuse of third-party indicator text (FATF, Egmont, JMLSG, Wolfsberg copyright) | Verbatim reproduction may need permission | Cite and paraphrase only; counsel to confirm |
| 2 | AMLTRIX licence compatibility with the project's no-resale licence; apparent share-alike wording in the repository README versus the licence page | Determines whether mappings or data can be shipped | Reference by ID only; optional runtime download; ask the licensor |
| 3 | Current NCA glossary code list and whether codes may be reproduced in a public pack | The list has moved into the SAR Portal | Ship an empty UK code table with loader; firm populates |
| 4 | Whether retaining assistant recommendations that differ from the human decision creates disclosure or regulatory-record issues | Records of "AI recommended escalate, human closed" may be requested by supervisors or in litigation | Retain; this is the audit trail. Counsel to confirm retention period and privilege position per jurisdiction |
| 5 | Visibility of prior-SAR and law-enforcement flags to first-line analysts through the assistant | SAR confidentiality and need-to-know | Flag-only, policy-gated, off by default |
| 6 | Use of account age and customer age band in mule indicators | Age is a protected characteristic in several regimes | Separate indicators; fairness-tested; firm decides whether to enable |
| 7 | Suggesting candidate FinCEN key terms and glossary codes | Could be read as the tool participating in the filing decision | Advisory list with reasons, human selects; counsel to confirm |
| 8 | Displaying regime deadline clocks | Risk of reliance on an informational aid | Informational only, clearly labelled; can be disabled |
| 9 | Hard-floor set HF1-HF11 | Firms may want more or fewer | HF1-HF6 and HF9-HF11 not removable in supported configurations |
| 10 | Scope of market-abuse coverage at MVP | Order-event volume and data-model cost are significant | AML and fraud packs at MVP; market-abuse and settlement packs at beta |
| 11 | FFIEC manual text post October 2025 FAQs; JMLSG chapter 6 current paragraphs | Could not be retrieved or confirmed during research | Verify manually before the rubric is finalised |
| 12 | Whether the product's indicator evaluation could be characterised as "transaction monitoring" by a supervisor | Would change validation and regulatory expectations | Position as alert-level corroboration only; never a detection control; document in intended-use statement |

---

## 14. Source index

Standard setters and FIUs

- FATF/Egmont, TBML Risk Indicators (2021): https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Trade-Based-Money-Laundering-Risk-Indicators.pdf
- FATF/Egmont, TBML Trends and Developments (2020): https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Trade-Based-Money-Laundering-Trends-and-Developments.pdf
- FATF, Virtual Assets Red Flag Indicators (2020): https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Virtual-Assets-Red-Flag-Indicators.pdf
- FATF, Targeted Update on VA/VASPs (2025): https://www.fatf-gafi.org/content/dam/fatf-gafi/recommendations/2025-Targeted-Upate-VA-VASPs.pdf.coredownload.pdf
- FATF/Interpol/Egmont, Illicit Financial Flows from Cyber-Enabled Fraud (2023): https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Illicit-financial-flows-cyber-enabled-fraud.pdf
- FATF, Cyber-Enabled Fraud paper (Feb 2026): https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/cyber-enabled-fraud-paper.pdf.coredownload.inline.pdf
- FATF, Professional Money Laundering (2018): https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Professional-Money-Laundering.pdf
- FATF, Complex Proliferation Financing and Sanctions Evasion Schemes (2025): https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Complex-PF-Sanctions-Evasions-Schemes.pdf.coredownload.inline.pdf
- FATF, Proliferation financing topic page: https://www.fatf-gafi.org/en/topics/proliferation-financing.html
- FATF, Comprehensive Update on Terrorist Financing Risks (2025): https://www.fatf-gafi.org/content/dam/fatf-gafi/publications/Comprehensive-Update-on-Terrorist-Financing-Risks-2025.pdf.coredownload.inline.pdf
- FATF/APG, Financial Flows from Human Trafficking (2018): https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Human-Trafficking-2018.pdf
- FATF, Horizon Scan: AI and Deepfakes: https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Horizon%20Scan%20AI%20and%20Deepfakes.pdf.coredownload.inline.pdf
- Egmont, corruption indicators public summary (2019): https://egmontgroup.org/wp-content/uploads/2021/09/2019_Public_Summary_FIU_Tools_and_Practices_for_Investigating_Laundering_of_the_Proceeds_of_Corruption.pdf
- Egmont, Best Egmont Cases 2014-2020: https://egmontgroup.org/wp-content/uploads/2022/01/2021-Financial.Analysis.Cases_.2014-2020-3.pdf
- Wolfsberg, Statement on Effective Monitoring Part II (2025): https://wolfsberg-group.org/news/the-wolfsberg-group-publishes-its-second-statement-on-effective-monitoring-for-suspicious-activity
- FINTRAC indicators: https://fintrac-canafe.canada.ca/guidance-directives/transaction-operation/indicators-indicateurs/fin_mltf-eng
- AUSTRAC banking indicators: https://www.austrac.gov.au/industry-and-business/education-and-resources/publications-and-resources/indicators-suspicious-activity-banking-sector
- AUSTRAC securities and derivatives indicators: https://www.austrac.gov.au/industry-and-business/education-and-resources/publications-and-resources/indicators-suspicious-activity-securities-and-derivatives-sector
- AUSTRAC student money mules guide (2024): https://www.austrac.gov.au/sites/default/files/2024-06/2024_AUSTRAC_FCG_StudentMoneyMules.pdf
- EBA risk-factor guidelines amendment (2024): https://www.eba.europa.eu/publications-and-media/press-releases/eba-issues-guidance-crypto-asset-service-providers

United Kingdom

- National Risk Assessment 2025: https://www.gov.uk/government/publications/national-risk-assessment-of-money-laundering-and-terrorist-financing-2025
- NCA glossary codes (June 2022 v2.0 copy): https://www.lawscot.org.uk/media/ttcmkvtd/glossary-codes-and-reporting-routes-june-2022-v2.pdf
- NCA better-quality SARs guidance (v9.0 copy): https://www.iab.org.uk/wp-content/uploads/2023/09/Guidance-on-submitting-better-quality-Suspicious-Activity-Reports-SARs-v9.0.pdf
- JMLSG revisions: https://www.jmlsg.org.uk/revisions/
- FCA Financial Crime Guide ch. 3: https://www.handbook.fca.org.uk/handbook/FCG/3/
- FCA Market Watch 79: https://www.fca.org.uk/publications/newsletters/market-watch-79
- FCA Market Watch 86: https://www.fca.org.uk/publications/newsletters/market-watch-86
- FCA Final Notices: Starling (2024) https://www.fca.org.uk/publication/final-notices/starling-bank-limited-2024.pdf; Metro Bank (2024) https://www.fca.org.uk/publication/final-notices/metro-bank-plc-2024.pdf; Monzo (2025) https://www.fca.org.uk/publication/final-notices/monzo-bank-limited.pdf
- FCA T+1: https://www.fca.org.uk/markets/about-t1-settlement
- POCA 2002 s.330 and s.333A: https://www.legislation.gov.uk/ukpga/2002/29/section/330, https://www.legislation.gov.uk/ukpga/2002/29/section/333A

United States

- FinCEN SAR advisory key terms: https://www.fincen.gov/resources/suspicious-activity-report-sar-advisory-key-terms
- FinCEN SAR narrative guidance: https://www.fincen.gov/system/files/shared/sar_guidance_narrative.pdf
- FinCEN SAR filing instructions: https://bsaefiling.fincen.gov/resources/FinCENSARFilingInstructions.pdf
- FinCEN SAR FAQs (Oct 2025) release: https://www.fincen.gov/news/news-releases/fincen-issues-frequently-asked-questions-clarify-suspicious-activity-reporting
- FFIEC BSA/AML Examination Manual: https://bsaaml.ffiec.gov/manual
- FinCEN consent order 2024-02: https://www.fincen.gov/system/files/enforcement_action/2024-10-10/FinCEN-TD-Bank-Consent-Order-508FINAL.pdf
- OCC consent order AA-ENF-2024-77: https://www.occ.gov/static/enforcement-actions/eaAA-ENF-2024-77.pdf

Markets and settlement

- MAR (EU) 596/2014: https://eur-lex.europa.eu/eli/reg/2014/596/oj
- Delegated Regulation (EU) 2016/522: https://eur-lex.europa.eu/legal-content/EN/TXT/PDF/?uri=CELEX:32016R0522
- Delegated Regulation (EU) 2016/957: https://eur-lex.europa.eu/eli/reg_del/2016/957/oj
- ESMA STOR report (2023): https://www.esma.europa.eu/sites/default/files/2023-07/ESMA74-1103241886-880_ESMA_Report_on_STORs_2023.pdf
- CSDR settlement discipline (ICMA): https://www.icmagroup.org/market-practice-and-regulatory-policy/secondary-markets/secondary-markets-regulation/csdr-settlement-discipline/
- CSDR Refit timeline (Clearstream): https://www.clearstream.com/clearstream-en/res-library/settlement/c26049-5580376

Machine-readable taxonomies

- AMLTRIX: https://amltrix.com/, data https://github.com/Amlyze/amltrix-data, licence https://framework.amltrix.com/license
- MITRE Fight Fraud Framework: https://ctid.mitre.org/fightfraud, https://github.com/center-for-threat-informed-defense/fight-fraud-framework
- Stripe FT3: https://github.com/stripe/ft3
