# Data model and semantic layer

Status: plan, nothing built. Last researched 2026-12-06. Versions and licences below were checked on that date against PyPI and the GitHub API unless a different source is linked. Items marked `[UNVERIFIED]` could not be confirmed. Statements labelled **Judgement** are the author's recommendation, not a cited fact.

## Contents

1. [Purpose and design principles](#1-purpose-and-design-principles)
2. [Standards evaluated and what we take from each](#2-standards-evaluated-and-what-we-take-from-each)
3. [Semantic-layer technology: evaluation and choice](#3-semantic-layer-technology-evaluation-and-choice)
4. [The Canonical Investigation Model (CIM)](#4-the-canonical-investigation-model-cim)
5. [Data-classification tags](#5-data-classification-tags)
6. [Extension mechanism, versioning and compatibility](#6-extension-mechanism-versioning-and-compatibility)
7. [Mapping files](#7-mapping-files)
8. [LLM-assisted schema discovery](#8-llm-assisted-schema-discovery)
9. [Mapping validation, data quality and lineage](#9-mapping-validation-data-quality-and-lineage)
10. [Query planning](#10-query-planning)
11. [Result limits, sampling, pagination, caching](#11-result-limits-sampling-pagination-caching)
12. [The handle + summary pattern](#12-the-handle--summary-pattern)
13. [Deterministic analysis library](#13-deterministic-analysis-library)
14. [Orders, executions and settlement](#14-orders-executions-and-settlement)
15. [Time, currency and FX](#15-time-currency-and-fx)
16. [Identifier normalisation](#16-identifier-normalisation)
17. [Entity resolution interplay](#17-entity-resolution-interplay)
18. [Indicator sources and how they bind to the model](#18-indicator-sources-and-how-they-bind-to-the-model)
19. [Risks, open questions, unverified items](#19-risks-open-questions-unverified-items)
20. [References](#20-references)

---

## 1. Purpose and design principles

Every deploying firm holds the same kinds of data (parties, accounts, payments, orders, alerts, screening hits) in different shapes. The agent graphs, indicator packs, UI components and evaluation suite must be written once, against one vocabulary. This document defines that vocabulary (the Canonical Investigation Model, CIM), the configuration-only way a firm maps its own schemas onto it, and the machinery that lets an LLM reason over millions of records without ever receiving them.

Principles:

| # | Principle | Consequence |
|---|---|---|
| P1 | Canonical but extensible | A small, stable core. Firms add namespaced fields and entity types without forking. |
| P2 | Map, do not migrate | Data stays in source systems. The platform holds mappings, cached extracts scoped to an investigation, and evidence snapshots. No bulk ingestion pipeline is required to start. |
| P3 | Read verbs only | The canonical query representation has no insert, update, delete, DDL or procedure-call node. A write cannot be expressed, so it cannot be planned (see `docs/plugin-framework.md`). |
| P4 | Classification travels with the field | Every canonical attribute carries privacy and tipping-off tags. The PII vault and policy engine act on tags, never on guesses (see `docs/privacy-llm-boundary.md`). |
| P5 | Provenance on every value | Any value shown to an analyst or cited by the agent can be traced to source system, source record, mapping version and query. This is the lineage expectation of BCBS 239 applied to investigations ([BCBS 239](https://www.bis.org/publ/bcbs239.pdf)). |
| P6 | The LLM sees summaries, engines see rows | Tools return a handle and a compact summary. Deterministic engines (DuckDB, graph algorithms) do the analysis. |
| P7 | Human-approved mappings | The LLM may propose a mapping. Only a named human can approve it. Approved mappings are versioned and pinned into every recommendation for replay. |
| P8 | Borrow vocabulary, not baggage | Reuse names, code lists and patterns from open standards. Do not import a heavyweight ontology runtime. |

---

## 2. Standards evaluated and what we take from each

### 2.1 Summary table

| Standard | Current status (verified) | Licence / terms | What it is good at | What we take | What we do not take |
|---|---|---|---|---|---|
| **FollowTheMoney (FtM)** | Python package 4.11.3 on [PyPI](https://pypi.org/project/followthemoney/); 4.0 announced July 2025 with a statement-based model ([announcement](https://www.opensanctions.org/articles/2025-07-13-followthemoney)); a further major release is in preparation ([data model article, Nov 2026](https://www.opensanctions.org/articles/2026-11-05-open-data-model/)) | MIT ([repository](https://github.com/opensanctions/followthemoney), [open-source components page](https://www.opensanctions.org/docs/opensource)) | Investigative entity graph: Person, Company, Ownership, Directorship, Sanction, Payment, BankAccount; multi-valued properties; relationships as entities; statement-level provenance | Relationship-as-entity pattern, statement provenance, property "types" (name, identifier, country, date) that drive matching; a lossless **import/export bridge** so screening data and open-source intelligence arrive natively | Not the base model (see 2.2) |
| **ISO 20022** | Message definitions catalogue is live and versioned ([catalogue](https://www.iso20022.org/iso-20022-message-definitions)); from 14 November 2026 fully unstructured postal addresses are removed from CBPR+ payment messages, with structured or hybrid required ([Swift notice](https://www.swift.com/insights/news/iso-20022-milestone-november-2026-unstructured-addresses-be-removed), [FAQ](https://www.swift.com/standards/iso-20022/iso-20022-faqs/iso-20022-removal-unstructured-address)) | Free to implement; ISO IP policy applies to the repository ([iso20022.org](https://www.iso20022.org/)) | Payments (pacs, pain, camt), securities settlement (sese, semt), party and agent roles, structured address, purpose codes | Role names (debtor, creditor, debtor agent, creditor agent, ultimate debtor, ultimate creditor, intermediary agent), structured-address element names, external code sets (purpose, category purpose), end-to-end identifiers and UETR, settlement status vocabulary | The XML message structure itself; we model facts, not messages |
| **LEI (ISO 17442)** | Operated by GLEIF; level 1 ("who is who") and level 2 ("who owns whom") data ([GLEIF](https://www.gleif.org/en/lei-data/access-and-use-lei-data)) | Open data, CC0 [UNVERIFIED for current terms; check GLEIF terms of use] | Global legal-entity identity and parent relationships | First-class identifier scheme `lei`; relationship types for direct and ultimate parent | n/a |
| **FIBO** | Production release `master_2026Q3` published 2026-10-20 ([releases](https://github.com/edmcouncil/fibo/releases)) | MIT ([repository licence](https://github.com/edmcouncil/fibo)); "FIBO" is an EDM Council trademark | Precise definitions of legal entities, instruments, ownership and control | Definitions as a glossary reference; optional `see_also` IRIs on canonical classes so a firm with a FIBO-aligned data dictionary can cross-walk | OWL/RDF runtime, reasoning, the full class hierarchy (thousands of classes) |
| **STIX 2.1** | OASIS Standard ([specification](https://docs.oasis-open.org/cti/stix/v2.1/os/stix-v2.1-os.html)) | OASIS open IPR | Domain objects, relationship objects, *sightings*, confidence, object markings, deterministic IDs, `valid_from`/`valid_until`, `created_by_ref` | The object / relationship / sighting triad; `type--uuid` identifier form; confidence scale; marking definitions as the model for classification tags; the "indicator vs observed data" split | Cyber vocabulary |
| **OCSF** | Schema v1.9.0 released August 2026 ([releases](https://github.com/ocsf/ocsf-schema/releases)) | Apache-2.0 ([repository](https://github.com/ocsf/ocsf-schema)) | Event taxonomy with categories, classes, *profiles* and vendor *extensions*; a strict extension/versioning discipline | Extension model (namespaced, registered, never colliding with core), profiles (optional attribute bundles applied across classes), `metadata` envelope, `unmapped` bucket for fields with no canonical home, enum convention with an `other` escape hatch | Security event classes |
| **Elastic Common Schema (ECS)** | Actively maintained ([repository](https://github.com/elastic/ecs)) | Apache-2.0 | Field naming style: lower snake case, dotted nesting, field sets reused under several parents | Naming style (`party.name.full`, `debtor.account.id`), reuse of field sets under role prefixes | Field list |
| **FIX (FIX Latest) and FIX Orchestra** | FIX Latest order-state rules published by FIX Trading Community ([order state changes](https://www.fixtrading.org/?p=55656)); Orchestra tooling Apache-2.0, specification text CC BY-ND 4.0 ([tooling](https://github.com/FIXTradingCommunity/fix-orchestra), [spec](https://github.com/FIXTradingCommunity/fix-orchestra-spec)) | See left | Order lifecycle semantics: ExecType vs OrdStatus, ClOrdID / OrigClOrdID chains, sides, order types, time in force | Field semantics and enumerations for Order and Execution; the event-sourced lifecycle (each ExecutionReport is an event; order state is derived) | Wire protocol, session layer |
| **ISO 20022 securities settlement (sese, semt) and ISO 15022 (MT54x)** | sese.023 (instruction), sese.024 (status advice), sese.025 (confirmation) in active use and versioned in T2S ([ECB T2S change request](https://www.ecb.europa.eu/paym/target/t2s/governance/pdf/crg/ecb.targetseccrg250917_T2S-0859-SYS.en.pdf)); penalties reported by semt.044 / MT537 PENA ([AFME](https://www.afme.eu/publications/position-papers/industry-recommendations-on-csdr-messaging-standards)) | As ISO 20022 | Settlement instruction, matching and settlement status, fail reasons, penalties | Status and reason-code vocabulary for SettlementInstruction and SettlementStatusEvent | Message structure |
| **IVMS 101** | 2020 and 2023 editions ([IVMS101.2023](https://cdn.jsdelivr.net/npm/ivms101@2.0.0/specs/ivms101-2023.md)) | Published by the interVASP joint working group; licence `[UNVERIFIED]` | Originator/beneficiary data for virtual-asset transfers | Name-identifier typing and national-identifier typing for crypto counterparties | n/a |
| **goAML XML schema** | Schema 5.0.2 line in use by FIUs; FIUs publish local variants ([Luxembourg FIU notes](https://crf.public.lu/en/comment/faq/tech/releasenotes/goaml5.html), [UNODC goAML](https://goaml.unodc.org/goaml/en/overview.html)) | UNODC; FIU-specific | The shape an STR must finally take in many jurisdictions: report, transaction, from/to party, person, entity, account | A **coverage checklist**: the CIM must be able to populate every commonly required STR element so the narrative draft is complete. Field cross-walk shipped as documentation | No filing, no XML generation for submission. The platform drafts text for a human only |
| **FinCEN SAR XML** | XML Schema User Guide v1.6 (August 2021) remains the posted version ([guide](https://bsaefiling.fincen.treas.gov/docs/XMLUserGuide_FinCENSAR.pdf)); filing instructions revised April 2026 ([instructions](https://bsaefiling.fincen.gov/resources/FinCENSARFilingInstructions.pdf)) | US government publication | Subject, institution, suspicious-activity category and subtype codes | Suspicious-activity category code list as one of the typology taxonomies an indicator pack may reference | As goAML |
| **schema.org** | Stable | CC BY-SA for the vocabulary text `[UNVERIFIED]` | Person, Organization, PostalAddress naming familiar to developers | Nothing structural; used only as a sanity check on names | n/a |
| **FATF / Egmont / FinCEN / national red-flag libraries** | Published as reports and advisories | Public documents; reuse terms vary | Indicator content | Bound to the model through indicator packs (section 18 and `docs/` domain content) | Not a data model |

### 2.2 Decision: own model, FtM-compatible, standards-aligned

**Judgement.** Define our own compact model (CIM), authored in LinkML, rather than adopting any single standard as the base.

Why not adopt FollowTheMoney as the base, given that it is MIT-licensed, actively maintained and the closest fit?

1. FtM is designed for *who is connected to whom* using open-source and leaked data. It is thin where a bank investigation is thick: payment-message roles, order and execution lifecycles, settlement status events, TM alerts, screening hits with match features, KYC risk attributes with validity periods.
2. FtM property values are multi-valued strings with a type. That is ideal for messy public data, but investigations over transactional data need typed decimals, timestamps with zone semantics and currency-qualified amounts to push aggregation down to the source.
3. FtM has no slot for per-field privacy classification or tipping-off sensitivity, which is the control surface for our PII vault.
4. The FtM maintainers have signalled another major model revision. Binding our core to a schema we do not govern creates change risk for every mapping a customer has approved.

What we keep from FtM: every CIM entity type declares an `ftm_schema` equivalent where one exists (Person, Organization, Company, BankAccount, Payment, Ownership, Directorship, Address, Sanction, Document), and the platform ships a bridge that converts in both directions. Screening and watchlist data arriving in FtM form (the format served by open sanctions-data APIs) is therefore mapped without customer effort.

Why not FIBO? It is a rigorous ontology, but adopting it requires an RDF/OWL stack and a level of modelling commitment that no investigations team needs. A non-engineer cannot review a mapping to FIBO. We reference it; we do not run on it.

Why not ISO 20022's business model? It describes messages and business components for payments and securities, not alerts, cases, evidence or networks. We borrow its role names and code sets so that a payments engineer recognises the fields immediately.

### 2.3 Authoring language: LinkML

**Judgement.** The CIM is authored as a LinkML schema.

**Fact.** LinkML is Apache-2.0, version 1.12.1 on [PyPI](https://pypi.org/project/linkml/), actively maintained ([repository](https://github.com/linkml/linkml)). It is a YAML modelling language with generators for JSON Schema, Pydantic, SQL DDL, documentation and others ([documentation](https://linkml.io/linkml/)).

Reasons: the schema is YAML that a data steward can read; one source generates the JSON Schema used to validate mapping files and view specs, the Pydantic classes used by the backend, the TypeScript types used by the UI (via JSON Schema), and the documentation site; custom annotations carry our classification tags; and class/slot URIs let us attach FIBO, ISO 20022 and FtM cross-references without an RDF runtime. LinkML is a build-time dependency only. If it were abandoned, the generated JSON Schema remains the contract.

---

## 3. Semantic-layer technology: evaluation and choice

"Semantic layer" is used in the BI world for metric definitions over a warehouse. Our need overlaps but is different: federated, read-only, record-level retrieval and aggregation across search indices, SQL stores, graph APIs and REST case systems, with classification-aware output.

| Technology | Verified status | Licence | Fit for our need | Decision |
|---|---|---|---|---|
| **dbt Semantic Layer / MetricFlow** | Relicensed to Apache-2.0 in October 2025 from v0.209.0; earlier versions were BSL and before that AGPL ([dbt Labs announcement](https://www.getdbt.com/blog/open-source-metricflow-governed-metrics), [repository](https://github.com/dbt-labs/metricflow)) | Apache-2.0 (current) | Strong metric definitions and join planning over SQL warehouses. Assumes a dbt project and SQL engines. No search-index or API sources, no record-level entity model | Not adopted. Watch |
| **Cube** | Active ([repository](https://github.com/cube-js/cube)) | Mixed Apache-2.0 / MIT by directory per secondary sources; GitHub reports no single licence `[UNVERIFIED]` | A server product with its own runtime, caching and API. BI-centric | Not adopted. A firm that already runs it can be reached through the SQL connector |
| **Malloy** | Active ([repository](https://github.com/malloydata/malloy)) | MIT per secondary source; GitHub reports no single licence `[UNVERIFIED]` | Elegant language for nested analytical queries. Node/TypeScript toolchain; new language for analysts to learn | Not adopted |
| **Open Semantic Interchange (OSI) / Apache Ossie (incubating)** | OSI v0.1 specification released January 2026 under Apache-2.0 ([Snowflake blog](https://www.snowflake.com/en/blog/open-semantic-interchanges-specs-finalized/)); moved to the Apache Incubator as Ossie ([proposal](https://cwiki.apache.org/confluence/spaces/INCUBATOR/pages/430408796/OssieProposal), [repository](https://github.com/apache/ossie)) | Apache-2.0 | A vendor-neutral interchange format for metrics, dimensions and relationships. Early (v0.x) | Not a dependency. Plan an **import path** post-v1: read a firm's existing OSI definitions as mapping hints. Watch |
| **Ibis** | 12.0.0 on [PyPI](https://pypi.org/project/ibis-framework/) | Apache-2.0 | Python dataframe API compiling to many SQL backends, built on sqlglot. No search-index backend. Adds a large API surface between our IR and the SQL | Not adopted in the core. Considered for the SQL connector's internals only |
| **Substrait** | Active; Python package 0.37.1 ([repository](https://github.com/substrait-io/substrait)) | Apache-2.0 | Cross-engine relational plan format. Producer/consumer coverage is uneven across engines `[UNVERIFIED for current DuckDB support level]` | Not adopted. Our IR is deliberately smaller. Keep the IR shaped so a Substrait emitter is possible later |
| **sqlglot** | 30.38.0 on [PyPI](https://pypi.org/project/sqlglot/) | MIT ([repository](https://github.com/tobymao/sqlglot)) | SQL parser, transpiler and optimiser for 20+ dialects, pure Python, with a typed AST | **Adopted**, for three jobs: (1) emit dialect-correct SQL from the IR, (2) parse and validate every SQL string as a single read-only `SELECT` before it leaves the platform, (3) parse the mapping expression language (section 7.2) |
| **DuckDB** | 2.0.1 on [PyPI](https://pypi.org/project/duckdb/) | MIT | In-process analytical engine; reads Parquet/Arrow; joins data from different sources locally | **Adopted** as the federation and analysis engine (baseline decision) |
| **LinkML** | See 2.3 | Apache-2.0 | Schema authoring | **Adopted** for the model definition |

**Decision (judgement).** Build a thin semantic layer of our own, made of four small, testable parts, on top of sqlglot, DuckDB and LinkML:

1. the CIM schema (LinkML);
2. mapping files (YAML, validated against a JSON Schema);
3. a canonical query IR (a closed set of read-only operators, section 10);
4. per-connector compilers (IR to SQL via sqlglot, IR to search DSL, IR to graph traversal, IR to REST calls).

The cost is that we maintain the IR and compilers. The benefit is that the read-only guarantee, classification propagation and evidence capture are properties of our own small code path rather than behaviours we hope a general BI engine preserves. The IR is intentionally far smaller than SQL: if a question cannot be expressed in it, the answer is a deterministic analysis in DuckDB over a retrieved handle, not a more powerful pushdown.

---

## 4. The Canonical Investigation Model (CIM)

### 4.1 Conventions

**Identifiers.** Every canonical object has an `id` of the form `<type>--<uuid>` (the STIX 2.1 pattern). For objects mapped from a source, the UUID is UUIDv5 over `(tenant, source_id, source_object_type, source_primary_key)`, so the same source record always yields the same canonical ID, across investigations and replays. Objects created by the platform (evidence items, indicator hits, resolved entities computed in-tool) use UUIDv7 (time-ordered).

**Envelope.** Every object carries a common envelope, separate from its business attributes:

| Envelope field | Meaning |
|---|---|
| `id`, `type`, `cim_version` | Identity and model version |
| `source.system`, `source.object`, `source.key` | Where it came from (connector instance, table/index/endpoint, primary key) |
| `source.mapping` | Mapping file ID and version that produced it |
| `source.retrieved_at`, `source.as_of` | When we read it; the business as-of time the source asserts, if any |
| `valid_from`, `valid_to` | Business validity of the object (bitemporal with `source.as_of`) |
| `confidence` | 0-100 where the source expresses one (STIX scale); null otherwise |
| `ext.<namespace>.*` | Customer or plugin extensions (section 6) |
| `unmapped` | Opaque bucket of source fields with no mapping, kept out of LLM context by default (OCSF pattern) |

**Field-level provenance.** Where an attribute can come from more than one source record (after entity resolution, or when a party has three addresses from three systems), values are held as *statements*: `(object id, attribute, value, source ref, first_seen, last_seen)`. This is the FtM 4 statement model. The simple object view presented to tools is a projection of statements; the UI's citation chips resolve to statements.

**Temporal model.** Three times are kept distinct and named consistently: `event_time` (when the business event happened, with original offset preserved), `booking_time`/`value_date` (accounting dates), `source.retrieved_at` (when the platform read it). Slowly changing attributes (address, risk rating, occupation) are statements with validity, so "what did the firm know on the alert date" is answerable. This matters for adjudication: a recommendation must not rely on information that post-dates the alert without saying so.

**Naming.** Lower snake case, dotted nesting, role prefixes reusing field sets (ECS style): `debtor.party_id`, `debtor.account_id`, `debtor.agent.bic`.

**Enumerations.** Closed lists with an `other` member and a sibling free-text `<field>_raw` holding the original source value (OCSF convention). The original value is never discarded.

**Money.** An amount is always a pair `(value: decimal(38,10), currency: ISO 4217 or digital-asset code)`. Normalised reporting-currency amounts are separate derived fields with the FX rate and rate source recorded (section 15).

### 4.2 Entity catalogue

Classification abbreviations in the tables are defined in section 5. Only key attributes are listed; the LinkML schema is the complete definition.

#### Party (abstract), Person, Organisation

| Attribute | Type | Class | Notes |
|---|---|---|---|
| `party_type` | enum: person, organisation, legal_arrangement, public_body, unknown | none | Retained for the LLM |
| `name.full`, `name.given`, `name.family`, `name.aliases[]`, `name.original_script` | string | direct_id | Tokenised before any non-T0 model |
| `identifiers[]` | list of `{scheme, value, issuer_country, valid_from, valid_to}` | direct_id | Schemes in 16.1 |
| `date_of_birth` / `incorporation_date` | date | quasi_id | Generalised to year or age band for T1/T2 |
| `nationalities[]`, `residence_country`, `incorporation_country` | ISO 3166-1 alpha-2 | quasi_id (retained) | Jurisdiction is analytically essential; retained by default policy |
| `occupation`, `industry_code` (`scheme`: NACE, SIC, NAICS) | string / code | quasi_id | |
| `legal_form`, `status` (active, dissolved, ...) | enum | none | Organisation |
| `pep_status`, `pep_role_category` | enum | sensitive | From screening/KYC |
| `customer_since`, `relationship_status`, `segment` | date / enum | none | Only where the party is a customer |
| `is_customer`, `is_employee` | boolean | sensitive (employee) | Drives ethical-wall and conflict rules |

`ftm_schema`: Person, Organization, Company, LegalEntity. `see_also`: FIBO legal person / natural person concepts.

#### KycProfile

A dated snapshot of what the firm knows and has assessed about a customer party.

| Attribute | Class | Notes |
|---|---|---|
| `party_id`, `profile_version`, `valid_from`, `valid_to`, `last_review_date`, `next_review_due` | none | Bitemporal |
| `risk_rating` (low/medium/high/prohibited + `_raw`), `risk_factors[]` | sensitive | |
| `expected_activity`: monthly volume and value bands, expected countries, expected counterparties, products, stated purpose of account | sensitive | The comparison baseline for most indicators |
| `source_of_wealth`, `source_of_funds` (category + narrative) | sensitive; narrative is free_text | |
| `employment`, `income_band`, `turnover_band` | quasi_id | Bands, not raw values, where the source allows |
| `beneficial_owners[]`, `controllers[]` | links to Relationship | |
| `cdd_level` (simplified, standard, enhanced), `edd_reasons[]` | sensitive | |
| `documents[]` | links to Document | |

#### Account

| Attribute | Class | Notes |
|---|---|---|
| `account_type` (current, savings, loan, card, securities, custody, wallet, nostro, vostro, internal, suspense, other) | none | |
| `identifiers[]`: IBAN, BBAN, sort code + number, PAN (must arrive truncated or tokenised from the source; raw PAN is rejected by the mapping validator), wallet address, internal ID | direct_id | |
| `currency`, `opened_date`, `closed_date`, `status` | none | |
| `servicing_institution` (BIC, LEI, name), `branch`, `country` | none / quasi_id | |
| `holders[]` | via Relationship (`holds_account`, with role: primary, joint, signatory, power_of_attorney, beneficial_owner) | | 
| `product_code`, `channel_set[]` | none | |

`ftm_schema`: BankAccount, CryptoWallet.

#### Instrument

| Attribute | Notes |
|---|---|
| `identifiers[]` (ISIN, CUSIP, SEDOL, FIGI, RIC, ticker + MIC, digital-asset identifier) | Not personal data |
| `asset_class`, `cfi_code` (ISO 10962), `issuer_party_id`, `currency`, `listing_venues[]` (MIC, ISO 10383) | |
| `liquidity_band`, `is_penny_stock`, `is_otc` | Derived reference attributes useful to market-abuse indicators |

#### Transaction (payment or ledger movement)

| Attribute | Class | Notes |
|---|---|---|
| `transaction_type` (credit_transfer, direct_debit, card_payment, cash_deposit, cash_withdrawal, cheque, internal_transfer, fx, securities_cash_leg, crypto_transfer, fee, reversal, other) | none | |
| `event_time`, `booking_time`, `value_date` | none (date-shift optional) | |
| `amount`, `amount_reporting` | none (banding optional per policy) | |
| `direction` relative to the subject account (in, out) | none | Derived at query time, not stored |
| `debtor.*`, `creditor.*`, `ultimate_debtor.*`, `ultimate_creditor.*` (each: `party_id`, `account_id`, `name_as_stated`, `address_as_stated`) | direct_id | ISO 20022 roles. `name_as_stated` is kept separate from the resolved party because the mismatch is itself evidence |
| `debtor.agent.*`, `creditor.agent.*`, `intermediary_agents[]` (BIC, LEI, name, country) | none | Institutions are not personal data; retained |
| `end_to_end_id`, `uetr`, `instruction_id`, `scheme` (e.g. SEPA, Faster Payments, Fedwire, SWIFT, card scheme, chain name) | none | |
| `purpose_code`, `category_purpose` (ISO 20022 external code sets) | none | |
| `remittance_information` | **free_text** | Highest leakage risk field. Always passes through NER redaction; withheld from T2 by default |
| `channel_id`, `device_id`, `ip_id`, `location_id` | links | |
| `status` (pending, booked, rejected, returned, recalled), `related_transaction_id` | none | Returns and recalls link to the original |
| `mcc`, `merchant_party_id` | none / direct_id | Card |
| `chain.tx_hash`, `chain.block_time`, `chain.asset` | none (public data) | Crypto |

`ftm_schema`: Payment.

#### Order, Execution (trade)

Covered in detail in section 14.

| Entity | Key attributes |
|---|---|
| **Order** | `order_id`, `client_order_id`, `original_client_order_id` (amend chain), `parent_order_id`, `instrument_id`, `side` (buy, sell, sell_short), `order_type`, `time_in_force`, `quantity`, `limit_price`, `stop_price`, `venue_mic`, `trader_party_id`, `client_party_id`, `account_id`, `desk`, `algo_id`, `capacity` (agency, principal), `created_time`, derived `state` |
| **OrderEvent** | `order_id`, `event_time` (nanosecond precision preserved as integer epoch-ns plus ISO string), `event_type` (new, replace, cancel, partial_fill, fill, reject, expire, trade_cancel, trade_correct), `resulting_state`, `leaves_qty`, `cum_qty`, `price`, `quantity`, `reason` |
| **Execution** | `execution_id`, `order_id`, `trade_time`, `price`, `quantity`, `venue_mic`, `counterparty_party_id`, `liquidity_flag` (maker/taker), `trade_id` (venue), `is_cross`, `is_off_book` |

#### SettlementInstruction, SettlementStatusEvent

| Entity | Key attributes |
|---|---|
| **SettlementInstruction** | `instruction_id`, `execution_ids[]`, `movement_type` (deliver, receive), `payment_type` (against_payment, free_of_payment), `instrument_id`, `quantity`, `settlement_amount`, `trade_date`, `intended_settlement_date`, `actual_settlement_date`, `delivering_party`, `receiving_party`, `place_of_settlement`, `safekeeping_account_id`, `ssi_id`, `ssi_changed_at`, `ssi_changed_by` |
| **SettlementStatusEvent** | `instruction_id`, `event_time`, `matching_status`, `settlement_status` (pending, failing, settled, partially_settled, cancelled), `reason_code` + `reason_code_raw`, `penalty_amount` |

#### Alert

The product's central input. Read from the TM platform; never modified.

| Attribute | Class | Notes |
|---|---|---|
| `alert_id` (source key), `source_system`, `created_time`, `alert_type` (transaction_monitoring, screening, fraud, market_abuse, kyc_trigger, manual_referral) | tipoff | |
| `scenario.id`, `scenario.name`, `scenario.version`, `scenario.typology_refs[]` | tipoff | The rule or model that fired |
| `score`, `score_scale`, `threshold`, `priority`, `score_features[]` | tipoff | Feature contributions if the TM platform exposes them |
| `subjects[]` (party/account IDs with role: focal, related) | tipoff | |
| `trigger_period` (`from`, `to`), `triggering_items[]` (transaction/order IDs) | tipoff | |
| `source_status`, `source_status_raw`, `assigned_group` | tipoff | Read-only reflection of the source workflow state |
| `prior_alert_ids[]` | tipoff | Alert history on the same subjects |

#### CaseRef (read reference only)

A pointer to a case in the firm's case manager. The platform does not own cases.

| Attribute | Notes |
|---|---|
| `case_id`, `source_system`, `case_type`, `opened_time`, `closed_time`, `source_status_raw` | All `tipoff` |
| `subjects[]`, `alert_ids[]` | |
| `outcome_category` (closed_no_action, escalated, reported, exited_relationship, other) + `_raw` | The label source for evaluation; `reported` is `sar_restricted` |
| `narrative` | free_text, `sar_restricted` where it relates to a filed report. Access requires the specific entitlement; withheld from all non-T0 models by default |
| `deep_link` | URL template back to the case in the source system for the human |

#### ScreeningHit

| Attribute | Notes |
|---|---|
| `hit_id`, `screened_party_id` or `screened_transaction_id`, `screening_time`, `list_source`, `list_entry_id`, `list_type` (sanctions, pep, adverse_media, internal_watchlist, other) | |
| `matched_name`, `matched_fields[]`, `match_score`, `match_algorithm`, `match_features` (name similarity, DOB match, country match) | The discriminating evidence for true/false match adjudication |
| `list_entry` (embedded snapshot: names, aliases, DOBs, nationalities, programmes, listing date) | Public data when from official lists; `ftm_schema` Sanction + Person/Organization |
| `prior_disposition` + `_raw`, `prior_disposition_time` | Read from source |

#### Document, AdverseMediaItem

| Entity | Key attributes |
|---|---|
| **Document** | `document_id`, `document_type` (identity, proof_of_address, corporate_registry, financial_statement, contract, invoice, bill_of_lading, correspondence, call_transcript, kyc_form, other), `title`, `language`, `created_time`, `received_time`, `about[]` (party/account/transaction links), `content_ref` (object-store pointer, never inline), `text_extract_ref`, `page_count`, `hash_sha256`, `ocr_confidence`. Content is `free_text` and treated as **untrusted input** for prompt-injection purposes |
| **AdverseMediaItem** | `item_id`, `publisher`, `publication_date`, `url`, `title`, `language`, `snippet_ref`, `mentioned[]` (party links with `match_confidence`), `categories[]` (financial_crime, corruption, sanctions, violent_crime, regulatory_action, other), `source_reliability` (A-F), `information_credibility` (1-6), `retrieved_at`. Content is `free_text`, untrusted, and may contain special-category or criminal-allegation data about named individuals |

The reliability/credibility pair follows the long-established intelligence grading convention (Admiralty code); it prevents the agent from weighing a tabloid rumour as a court record.

#### Device, Channel, IpAddress, Location, Address

| Entity | Key attributes | Class |
|---|---|---|
| **Channel** | `channel_type` (branch, atm, online, mobile, api, phone, agent, post) | none |
| **Device** | `device_id` (source fingerprint hash), `device_type`, `os`, `first_seen`, `last_seen` | quasi_id (online identifier) |
| **IpAddress** | `ip` (stored), `ip_prefix` (/24 or /48), `asn`, `geo_country`, `is_vpn_or_proxy`, `is_tor` | `ip` is direct_id; derived fields none |
| **Location** | `latitude`, `longitude`, `precision_m`, `country`, `admin_area`, `place_type` | quasi_id; coordinates rounded for T1/T2 |
| **Address** | ISO 20022 structured elements: `department`, `sub_department`, `street_name`, `building_number`, `building_name`, `floor`, `post_box`, `room`, `post_code`, `town_name`, `town_location_name`, `district_name`, `country_sub_division`, `country`; plus `address_lines[]` for hybrid/unstructured and `normalised_key` | direct_id except `country` and `town_name` (quasi_id) |

The Address shape deliberately mirrors the ISO 20022 postal address, because from November 2026 cross-border payment data increasingly arrives structured or hybrid ([Swift](https://www.swift.com/standards/iso-20022/iso-20022-faqs/iso-20022-removal-unstructured-address)); legacy data will remain unstructured for years, so `address_lines[]` is first-class.

#### Relationship (link)

Relationships are objects, not bare edges (STIX relationship object, FtM interval entities).

| Attribute | Notes |
|---|---|
| `relationship_type` | Controlled list: `holds_account`, `owns` (with `percentage`), `controls`, `directs`, `employs`, `family_of` (with `kind`), `associate_of`, `same_address_as`, `shares_identifier_with`, `shares_device_with`, `transacts_with` (derived, with aggregates), `guarantees`, `acts_for`, `parent_of` (LEI level 2), `resolved_as`, `related_to` (fallback) |
| `source_ref`, `target_ref` | Canonical IDs |
| `valid_from`, `valid_to` | |
| `basis` | `asserted` (stated in a source system), `documented` (supported by a Document), `derived` (computed by the platform, with `derivation` naming the analysis and parameters), `inferred_external` (produced by an external entity-resolution platform) |
| `confidence` | 0-100 |
| `evidence_ids[]` | Evidence items supporting the link |

The `basis` field is non-negotiable in the UI and in agent prompts: a derived link ("these two accounts share a device") must never be presented with the authority of an asserted one ("this person is a director").

#### ResolvedEntity and SourceRecord

See section 17. A `ResolvedEntity` groups several source `Party` (or `Account`, `Address`) records judged to be the same real-world thing. It has `resolved_by` (external platform connector, or in-tool resolver with version), `member_ids[]` each with `match_probability` and `match_reasons[]`, and `resolution_time`. Source records are never merged destructively; the resolved view is a projection.

#### IndicatorHit

Produced by the platform's deterministic indicator evaluation.

| Attribute | Notes |
|---|---|
| `indicator_id`, `indicator_pack`, `pack_version` | Pinning for replay |
| `subject_refs[]`, `window` (`from`, `to`) | |
| `outcome` (met, not_met, not_evaluable) and `not_evaluable_reason` (missing_field, insufficient_history, mapping_gap) | "Not evaluable" is reported, never silently treated as "not met" |
| `measured` (named values: counts, sums, ratios) and `thresholds` | |
| `evidence_ids[]` | The handles the measurement was computed from |
| `typology_refs[]`, `source_citations[]` | The published red-flag source for the indicator |

#### EvidenceItem

The unit of the evidence ledger (baseline decision 4; full treatment in `docs/agent-graphs.md`).

| Attribute | Notes |
|---|---|
| `id` (`EV-…` display form of `evidence--uuidv7`), `investigation_id` | |
| `kind` (record, record_set, aggregate, graph_result, document_span, indicator_hit, derived_table, external_lookup) | |
| `source.*`, `query` (canonical IR + compiled native query text), `connector_version`, `mapping_version` | Reproducibility |
| `retrieved_at`, `row_count`, `truncated` (bool), `sampling` (method, fraction, seed) | Honest about incompleteness |
| `content_hash` (SHA-256 over canonical serialisation), `snapshot_ref` (Parquet/JSON in object store) | Immutability and audit proof |
| `classification_max` | The highest classification of any field included |
| `summary` | The compact summary given to the LLM (section 12) |
| `parent_evidence_ids[]` | Derivation chain for derived tables and analyses |

### 4.3 Entity-relationship diagram

```mermaid
erDiagram
    PARTY ||--o{ KYC_PROFILE : "has (dated)"
    PARTY ||--o{ RELATIONSHIP : "source of"
    PARTY ||--o{ RELATIONSHIP : "target of"
    PARTY }o--o{ ADDRESS : "located at (statement)"
    RESOLVED_ENTITY ||--|{ PARTY : "groups source records"
    ACCOUNT }o--o{ PARTY : "held by (via relationship)"
    ACCOUNT ||--o{ TRANSACTION : "debtor account"
    ACCOUNT ||--o{ TRANSACTION : "creditor account"
    TRANSACTION }o--o| CHANNEL : "via"
    TRANSACTION }o--o| DEVICE : "from"
    TRANSACTION }o--o| IP_ADDRESS : "from"
    TRANSACTION }o--o| LOCATION : "at"
    INSTRUMENT ||--o{ ORDER : "for"
    PARTY ||--o{ ORDER : "trader / client"
    ACCOUNT ||--o{ ORDER : "booked to"
    ORDER ||--o{ ORDER_EVENT : "lifecycle"
    ORDER ||--o{ EXECUTION : "filled by"
    EXECUTION }o--o{ SETTLEMENT_INSTRUCTION : "settled by"
    SETTLEMENT_INSTRUCTION ||--o{ SETTLEMENT_STATUS_EVENT : "status history"
    SETTLEMENT_INSTRUCTION }o--o| TRANSACTION : "cash leg"
    ALERT }o--|{ PARTY : "subjects"
    ALERT }o--o{ ACCOUNT : "subjects"
    ALERT }o--o{ TRANSACTION : "triggering items"
    ALERT }o--o{ ORDER : "triggering items"
    CASE_REF ||--o{ ALERT : "contains"
    SCREENING_HIT }o--|| PARTY : "screened party"
    SCREENING_HIT }o--o| TRANSACTION : "screened payment"
    DOCUMENT }o--o{ PARTY : "about"
    DOCUMENT }o--o{ TRANSACTION : "supports"
    ADVERSE_MEDIA_ITEM }o--o{ PARTY : "mentions"
    INDICATOR_HIT }o--|{ EVIDENCE_ITEM : "computed from"
    INDICATOR_HIT }o--o{ ALERT : "evaluated for"
    RELATIONSHIP }o--o{ EVIDENCE_ITEM : "supported by"
    EVIDENCE_ITEM }o--o{ EVIDENCE_ITEM : "derived from"
```

### 4.4 Profiles

Borrowing OCSF's profile idea, optional attribute bundles are switched on per deployment so that the core stays small and the LLM's schema context stays short:

| Profile | Adds |
|---|---|
| `payments_iso20022` | Full agent chain, charges, regulatory reporting codes, structured remittance |
| `cards` | MCC, terminal, entry mode, 3-D Secure result, chargeback linkage |
| `markets` | Order, OrderEvent, Execution, Instrument, market-data reference handles |
| `settlement` | SettlementInstruction, SettlementStatusEvent, SSI history |
| `trade_finance` | Trade documents, goods description, HS code, vessel, ports, unit price |
| `crypto` | Chain identifiers, wallet clustering reference, exposure categories from an external analytics connector, IVMS 101 originator/beneficiary fields |
| `correspondent` | Nested-relationship attributes, respondent bank, cover-payment linkage |

---

## 5. Data-classification tags

Each canonical attribute carries four tags in the LinkML schema (as annotations). Mapping files may only make a field *more* restricted than the canonical default, never less (the validator enforces this); loosening requires a policy change under segregation of duties.

| Tag | Values | Drives |
|---|---|---|
| `pii` | `none`; `direct_id` (identifies a person alone: name, account number, national ID, email, phone, street address, IP); `quasi_id` (identifies in combination: DOB, postcode, occupation, employer, rare nationality); `free_text` (may contain anything) | Tokenisation (direct_id), generalisation (quasi_id), NER redaction (free_text) |
| `sensitivity` | `public`, `internal`, `confidential`, `restricted` | Which model tier may receive it; UI masking by role |
| `special_category` | `false` or one of the UK/EU GDPR Article 9 categories, plus `criminal_offence` (Article 10) | Never sent to T2; T1 only if policy explicitly permits; flagged in the UI. See [UK GDPR Art. 9 guidance](https://ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/lawful-basis/special-category-data/) and [criminal offence data guidance](https://ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/lawful-basis/criminal-offence-data/) |
| `tipoff` | `none`; `tipoff` (existence of alert, investigation, internal suspicion); `sar_restricted` (anything revealing that a report was or will be made) | Need-to-know access, export restrictions, exclusion from any output that could reach a customer-facing system; `sar_restricted` requires a specific entitlement and is excluded from narrative exports unless the user holds it |

Notes:

- Adverse-media text and case narratives routinely contain criminal-allegation data. They default to `special_category: criminal_offence`, `pii: free_text`.
- Classification propagates through analysis: a derived table's `classification_max` is the maximum of its inputs; an aggregate over at least *k* distinct parties (default k=10, configurable) may be down-classified to `quasi_id`/`none` by policy. Small-cell aggregates are not down-classified.
- The legal characterisation of each tag is the deploying firm's decision. **Needs professional review.**

---

## 6. Extension mechanism, versioning and compatibility

### 6.1 Extension rules

1. **Namespaced custom fields.** Any object may carry `ext.<namespace>.<field>`. Namespaces are registered in the deployment's extension registry (reverse-DNS style, e.g. `ext.com_examplebank.relationship_manager_code`). Core names never contain a namespace; extensions always do. Collision is therefore impossible (OCSF extension discipline).
2. **Every extension field must declare** type, description, all four classification tags and, optionally, which canonical concept it refines. An undeclared extension field is rejected at mapping validation. There is no "unclassified" state; the default is the most restrictive.
3. **Custom entity types** are declared in an extension schema file (LinkML) that `is_a` an existing core class or the abstract `InvestigationObject`. They receive the common envelope automatically.
4. **Custom relationship types and enum values** are added under the namespace (`ext.com_examplebank:introducer_of`). Core analysis functions treat unknown relationship types as `related_to`.
5. **Profiles and extensions are advertised to the LLM** only when relevant to the active investigation type, to keep the schema context compact.
6. **Promotion path.** An extension used by several deployments can be proposed for the core through the public change process; when promoted, an automatic alias keeps old mappings working for one major version.

### 6.2 Versioning

| Artefact | Scheme | Compatibility rule |
|---|---|---|
| CIM core | SemVer | Minor: add optional attributes, enum values, classes. Major: rename/remove/retype, or any classification default becoming *less* restrictive. Patch: documentation |
| Extension schemas | SemVer per namespace | Same rules, owned by the namespace owner |
| Mapping files | Monotonic integer version + content hash; each declares the CIM range it targets (`cim: ">=1.2 <2.0"`) | A mapping is immutable once approved. Change produces a new version through the approval workflow |
| Canonical query IR | SemVer | Connectors declare the IR versions they compile |
| Analysis library | SemVer per function | Function results record function version; a behaviour change is a major bump |

A recommendation record pins: CIM version, extension versions, every mapping version touched, IR version, connector versions, analysis-function versions. Replay loads exactly those.

**Deprecation.** A deprecated core attribute remains readable for one full major version with a validator warning. A migration tool rewrites mapping files mechanically where the change is a rename; the rewritten mapping still goes through approval (with a "mechanical migration" fast path showing the diff).

---

## 7. Mapping files

### 7.1 Structure

One YAML file per (connector instance, source object). It declares:

- `source`: connector instance, object (index pattern, table, view, endpoint), primary key, incremental/time field, partition hints;
- `target`: canonical entity and profile(s);
- `fields`: canonical attribute to source expression;
- `enums`: source value to canonical enum maps;
- `identifiers`: scheme normalisation;
- `links`: how to form references to other canonical objects (join keys);
- `classification_overrides`: restrict-only;
- `capabilities`: which IR operators can be pushed down for this object (filter on which fields, sort, aggregate, text search);
- `limits`: source-specific caps (max window, max page size, rate);
- `tests`: assertions run in CI and before approval;
- `approval`: filled by the workflow, not by hand.

Mapping files contain **no credentials and no hostnames**. They reference a connector instance by logical name; the instance resolves secret references at runtime (see `docs/security-secrets.md`).

### 7.2 The expression language

**Judgement.** Use a restricted scalar-SQL subset, parsed with sqlglot and validated against an allow-list, rather than a general templating language or embedded Python.

Why this and not CEL (Common Expression Language, available for Python as `cel-python`, Apache-2.0, [repository](https://github.com/cloud-custodian/cel-python))? CEL is a sound, non-Turing-complete choice and is our fallback. Scalar SQL wins on three points: data stewards already read it; the same expression can be **pushed down** into a SQL source or executed unchanged in DuckDB after retrieval from a non-SQL source; and we already depend on sqlglot. The cost is that we must own the allow-list rigorously.

Rules enforced by the validator on the parsed AST:

- a single scalar expression: no `SELECT`, no subquery, no table reference, no window or aggregate function, no semicolon;
- column references only to declared source fields of the same record (dotted paths for nested documents);
- functions from a fixed allow-list only: `coalesce`, `nullif`, `case`, `cast`/`try_cast` to a fixed type list, `trim`, `upper`, `lower`, `substr`, `replace`, `regexp_extract` and `regexp_replace` (with a regex complexity limit and a linear-time engine), `concat`, `split_part`, `length`, arithmetic, comparison, boolean operators, `strptime`/`strftime` with literal formats, `at_time_zone`, `epoch_ms`, `round`, `abs`, plus platform functions `normalise_identifier(scheme, value)`, `minor_units_to_decimal(value, currency)`, `enum_map(name, value)`, `hash_ref(value)`;
- no user-defined functions, no network, file or environment access (none exist in the allow-list);
- static typing: the expression's inferred type must match the canonical attribute's type.

### 7.3 Example: search-index source (payments)

Illustrative only. Names are invented.

```yaml
apiVersion: mapping/v1
kind: SourceMapping
metadata:
  id: payments-search-index
  description: Outbound and inbound payments held in the search-index store
  cim: ">=1.0 <2.0"
  profiles: [payments_iso20022]
source:
  connector: search-primary            # logical connector instance; no host or secret here
  class: search-index
  object:
    index_pattern: "payments-*"        # read alias or pattern
    time_field: "booking_ts"
    time_partitioning: monthly         # planner prunes indices by window
    primary_key: "payment_ref"
    routing_field: "debtor_acct_no"    # optional pushdown hint
  nested_paths: ["agents"]
target:
  entity: Transaction
fields:
  transaction_type:   "enum_map('pay_type', pay_type)"
  event_time:         "at_time_zone(strptime(created_local, '%Y-%m-%dT%H:%M:%S'), 'Europe/London')"
  booking_time:       "cast(booking_ts as timestamptz)"
  value_date:         "cast(value_dt as date)"
  amount.value:       "minor_units_to_decimal(amt_minor, ccy)"
  amount.currency:    "upper(trim(ccy))"
  debtor.name_as_stated:    "dbtr.nm"
  debtor.address_as_stated: "concat(dbtr.adr_line1, ' ', dbtr.adr_line2)"
  debtor.agent.bic:         "normalise_identifier('bic', dbtr_agt_bic)"
  creditor.name_as_stated:  "cdtr.nm"
  creditor.agent.bic:       "normalise_identifier('bic', cdtr_agt_bic)"
  creditor.agent.country:   "substr(normalise_identifier('bic', cdtr_agt_bic), 5, 2)"
  end_to_end_id:      "e2e_id"
  uetr:               "lower(uetr)"
  scheme:             "enum_map('scheme', clearing_sys)"
  purpose_code:       "nullif(trim(purp_cd), '')"
  remittance_information: "rmt_inf"
  status:             "enum_map('pay_status', sts)"
  ext.com_examplebank.booking_branch: "branch_cd"
enums:
  pay_type:
    CT: credit_transfer
    DD: direct_debit
    INT: internal_transfer
    CSH_DEP: cash_deposit
    CSH_WDL: cash_withdrawal
    _default: other                    # raw value preserved in transaction_type_raw
  scheme:
    FPS: faster_payments
    SEPA_CT: sepa_credit_transfer
    SWIFT: swift_cross_border
    _default: other
  pay_status:
    BOOK: booked
    PDNG: pending
    RJCT: rejected
    RTRN: returned
    _default: other
identifiers:
  - attribute: debtor.account_id
    link_to: Account
    scheme_expr: "case when length(dbtr_acct_no) > 14 then 'iban' else 'uk_sortcode_account' end"
    value_expr:  "normalise_identifier(case when length(dbtr_acct_no) > 14 then 'iban' else 'uk_sortcode_account' end, dbtr_acct_no)"
  - attribute: creditor.account_id
    link_to: Account
    scheme_expr: "'iban'"
    value_expr:  "normalise_identifier('iban', cdtr_acct_no)"
links:
  - attribute: debtor.party_id
    link_to: Party
    via: { mapping: customers-sql, match: { "identifiers[scheme=internal_customer_id].value": "dbtr_cust_id" } }
    optional: true                     # counterparties outside the firm have no party record
classification_overrides:              # may only restrict
  remittance_information: { sensitivity: restricted }
  ext.com_examplebank.booking_branch: { pii: none, sensitivity: internal, special_category: false, tipoff: none }
capabilities:
  filter:
    term:  [debtor.account_id, creditor.account_id, status, scheme, amount.currency, uetr, end_to_end_id]
    range: [booking_time, value_date, amount.value]
    text:  [remittance_information, debtor.name_as_stated, creditor.name_as_stated]
  sort: [booking_time, amount.value]
  aggregate:
    group_by: [creditor.agent.country, scheme, amount.currency, creditor.account_id]
    date_histogram: [booking_time]
    metrics: [count, sum, min, max, avg, approx_distinct, percentiles]
  pagination: search_after_with_pit    # consistent deep pagination
limits:
  max_window_days: 1830
  max_page_size: 5000
  max_rows_per_request: 250000
  rate_per_second: 5
tests:
  - name: amounts are positive
    assert: "amount.value > 0"
    tolerance: 0.001                   # fraction of sampled rows allowed to fail
  - name: currency is ISO 4217
    assert_in_codelist: { field: amount.currency, codelist: iso4217 }
  - name: booking time not in the future
    assert: "booking_time <= now() + interval 1 day"
  - name: uetr format
    assert_regex: { field: uetr, pattern: "^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$", when_present: true }
  - name: unmapped enum rate
    max_default_rate: { enum: pay_type, rate: 0.02 }
approval:                              # written by the workflow
  status: approved
  version: 7
  content_hash: "sha256:…"
  proposed_by: "llm-assisted (model and prompt versions recorded in audit)"
  reviewed_by_role: data-steward
  approved_by_role: connector-owner
  approved_at: "2026-11-30T10:12:00Z"
```

### 7.4 Example: SQL source (customers and KYC)

```yaml
apiVersion: mapping/v1
kind: SourceMapping
metadata:
  id: customers-sql
  description: Customer master and current KYC attributes from the reporting replica
  cim: ">=1.0 <2.0"
source:
  connector: warehouse-replica         # read-only role on a read replica
  class: sql
  dialect: postgres                    # sqlglot dialect used for emission and validation
  object:
    relation: "kyc_reporting.v_customer_current"   # prefer views owned by the data team
    primary_key: "cust_id"
    updated_field: "last_modified_ts"
  joins:                               # declared, never free-form
    - alias: addr
      relation: "kyc_reporting.v_customer_address"
      on: "addr.cust_id = base.cust_id and addr.is_current"
      cardinality: many_to_one
target:
  entity: Party
fields:
  party_type:          "case when base.cust_type = 'I' then 'person' when base.cust_type in ('C','P') then 'organisation' else 'unknown' end"
  name.full:           "case when base.cust_type = 'I' then concat(trim(base.forename), ' ', trim(base.surname)) else trim(base.legal_name) end"
  name.given:          "nullif(trim(base.forename), '')"
  name.family:         "nullif(trim(base.surname), '')"
  date_of_birth:       "case when base.cust_type = 'I' then cast(base.birth_dt as date) end"
  incorporation_date:  "case when base.cust_type <> 'I' then cast(base.incorp_dt as date) end"
  residence_country:   "upper(base.res_ctry_iso2)"
  nationalities:       "split(upper(base.nationality_list), ';')"
  occupation:          "base.occupation_desc"
  industry_code.value: "base.sic_code"
  industry_code.scheme: "'uk_sic_2007'"
  pep_status:          "enum_map('pep', base.pep_flag)"
  customer_since:      "cast(base.onboard_dt as date)"
  relationship_status: "enum_map('rel_status', base.status_cd)"
  is_customer:         "true"
  is_employee:         "base.staff_flag = 'Y'"
  address.street_name: "addr.street"
  address.building_number: "addr.house_no"
  address.post_code:   "upper(replace(addr.postcode, ' ', ''))"
  address.town_name:   "addr.town"
  address.country:     "upper(addr.ctry_iso2)"
identifiers:
  - attribute: identifiers
    scheme_expr: "'internal_customer_id'"
    value_expr:  "cast(base.cust_id as varchar)"
  - attribute: identifiers
    scheme_expr: "'lei'"
    value_expr:  "normalise_identifier('lei', base.lei)"
    when: "base.lei is not null"
  - attribute: identifiers
    scheme_expr: "'gb_company_number'"
    value_expr:  "normalise_identifier('gb_company_number', base.reg_no)"
    when: "base.cust_type = 'C' and base.reg_ctry = 'GB'"
derived_entities:
  - entity: KycProfile
    key: "concat(cast(base.cust_id as varchar), ':', cast(base.kyc_version as varchar))"
    fields:
      party_id:            "@self"
      valid_from:          "cast(base.kyc_effective_dt as date)"
      risk_rating:         "enum_map('risk', base.risk_band)"
      cdd_level:           "enum_map('cdd', base.dd_level)"
      last_review_date:    "cast(base.last_review_dt as date)"
      next_review_due:     "cast(base.next_review_dt as date)"
      expected_activity.monthly_value_band: "base.exp_turnover_band"
      expected_activity.countries:          "split(upper(base.exp_countries), ';')"
      source_of_funds.category:             "base.sof_category"
      source_of_funds.narrative:            "base.sof_text"
enums:
  pep:        { Y: pep, N: not_pep, R: relative_or_close_associate, _default: unknown }
  rel_status: { A: active, D: dormant, C: closed, X: exited, _default: other }
  risk:       { "1": low, "2": medium, "3": high, "9": prohibited, _default: other }
  cdd:        { S: simplified, N: standard, E: enhanced, _default: other }
classification_overrides:
  occupation: { special_category: false, sensitivity: confidential }
  is_employee: { sensitivity: restricted }
capabilities:
  filter:
    term:  ["identifiers.value", residence_country, pep_status, relationship_status]
    range: [customer_since]
    prefix: [name.family]
  sort: [customer_since]
  aggregate: { group_by: [residence_country, relationship_status], metrics: [count] }
  pagination: keyset                   # on primary key
limits:
  statement_timeout_ms: 20000
  max_rows_per_request: 50000
  require_predicate_on: ["identifiers.value", name.family]   # forbids unfiltered scans of the customer table
tests:
  - name: one row per customer
    assert_unique: [ "identifiers[scheme=internal_customer_id].value" ]
  - name: person has DOB
    assert: "party_type <> 'person' or date_of_birth is not null"
    tolerance: 0.01
  - name: country codes valid
    assert_in_codelist: { field: residence_country, codelist: iso3166_alpha2 }
  - name: LEI checksum
    assert_valid_identifier: { scheme: lei, when_present: true }
```

Points to note. `joins` are declared and of known cardinality; there is no free-form SQL anywhere in a mapping. `require_predicate_on` lets the source owner forbid broad scans. `derived_entities` lets one wide source row populate two canonical entities. The SQL emitted at runtime is generated from the IR and this mapping, then re-parsed by sqlglot and rejected unless it is exactly one `SELECT` over allow-listed relations (defence in depth alongside read-only database credentials; see `docs/plugin-framework.md`).

---

## 8. LLM-assisted schema discovery

Mapping by hand is the main adoption cost. An LLM can draft most of a mapping, but a wrong mapping silently corrupts every later conclusion, so a named human approves each one and automated tests run before and after approval.

The pipeline itself (read-only verification of the connection, deterministic profilers, entity-type and code-list inference, the proposal step, privacy controls during discovery, the review screens, activation and re-discovery) is specified in [self-discovery.md](self-discovery.md). This document owns the mapping file format and the checks a mapping must pass. The contract between the two is:

| Step | Owner | What this document requires |
|---|---|---|
| Discover and profile | self-discovery.md | Profiling runs inside the connector's trust boundary on a bounded sample. The profile handed to the model contains statistics and value shapes. Real values of PII-shaped fields are not included unless policy allows a T0 (in-perimeter) model |
| Propose | self-discovery.md | Output is a mapping YAML in the format of section 7, produced by structured output, with a rationale and confidence per field, a list of unmapped source fields and a list of unfilled canonical attributes. The proposal step has no tools |
| Static validation | this document, 9.1 | JSON Schema, expression allow-list, type inference, classification overrides restrict-only, every extension field fully classified |
| Dry run | this document, 9.1 | The proposal is executed on a fresh sample (different seed) in DuckDB. Mapping tests and semantic probes run. Coverage metrics are produced per canonical attribute |
| Review and approval | self-discovery.md | Reviewer and approver are different people. The audit record keeps the proposal, the edits, model and prompt versions, test results and both identities |
| Publish | this document, 6.2 | The mapping becomes an immutable version. Running investigations stay pinned to the version they started with unless the analyst refreshes |
| Drift | self-discovery.md, with 9.2 here | A drift event marks the mapping `degraded`. Tools that depend on affected attributes return `not_evaluable` with the reason |

Three caveats belong here because they shape the mapping format.

Field names and source comments are sent to the model. They sometimes carry sensitive business information and they are untrusted text for prompt-injection purposes. The format therefore has no field that the proposal step can use to cause an action: its only output is a document that fails validation or goes to a human.

Value shapes can leak in rare cases, for example a format used by a single customer. Top-k values are suppressed for any field with a high distinct ratio or a PII-shaped score above threshold.

Models are reliable on obvious fields and unreliable on look-alike semantics: booking date against value date, debtor against creditor when the source says "from/to" relative to the customer, amount sign conventions, minor against major units. Section 9.1 has a specific probe for each of these. **Judgement:** expect 70-90% of fields to be proposed correctly on well-named schemas and far fewer on cryptic legacy ones. This is an estimate to be measured in Phase 0.

---

## 9. Mapping validation, data quality and lineage

### 9.1 Checks

| Layer | Checks | When |
|---|---|---|
| Static | Schema validity; allow-listed expressions; types; classification restrict-only; all referenced enums and links defined; declared capabilities consistent with connector class | On save, in CI for mappings kept in git |
| Semantic probes | Debit/credit orientation (sum of signed amounts per account approximates balance movement where balances exist); minor-unit sanity (median amount within plausible range for currency; JPY and KWD exponent handled); booking vs value date ordering; timezone plausibility (hour-of-day histogram peaks in business hours for branch channels); currency/amount co-nullity | Dry run, and nightly |
| Completeness | Non-null rate per canonical attribute against a declared minimum; row-count reconciliation against a source-provided control total where available | Dry run, nightly |
| Validity | Code-list membership (ISO 3166, ISO 4217, ISO 10383 MIC); identifier check digits (IBAN mod 97, LEI ISO 7064 mod 97-10, ISIN Luhn); date ranges | Dry run, nightly |
| Uniqueness and referential | Primary key uniqueness; link resolution rate; orphan rate | Dry run, nightly |
| Timeliness | Lag between latest source `event_time` and now, against a declared freshness SLA | Continuous |
| Drift | See [self-discovery.md](self-discovery.md), re-discovery and schema drift | Scheduled |

**Tooling (judgement).** Express checks as DuckDB SQL assertions generated from the `tests` block; this needs no extra dependency. `pandera` (MIT, [PyPI](https://pypi.org/project/pandera/)) is an acceptable addition for dataframe-level contracts. Great Expectations (Apache-2.0) is heavier than we need.

### 9.2 Data-quality status is a first-class input to reasoning

Each mapping exposes a machine-readable quality status per attribute (`ok`, `degraded`, `failing`, `unknown`). The agent's tool results carry the status of every attribute used. The adjudication graph's deterministic guardrail refuses a `CLOSE_FALSE_POSITIVE` recommendation when an attribute required by the relevant indicator pack is `failing` or `unknown`; it must return `INSUFFICIENT_EVIDENCE` with the reason. A confident "no suspicion" built on a broken feed is the most dangerous failure mode of the product.

### 9.3 Lineage (BCBS 239 alignment)

BCBS 239 expects accuracy, completeness, timeliness and adaptability of risk data, with documented lineage and reconciliation ([principles](https://www.bis.org/publ/bcbs239.pdf)). It is addressed to banks' risk-data aggregation, not to this tool specifically; the deploying firm decides whether financial-crime data is in its BCBS 239 scope. **Needs professional review.** What the design contributes:

| BCBS 239 theme | Design feature |
|---|---|
| Accuracy and integrity | Typed model; validation suite; original raw values preserved; content hash on every evidence item |
| Completeness | Completeness metrics per attribute; `truncated` and `sampling` flags on every result; `not_evaluable` rather than silent omission |
| Timeliness | Freshness SLA per mapping; `retrieved_at` and `as_of` on every object |
| Adaptability | Config-only mappings; extension mechanism |
| Lineage | Value to statement to source record to mapping version to compiled native query to connector version, all navigable from a citation chip |
| Governance | Two-person approval; immutable versions; audit trail of proposals and edits |

Lineage can additionally be emitted in OpenLineage format for firms with a data catalogue `[UNVERIFIED: OpenLineage current version and facets not checked for this document]`.

---

## 10. Query planning

### 10.1 The canonical query IR

A small, closed, typed algebra. Tools never accept SQL or native DSL from the LLM; they accept IR (as structured tool arguments) or named analysis calls.

| Operator | Meaning |
|---|---|
| `Scan(entity, profile?)` | Start from a canonical entity |
| `Filter(predicate)` | Boolean tree of `eq`, `in`, `range`, `prefix`, `exists`, `text_match`, `geo_within`, over canonical attributes only |
| `Project(attributes)` | Column selection; default projection excludes `free_text` and `unmapped` |
| `Link(relationship or declared link, direction)` | Follow a declared link to another entity (bounded fan-out) |
| `Aggregate(group_by, metrics)` | `count`, `sum`, `min`, `max`, `avg`, `approx_distinct`, `quantiles`, `date_histogram`, `top_k` |
| `Sort(keys)`, `Limit(n)`, `Page(cursor)` | |
| `Sample(method, size, seed, strata?)` | Section 11.2 |
| `Traverse(seed_ids, edge_types, max_depth, max_nodes, filters)` | Graph expansion, for graph-capable connectors or the local graph |
| `TimeWindow(from, to)` | Mandatory on event entities; the planner rejects unbounded scans |

There is no operator for mutation, DDL, procedure invocation, arbitrary function call, or raw native passthrough. That absence is a control, and the IR's JSON Schema is part of the audit evidence that write operations are inexpressible.

### 10.2 Planning pipeline

```mermaid
flowchart LR
    T[Tool call: IR or named analysis] --> V[Validate IR against CIM and caller entitlements]
    V --> P[Policy check: purpose, case need-to-know, ethical walls, field classification]
    P --> R[Resolve entity to mappings: which sources hold it]
    R --> C[Capability match: split into pushdown fragment and local residual]
    C --> E[Estimate cost and size: source count or explain]
    E -->|over budget| N[Refuse or downgrade: aggregate-only, sample, ask to narrow]
    E -->|within budget| X[Compile per connector: SQL via sqlglot, search DSL, traversal, REST]
    X --> Q[Native query re-validated read-only; executed by connector with read-only credentials]
    Q --> M[Materialise Arrow or Parquet into the investigation DuckDB workspace]
    M --> L[Local residual: joins, transforms, non-pushable filters in DuckDB]
    L --> S[Evidence item written; summary computed; handle returned]
```

1. **Validation and entitlement.** Unknown attributes, missing time window, or attributes the caller may not see are rejected with a structured error the agent can act on.
2. **Source resolution.** One entity may be served by several mappings (payments in the search index for the last 13 months, in the warehouse before that). The planner unions them using each mapping's declared coverage window, with a deterministic de-duplication key.
3. **Capability split.** For each source, the planner pushes down the largest sub-plan the mapping's `capabilities` allow: filters and time pruning first, then projection, then aggregation, then sort/limit. The rest becomes a local residual in DuckDB. Mapping expressions that are pure functions of pushable fields are inverted where trivially possible (an `upper()` on an equality filter); otherwise the filter is applied locally and the planner tightens with a coarser pushable predicate where one exists.
4. **Cross-source joins.** Always local, in DuckDB, never by asking one source to reach another. The planner uses a semi-join strategy: fetch the smaller side, then push its keys down as an `in` filter to the larger side in batches (bounded by `max_in_list`), which keeps extracts small. Fan-out is bounded by declared link cardinality.
5. **Cost estimation.** Before fetching rows, the planner asks the connector for a cheap estimate: a `count` with the same filter on search indices; `EXPLAIN` row estimates on SQL sources (not `EXPLAIN ANALYZE`, which executes); cached statistics from the profiler otherwise. The estimate is compared with budgets (section 11.1).
6. **Compilation and re-validation.** SQL is emitted from the IR through sqlglot in the mapping's dialect with bound parameters (never string interpolation of values), then parsed again and required to be exactly one `SELECT` statement touching only relations declared in mappings, with no function outside a per-dialect allow-list. Search-DSL output is built as a structure and checked to contain only query, aggregation, sort, source-filter and pagination keys (no scripts, no update-by-query endpoints; the connector only ever calls search/count/get endpoints).
7. **Materialisation.** Results stream as Arrow record batches into Parquet files in the investigation's workspace (object store, encrypted, scoped by investigation ID) and are registered as DuckDB views. Mapping transforms that were not pushed down run here.
8. **Evidence.** The IR, compiled native query text, parameters, connector and mapping versions, row count, truncation/sampling flags and content hash are written to the evidence ledger before the handle is returned.

### 10.3 Named query templates

Most agent retrievals are instances of a small number of shapes. Shipping them as named, parameterised templates (transactions for account in window; counterparties of account with aggregates; alerts on party; screening hits for party; orders for trader and instrument in window; settlement instructions for execution set) reduces LLM error, makes plans cacheable and gives validators a fixed set of high-value paths to test against every connector in the contract test kit.

---

## 11. Result limits, sampling, pagination, caching

### 11.1 Budgets

Defaults, all configurable per tenant, connector and role. They are starting points to be tuned in Phase 0, not measured optima.

| Limit | Default | Behaviour on breach |
|---|---|---|
| Rows materialised per tool call | 250,000 | Planner refuses and offers: narrow window, aggregate-only, or sample |
| Rows materialised per investigation workspace | 20 million / 5 GB Parquet | Oldest non-pinned extracts evicted; evidence snapshots are never evicted |
| Rows returned inline to the LLM | 0 by default; up to 20 exemplar rows on explicit request, tokenised | Hard cap |
| Summary size to the LLM | 1,500 tokens per handle | Summary truncated by priority order |
| Source query timeout | 30 s interactive, 10 min background | Cancelled at the source where the connector supports cancellation |
| Concurrent queries per source | 4 | Queued |
| Graph traversal | depth 3, 2,000 nodes, 10,000 edges, per-node fan-out cap 200 | Truncated with `truncated: true` and the list of capped nodes |
| Time window on event entities | Mandatory; max 5 years unless role permits | Rejected |

Truncation is never silent: the handle, the summary, the UI and any narrative state it.

### 11.2 Sampling and its caveats

Sampling is for *understanding shape*, never for concluding absence.

| Method | Use | Caveat |
|---|---|---|
| Uniform random (seeded; reservoir in DuckDB or source-side random sort where pushable) | Distribution estimates on very large sets | Rare events are missed. A typology involving 5 transactions in 2 million has a negligible chance of appearing in a 10,000-row sample |
| Stratified by time bucket, counterparty, channel or amount band | Preserve small strata | Estimates need re-weighting; the summary reports weights |
| Top-k by amount / most recent k | "Show me the biggest / latest" | Not a sample; biased by construction. Labelled as such |
| Head (first page) | Quick look | Order-dependent and unrepresentative. Never used for statistics; the summariser refuses to compute distribution stats over a head |
| Systematic by key hash (`hash(pk) mod n = 0`) | Reproducible, pushable, consistent across joins (the same parties are sampled in both tables) | Fine for uniform keys; verify key distribution |

Rules enforced by the platform, not left to the LLM:

1. **Aggregates are computed on the full filtered population** by pushdown or full local scan, never extrapolated from a sample, when they are used as indicator inputs. If the full population cannot be scanned within budget, the indicator returns `not_evaluable: over_budget`.
2. A recommendation to close an alert may not cite sample-derived evidence as support for the *absence* of activity. The citation checker treats any evidence item with `sampling` set as inadmissible for negative claims.
3. Approximate metrics (`approx_distinct`, t-digest quantiles) are labelled approximate with their error bound in the summary.
4. Seeds are recorded so samples are reproducible on replay, with the caveat that the underlying data may have changed; the stored snapshot is the reproducible artefact.

### 11.3 Pagination

| Connector class | Mechanism | Note |
|---|---|---|
| Search index | Point-in-time context plus `search_after` on a deterministic sort with a tiebreaker | Avoids deep `from/size` paging and gives a consistent view across pages |
| SQL | Keyset pagination on primary key or (time, key) | No `OFFSET` |
| REST (TM alert feed, case manager) | Whatever the API provides (cursor, page token), wrapped in the SDK's opaque cursor type | Connector declares whether paging is snapshot-consistent; if not, the evidence item records `consistency: best_effort` |
| Graph | Frontier-based expansion with explicit budgets | |

UI grids page over the local Parquet/DuckDB materialisation (or DuckDB-WASM in the browser for modest sizes), not over the source, so sorting and filtering in the grid never issue new source queries unless the analyst asks to widen the extract.

### 11.4 Caching and freshness

| Cache | Scope and key | TTL / invalidation |
|---|---|---|
| Schema and profile cache | Per connector object | 24 h, or on drift event |
| Plan cache | `(IR hash, mapping versions)` | Until mapping version changes |
| Result cache | **Per investigation**, keyed by `(IR hash, mapping versions, connector instance, entitlement fingerprint)` | Reference data 24 h; KYC 1 h; transactions older than T-2 days until investigation close; recent transactions, alerts, case status 5 min; all configurable per mapping (`freshness` block) |
| Evidence snapshots | Immutable, per investigation | Retention policy, not TTL |

Design choices:

- **No cross-investigation result cache by default.** Sharing cached customer data across investigations would undermine case-level need-to-know and ethical walls. Reference data (instruments, institution directories, public lists) is the exception.
- **Entitlement fingerprint in the key**, so a cache hit can never return data the caller could not have fetched.
- Every result carries `retrieved_at`; the UI shows data age and offers refresh. Refresh creates a *new* evidence item; the old one remains, so a recommendation's evidence is stable even if the source later changes.
- For adjudication, the triage graph refreshes alert status and any evidence older than a configurable age before producing a recommendation, so the analyst is not shown advice on an alert a colleague closed ten minutes ago.

---

## 12. The handle + summary pattern

### 12.1 What a tool returns

No tool returns a row set to the LLM. Every data tool returns:

```yaml
handle: "EV-01JF3K…"                 # evidence item ID; also a DuckDB view name in the workspace
kind: record_set
entity: Transaction
row_count: 18432
truncated: false
sampling: null
data_quality: { amount.value: ok, creditor.agent.country: ok, remittance_information: degraded }
classification_max: { pii: free_text, sensitivity: restricted, tipoff: none }
schema:                              # canonical attribute, type, null rate
  - { name: booking_time, type: timestamptz, null_rate: 0.0 }
  - { name: amount.value, type: decimal, null_rate: 0.0 }
  - { name: creditor.account_id, type: ref<Account>, null_rate: 0.02 }
time:
  range: ["2025-12-01", "2026-11-30"]
  histogram: { bucket: month, counts: [812, 790, 845, 901, 1502, 3120, 2980, 1433, 1210, 1650, 1689, 1500] }
numeric:
  amount.value: { currency_mix: { GBP: 0.91, EUR: 0.07, USD: 0.02 }, reporting_ccy: GBP,
                  min: 1.00, p25: 240.00, p50: 950.00, p75: 4800.00, p95: 9400.00, p99: 9900.00, max: 48000.00,
                  sum: 61240311.20 }
categorical:
  direction: { out: 0.58, in: 0.42 }
  scheme: { faster_payments: 0.83, swift_cross_border: 0.11, other: 0.06 }
  creditor.agent.country: { top: [[GB, 0.84], [AE, 0.06], [TR, 0.04], [HK, 0.03]], distinct: 14 }
top_k:
  creditor.account_id: [["ACCT_Q", 412, 3890000.00], ["ACCT_R", 377, 3560100.00], ["ACCT_S", 12, 96000.00]]
notable:                             # deterministic detectors, not LLM opinion
  - { detector: threshold_clustering, detail: "31% of outgoing amounts fall within 5% below 10,000.00", evidence: "EV-01JF3M…" }
  - { detector: volume_change_point, detail: "monthly count rises 3.6x from 2026-04 to 2026-05", evidence: "EV-01JF3N…" }
  - { detector: new_counterparty_share, detail: "64% of outgoing value since 2026-05 goes to counterparties first seen after 2026-04", evidence: "EV-01JF3P…" }
exemplars: []                        # only on explicit request; tokenised; max 20
next_actions:                        # deterministic analyses applicable to this handle
  - "analyse.aggregate" 
  - "analyse.velocity"
  - "analyse.structuring"
  - "analyse.counterparty_concentration"
  - "graph.build_from(handle)"
```

Notes on the summary:

- Identifiers appear only as vault tokens (`ACCT_Q`); the summariser runs behind the PII gateway.
- Amount statistics are subject to the banding policy for the model tier: for T2 the quantiles are rounded to bands and `max`/`sum` may be suppressed, because an unusual exact amount can identify a customer.
- `notable` entries come from a fixed battery of cheap deterministic detectors. They are leads with their own evidence handles, so the agent can cite them, and they stop the LLM from "eyeballing" distributions.
- Summaries are size-budgeted with a fixed priority order (row count and flags; time; key numerics; notable; categorical; top-k).
- Small result sets get no special treatment by default: even 12 rows are returned as a summary plus tokenised exemplars, keeping one code path through the PII gateway.

### 12.2 How the LLM asks for more

The LLM composes analyses by passing handles to deterministic tools:

| Tool family | Example call (arguments are structured, schema-validated) | Returns |
|---|---|---|
| `data.query` | IR as above | handle + summary |
| `analyse.aggregate` | `{handle, group_by: [counterparty, month], metrics: [count, sum(amount)] , having, order, limit}` | handle + summary of the aggregate table |
| `analyse.<named>` | `{handle, params}` for a catalogue function (section 13) | handle + result summary with measured values |
| `analyse.compare` | `{handle_a, handle_b, on}` or `{handle, baseline: kyc_expected_activity}` | deltas |
| `graph.*` | `{seed_refs or handle, algorithm, params, budgets}` | handle to a subgraph + summary (node/edge counts by type, key paths) |
| `data.exemplars` | `{handle, where, order, n<=20, justification}` | tokenised rows; logged |
| `doc.search` / `doc.read_span` | `{document_id or query, span}` | span handle + redacted text within a token budget |
| `view.emit` | `{view_spec referencing handles}` | Renders in the UI; the browser fetches real rows via the authorised UI API, not via the LLM |

There is **no free-form code execution tool in v1**. An LLM-written SQL or Python sandbox is a larger attack surface, harder to validate and harder to replay. `analyse.aggregate` plus the catalogue covers the great majority of investigative questions; gaps are closed by adding catalogue functions (reviewed, versioned, tested). A constrained read-only SQL-over-handles tool (sqlglot-validated single `SELECT` over workspace views only, no external access, resource-capped) is a candidate for a later release behind a feature flag. **Judgement.**

The final point: `view.emit` means the analyst sees real names and full tables in the grid, graph and timeline while the model has only ever seen tokens and summaries. The two meet in the browser.

---

## 13. Deterministic analysis library

All functions are pure over handles, versioned, unit-tested against synthetic scenarios with known answers, and return measured values plus evidence handles. Indicator packs are declarative compositions of these functions with thresholds; they contain no code.

### 13.1 Tabular and time-series

| Function | What it measures | Notes |
|---|---|---|
| `aggregate` | Generic group-by | DuckDB |
| `profile_vs_expected` | Actual volume, value, countries, counterparties against `KycProfile.expected_activity` | Reports each breach and its magnitude |
| `velocity` | In-then-out speed: for each credit, time until an equivalent share of value leaves; pass-through ratio (outflows/inflows per window); residual balance ratio | Core mule and layering signal |
| `structuring` | Clustering just below a configurable threshold (single and aggregated per day/week); many-small-to-one; splitting across branches, channels or accounts; ratio test against a smooth-density expectation | Thresholds come from the indicator pack and jurisdiction, never hard-coded |
| `round_amounts` | Share of round-number amounts (by currency-appropriate rounding units) against peer baseline | |
| `counterparty_concentration` | Top-n share, Herfindahl index, new-counterparty share, counterparty churn, one-to-many and many-to-one fan patterns | |
| `change_point` | Regime changes in count/value series | Simple, explainable method (CUSUM or rolling z-score); method named in output |
| `dormancy_reactivation` | Quiet period followed by burst | |
| `time_of_day_profile` | Activity outside customer's historical or segment-typical hours | Uses original local time |
| `geo_profile` | Jurisdiction mix, high-risk jurisdiction exposure (list supplied by the firm and versioned), geographic implausibility (two locations too far apart in the elapsed time) | |
| `cash_intensity` | Cash share versus segment baseline | |
| `peer_comparison` | Subject metric versus a peer group defined by segment attributes | Peer group definition is declared and shown; population aggregates are computed by pushdown |
| `repeat_pattern` | Same amount / same counterparty / same reference recurring at fixed intervals | |
| `refund_reversal_pattern` | Returns, recalls and chargebacks relative to originals | |
| `benford_first_digit` | First-digit distribution deviation | Weak evidence; flagged as supporting only, requires minimum sample size |
| `text_pattern` | Deterministic pattern counts in remittance text (keywords from pack lists, reference reuse, gibberish score) | Runs in-perimeter; outputs counts, not text |

### 13.2 Graph

The local investigation graph is built from handles: nodes are parties, accounts, addresses, devices, identifiers; edges are Relationships and aggregated `transacts_with` edges (count, sum, first/last seen). **Judgement:** NetworkX (BSD-3-Clause, 3.7 on [PyPI](https://pypi.org/project/networkx/)) for breadth of algorithms and rustworkx (Apache-2.0, 0.18.1 on [PyPI](https://pypi.org/project/rustworkx/)) where speed matters; investigation subgraphs are typically thousands to low hundreds of thousands of edges, well within in-process capability. python-igraph (GPL) is excluded by the licence policy. For whole-population graph analytics, rely on the firm's entity-resolution/graph-analytics platform via its connector. An embedded graph database is not a v1 dependency; note that Kuzu's repository was archived in October 2025 after the company's acquisition ([repository](https://github.com/kuzudb/kuzu), [report](https://www.macrumors.com/2026/02/11/apple-acquires-new-database-app/)), with a community MIT fork, LadybugDB, continuing ([repository](https://github.com/LadybugDB/ladybug)); this is a cautionary example for depending on young embedded engines.

| Function | Use in investigations | Caveats reported with result |
|---|---|---|
| `shortest_paths`, `k_shortest_paths`, `all_simple_paths` (bounded length) | How is the subject connected to a sanctioned party, a known mule, another alert subject | Path existence in a truncated graph is not proof of absence of other paths; edge `basis` on each hop is listed |
| `connected_components`, `weakly/strongly_connected_components` | Scope of a network | Sensitive to hub nodes (shared corporate addresses, payment processors); hub suppression list applied and reported |
| `community_detection` (Louvain; label propagation) | Candidate clusters for network clustering view | Non-deterministic without a fixed seed; seed pinned and recorded; resolution parameter shown |
| `centrality` (degree, weighted degree, betweenness, PageRank) | Who are the collectors, distributors, bridges | Computed on the retrieved subgraph only; stated |
| `cycles` (bounded-length simple cycles with temporal ordering and value-retention filters) | Round-tripping: value leaving and returning via intermediaries | Cycle must be time-respecting (each hop later than the previous) and retain at least x% of value; both are parameters |
| `flow_trace` (forward and backward) | Follow value from a source credit through accounts. Supports allocation conventions: FIFO, LIFO, proportional (pro-rata), and "poison"/any-taint | The result depends on the convention; all are heuristics. The function reports results under the chosen convention and names it. The legal tracing rule appropriate to a jurisdiction is a matter for the firm. **Needs professional review** |
| `fan_in_fan_out`, `scatter_gather`, `gather_scatter`, `chain` | Classic layering motifs | Time-windowed |
| `temporal_motifs` | Counts of small time-ordered patterns within a window delta (for example A to B to C within 24 hours; in-out-in bursts) | Window delta is a parameter; counts compared with a degree-preserving shuffled baseline where affordable |
| `shared_attribute_links` | Derive links via shared address, phone, device, IP, identifier, with rarity weighting (a shared rare attribute is stronger than a shared common one) | Produces Relationships with `basis: derived` |
| `egonet_summary` | Compact description of a node's neighbourhood for the LLM | |
| `network_diff` | How the network changed between two dates | |

### 13.3 Markets and settlement

Listed in section 14.3.

### 13.4 Entity and screening

| Function | Purpose |
|---|---|
| `name_match_features` | Deterministic comparison features between a party and a list entry: name similarity by several algorithms, token-order sensitivity, transliteration-aware comparison, DOB agreement level, country agreement, identifier agreement. Returns features, not a verdict |
| `screening_hit_discriminators` | For a hit, tabulates agreeing, disagreeing and missing attributes. The adjudication rubric requires at least one strong disagreeing attribute (or documented secondary identifier mismatch) to recommend a false-match closure |
| `candidate_duplicates` | Lightweight in-tool resolution within an investigation (section 17.2) |

---

## 14. Orders, executions and settlement

### 14.1 Why it needs its own treatment

Payment data is a set of facts. Order data is a set of *events* on stateful objects, at microsecond-to-nanosecond granularity, at volumes several orders of magnitude higher, and its meaning depends on market context (the book and the tape at that instant). Settlement data adds another lifecycle days later. Indicators for market abuse and settlement fraud are about sequences and timing, not sums.

### 14.2 Modelling choices

- **Event-sourced orders.** `OrderEvent` is the source of truth, following FIX semantics where `ExecType` says why a report was sent and `OrdStatus` gives the resulting state ([FIX order state changes](https://www.fixtrading.org/?p=55656)). `Order.state` and cumulative quantities are derived. Sources that only hold end-of-day order snapshots are mapped with `profile: markets` and a declared capability gap (`order_events: unavailable`), which makes sequence-based indicators `not_evaluable` rather than wrong.
- **Amend chains.** `client_order_id` / `original_client_order_id` chains are resolved into a stable `order_id` at mapping time so cancel/replace sequences are analysable as one order.
- **Parent/child.** Algo parent orders and child slices are linked by `parent_order_id`; indicators run at the parent level by default to avoid treating an execution algorithm's slicing as layering.
- **Timestamps.** Stored as integer epoch nanoseconds plus the source's stated precision and clock source. Comparisons across venues carry a declared clock-skew tolerance; an indicator that depends on ordering finer than the tolerance reports reduced confidence.
- **Venue codes** are ISO 10383 MICs; instruments by ISIN with venue-specific symbols as secondary identifiers; instrument classification by CFI.
- **Market-data context** (best bid/offer, last trade, volume) is *not* part of the CIM core. It is accessed through an order/trade/market-data connector as reference handles keyed by (instrument, venue, time range). The platform does not attempt to be a tick store.
- **Settlement.** `SettlementInstruction` plus a `SettlementStatusEvent` history, using the status and reason vocabulary of the ISO 20022 settlement messages (instruction, status advice, confirmation: sese.023/.024/.025) and penalties reporting (semt.044) ([ECB T2S](https://www.ecb.europa.eu/paym/target/t2s/governance/pdf/crg/ecb.targetseccrg250917_T2S-0859-SYS.en.pdf), [AFME](https://www.afme.eu/publications/position-papers/industry-recommendations-on-csdr-messaging-standards)). ISO 15022 MT54x fields map onto the same attributes. Standing settlement instruction (SSI) history is modelled explicitly (`ssi_changed_at`, `ssi_changed_by`, previous value) because late SSI changes are a primary settlement-fraud signal.
- **Linkage.** Execution to settlement instruction (many-to-many through allocations) to cash-leg Transaction. This lets an investigation follow an anomaly from order book to money movement.

### 14.3 Deterministic functions (markets profile)

| Function | Pattern | Key parameters and caveats |
|---|---|---|
| `wash_trade_candidates` | Executions where the same beneficial owner (or linked parties per the investigation graph) is on both sides, or offsetting buy/sell at near-identical price and quantity within a short window with no change in net position | Needs counterparty identity, which many venues do not disclose; otherwise limited to internal crosses and own-account matches. Linked-party definition is explicit |
| `cancel_ratio_and_lifetime` | Order-to-trade ratio, cancel rate, median order lifetime, by trader, instrument and session, against peer and own baseline | Market-making strategies legitimately show high ratios; desk type is an input |
| `spoofing_layering_candidates` | Large or multi-level orders on one side, followed within a window by executions on the opposite side, followed by cancellation of the first side | Requires event-level data and ideally book context; outputs sequences as evidence, with every event cited. A pattern match is a lead, not a finding of intent |
| `marking_the_close` / reference-price pressure | Concentration of aggressive activity in the closing window or around a benchmark fixing relative to the rest of the day | |
| `amend_pattern` | Repeated price/quantity amendments that never trade; amendments just before cancel | |
| `front_running_candidates` | Proprietary or personal-account orders shortly preceding large client orders in the same or related instrument | Needs capacity and account-type attributes; related-instrument mapping supplied by the firm |
| `insider_window_activity` | Unusual positioning ahead of a price-sensitive event date | Event calendar supplied by a reference connector |
| `cross_account_coordination` | Synchronised activity across accounts linked in the investigation graph | |
| `settlement_fail_pattern` | Fail rate by counterparty, instrument, trader; repeated fails then cancels; fails concentrated around record dates | |
| `late_ssi_change` | SSI or beneficiary account changed between trade and settlement, particularly to a new jurisdiction or first-seen account | |
| `free_of_payment_anomaly` | FOP deliveries without matching economic rationale; FOP followed by sale and cash withdrawal | Common asset-transfer layering pattern |
| `unmatched_or_one_sided` | Instructions never matched, or matched then cancelled after cash movement | |

### 14.4 Volume handling

Order-event populations are too large to materialise. The planner enforces: mandatory (trader or account or instrument) plus time-window predicates; aggregate pushdown for ratios and baselines; event-level extraction only for bounded windows around candidate episodes identified from aggregates (two-pass pattern: find windows cheaply, then pull events for those windows). Each pass is separate evidence.

---

## 15. Time, currency and FX

### 15.1 Time

- Store instants in UTC **and** preserve the original local time and zone/offset. Local time is evidence (a branch cash deposit at 03:00 local is meaningful; the UTC instant alone hides it).
- Mapping files must state the zone of every naive source timestamp (`at_time_zone(..., 'Europe/London')`). The validator rejects naive timestamps mapped to `timestamptz` without an explicit zone. A source-level default is allowed but must be declared.
- Zone rules come from the IANA tz database via the runtime; the tzdata version is recorded with evidence, because historical DST rules change.
- Dates without times (value dates) stay dates; they are never promoted to midnight instants.
- Business calendars (settlement cycles, holidays) are reference data per market, needed for "intended settlement date" checks. A permissively licensed calendar source must be selected `[UNVERIFIED: candidate libraries' licences not checked]`.
- Windows in indicator packs are declared with an explicit basis (`calendar_day in account local zone`, `rolling 24h`, `business_day`), because "daily" structuring thresholds are evaded precisely across midnight boundaries.
- Optional date shifting for T1/T2 model tiers (a per-investigation constant offset) preserves intervals and day-of-week if shifted by whole weeks; it destroys alignment with public events and month-end effects. Default: off for T1, policy-controlled for T2. Detailed in `docs/privacy-llm-boundary.md`.

### 15.2 Currency and amounts

- Decimal arithmetic throughout (DuckDB `DECIMAL(38,10)`); no binary floating point for money.
- ISO 4217 codes with the correct minor-unit exponent per currency (0 for JPY, 3 for KWD/BHD). `minor_units_to_decimal` uses a versioned currency table; a hard-coded divide-by-100 is a mapping-validator error.
- Digital assets use a namespaced code (`chain:asset`) with the asset's own decimals from reference data.
- Sign conventions are normalised: amounts are positive, direction is explicit. The semantic probe in 9.1 catches inverted debit/credit mappings.

### 15.3 FX normalisation

- Indicators that sum across currencies need a reporting-currency amount. Preference order: (1) the source's own booked equivalent if present (`amount_reporting` mapped directly, `fx.basis: source_booked`); (2) conversion using the firm's reference-rate connector at the transaction's value date (`fx.basis: reference_rate`, with rate, rate date, rate source recorded); (3) not converted, in which case cross-currency sums are `not_evaluable`.
- The platform ships no market-data feed and no bundled rates. For the evaluation stack, published central-bank reference rates can be loaded as a file-drop source `[UNVERIFIED: reuse terms of specific central-bank rate files to be checked before bundling any]`.
- Threshold tests in native currency (structuring below a domestic reporting threshold) are evaluated in the **native** currency of the threshold, not after conversion; indicator packs state the currency of each threshold.
- FX rate version is pinned in evidence so replay reproduces the same converted values.

---

## 16. Identifier normalisation

### 16.1 Schemes

A registry of identifier schemes, each with: canonical form, normaliser, validator, classification, and FtM/ISO cross-reference.

| Scheme | Canonical form | Validation | Class |
|---|---|---|---|
| `iban` | Upper case, no spaces | ISO 13616 mod 97; country length table | direct_id |
| `bban` / domestic (e.g. `uk_sortcode_account`) | Digits, fixed widths | Format; country-specific check where public | direct_id |
| `bic` | 8 or 11 upper-case characters; 8-character form used for institution identity | ISO 9362 format | none |
| `lei` | 20 upper-case alphanumerics | ISO 17442, ISO 7064 mod 97-10 | none (legal entities) |
| `isin`, `cusip`, `sedol`, `figi` | Upper case | Check digit | none |
| `mic` | 4 upper-case characters | ISO 10383 code list | none |
| `pan_truncated` | First 6 or 8 + last 4 only | Rejects full PAN | direct_id |
| `national_id`, `passport`, `tax_id`, `driving_licence` | Upper case, stripped; `issuer_country` required | Country-specific format where reliable | direct_id; some are `special_category`-adjacent under national law |
| `company_number` (per jurisdiction) | Jurisdiction-specific padding | Format | none |
| `email` | Lower case; provider-specific normalisation is **off** by default (dot and plus-suffix folding is a derived feature, not the canonical value) | Syntax | direct_id |
| `phone` | E.164 | Parse with region hint | direct_id |
| `crypto_address` | Chain-specific (checksum case preserved where meaningful) | Chain-specific checksum | direct_id (pseudonymous; treated as identifying) |
| `uetr` | Lower-case UUIDv4 | Format | none |
| `internal_*` | As source; namespaced by source system | Declared pattern | direct_id |

### 16.2 Rules

- **Normalise for matching, preserve for evidence.** The raw value is always kept beside the canonical one; citations show the raw value as it appears in the source.
- **Invalid is information.** A value failing validation is kept, flagged `valid: false`, and excluded from identifier-based joins. A rising invalid rate is a drift signal; a single invalid IBAN on a payment may be an investigative lead.
- **Names are not identifiers.** Name normalisation (case folding, diacritics, transliteration, token ordering, legal-form stripping for organisations) produces *matching keys* held alongside the stated name, and only ever feeds `name_match_features`, never an equality join.
- **Addresses** get a `normalised_key` (postcode + building number + street tokens where structure allows). Full address parsing/standardisation is delegated: firms that need it usually already have it; the open-source parsers have large models and mixed licensing `[UNVERIFIED]`.

### 16.3 Library choices (licence-checked)

| Need | Choice | Licence | Note |
|---|---|---|---|
| IBAN/BIC | `schwifty` | MIT ([PyPI](https://pypi.org/project/schwifty/)) | |
| Phone | `phonenumbers` | Apache-2.0 ([PyPI](https://pypi.org/project/phonenumbers/)) | |
| LEI, ISIN, CUSIP, SEDOL check digits | Implement in-house (each is a few lines; published algorithms) | n/a | `python-stdnum` covers all of these but is **LGPL-2.1+** ([PyPI](https://pypi.org/project/python-stdnum/)), which falls outside the permissive-only dependency policy. Avoid bundling; flag to the licence audit |
| Name and identifier matching for screening-style comparison | `nomenklatura` / `rigour`-style comparators as reference; verify each sub-dependency | MIT for nomenklatura ([PyPI](https://pypi.org/project/nomenklatura/)); transitive dependencies `[UNVERIFIED]` | Some transliteration libraries in this ecosystem pull ICU or GPL-licensed components; audit before adoption |
| Country, currency, MIC code lists | Bundle the public code lists as data with source and date | Check each list's terms `[UNVERIFIED]` | |

---

## 17. Entity resolution interplay

### 17.1 Position

**Judgement.** The platform is not an entity-resolution engine and should not try to be one. Population-scale resolution is a specialised capability that larger firms already operate, and a second, different resolution inside the investigative tool would produce conflicting views of "who is this", which is worse than either alone. The design therefore has two modes, with a clear precedence rule.

### 17.2 Mode A: consume resolved entities from an external platform (preferred)

The entity-resolution/graph-analytics connector class exposes read verbs for:

| Verb (via IR) | Returns |
|---|---|
| Lookup resolved entity by source record key or identifier | `ResolvedEntity` with member source records, each with match probability/score and match reasons where the platform exposes them |
| Search resolved entities by attributes | Candidates with scores |
| Expand network (`Traverse`) | Related resolved entities and the relationships between them, with the platform's relationship types mapped to CIM `relationship_type` and `basis: inferred_external` |
| Entity/network scores and risk attributes | As `ext.<namespace>` attributes or IndicatorHit-like records attributed to the external system |

Handling rules:

- The external resolution is treated as an **assertion with provenance**, not as ground truth. Member-level scores and reasons are kept; the UI can always "explode" a resolved entity into its source records.
- The resolution snapshot (members and scores at retrieval time) is stored in the evidence item, because external resolutions change as data arrives; a recommendation must be replayable against the grouping that existed when it was made.
- Low-confidence members are flagged. The adjudication rubric requires the agent to state when a conclusion depends on a member link below a configurable score, and the citation checker enforces that such claims cite the resolution evidence.
- **Over-merge risk** is the more harmful error for an investigative assistant (attributing one person's adverse activity to another). The summary for any resolved entity includes simple over-merge heuristics: conflicting dates of birth, conflicting national identifiers, implausible member count, members spanning unrelated segments.

### 17.3 Mode B: lightweight in-tool resolution (fallback, investigation-scoped)

For firms without a resolution platform, and for gluing sources the platform does not cover (a document's named parties, an adverse-media mention, an external counterparty appearing under three spellings):

- **Scope:** only the records already retrieved into one investigation (hundreds to tens of thousands), never the customer base.
- **Method:** deterministic blocking (shared strong identifier; normalised name key + DOB year; normalised address key), then pairwise comparison features, then a transparent scoring model. **Judgement:** use Splink (MIT, v5.0.0 on [PyPI](https://pypi.org/project/splink/), runs on DuckDB, Fellegi-Sunter probabilistic linkage with explainable match weights; [repository](https://github.com/moj-analytical-services/splink)) with shipped, conservative default settings, rather than writing a matcher. Strong-identifier exact matches bypass the probabilistic model.
- **Output:** `ResolvedEntity` objects with `resolved_by: in_tool`, per-pair match weights and a waterfall explanation, and `basis: derived` relationships. Presented in the UI as *suggested* merges that the analyst can accept or reject for that investigation only. Accept/reject is stored in the platform's own store as analyst feedback; nothing is written to any source.
- **Limits stated to users:** thresholds are untuned for the firm's data; unsupervised parameter estimation on small investigation-scoped samples is unstable, which is why defaults are fixed and conservative; names in non-Latin scripts and transliterations degrade accuracy.

### 17.4 Precedence

If Mode A is configured, external resolution wins for records it covers; Mode B is applied only to records outside its coverage and may *suggest* additional links to externally resolved entities but never splits or merges them. Disagreements (Mode B strongly suggests two external entities are the same, or one external entity looks over-merged) are surfaced to the analyst as a data-quality observation.

### 17.5 Tokenisation consistency

The PII vault issues surrogate tokens at the level of the *resolved* entity when one exists, with member records sharing the token and a suffix (`PERSON_004`, `PERSON_004.b`). Otherwise two spellings of the same person would appear to the LLM as two people, which defeats network reasoning; conversely the suffix preserves the fact that they are distinct source records. If the analyst rejects a suggested merge, tokens are re-issued for subsequent steps and the event is logged.

---

## 18. Indicator sources and how they bind to the model

Indicator content is specified elsewhere in the plan. The data model's obligations are:

1. **Every indicator declares its data requirements** in CIM terms (entities, attributes, minimum history, profiles). At load time the platform computes a **coverage matrix**: indicator pack x approved mappings, showing which indicators are evaluable, degraded or not evaluable in this deployment. This is shown to administrators and included in the model documentation pack; it is the honest answer to "which typologies can this installation actually see".
2. **Typology and source taxonomies are reference data**, versioned and cited: FATF typology and red-flag reports (for example [virtual assets red flags](https://www.fatf-gafi.org/en/publications/Methodsandtrends/Virtual-assets-red-flag-indicators.html), [trade-based money laundering risk indicators](https://www.fatf-gafi.org/en/publications/Methodsandtrends/Trade-based-money-laundering-indicators.html)), Egmont Group publications ([Egmont](https://egmontgroup.org/)), FinCEN advisories and the SAR suspicious-activity category codes ([FinCEN advisories](https://www.fincen.gov/resources/advisoriesbulletinsfact-sheets/advisories), [SAR XML guide](https://bsaefiling.fincen.treas.gov/docs/XMLUserGuide_FinCENSAR.pdf)), and UK NCA red-flag alerts and SAR glossary codes ([NCA](https://www.nationalcrimeagency.gov.uk/what-we-do/crime-threats/money-laundering-and-illicit-finance/suspicious-activity-reports)). Specific document versions and reuse terms must be confirmed by the indicator-pack authors. `[UNVERIFIED here]`
3. **Reporting-shape coverage.** A cross-walk from CIM attributes to the commonly required elements of goAML-style and FinCEN-style reports is maintained as documentation, so that the narrative-draft graph can tell the analyst which facts a report would need that the investigation has not yet established. The platform does not generate filing XML and does not file.

---

## 19. Risks, open questions, unverified items

### 19.1 Risks

| Risk | Impact | Mitigation |
|---|---|---|
| Wrong mapping approved (for example debit/credit inverted) | Systematically wrong recommendations | Semantic probes; two-person approval; coverage and quality status in every tool result; shadow-mode comparison against human dispositions would expose it |
| Own IR and compilers are more to maintain than adopting a BI semantic layer | Engineering cost | IR kept small; named templates; connector contract tests; Substrait/OSI kept as future interchange targets |
| Pushdown gaps make indicators `not_evaluable` on large sources | Reduced coverage | Coverage matrix makes it visible; two-pass extraction; firms can expose pre-aggregated views through the SQL connector |
| Sampling misused to assert absence | False-negative closures | Enforced in the citation checker, not in prompts |
| Summary leaks identity through rare values or exact amounts | Privacy | Banding by tier; top-k suppression on high-cardinality/PII-shaped fields; leakage test suite (see privacy document) |
| External resolution over-merges | Misattribution to an innocent party | Over-merge heuristics; explode-to-source UI; score-dependent caveats required in rationale |
| CIM core grows by accretion | Model bloat, LLM context cost | Profiles; extension-first policy; promotion requires use by more than one deployment |
| FollowTheMoney next major revision changes bridge mappings | Bridge rework | Bridge is an adapter with its own version; core unaffected |
| Flow-tracing conventions presented as fact | Misleading evidence | Convention always named; marked heuristic; professional review flagged |

### 19.2 Open questions for the lead / product owner

1. Is a constrained read-only SQL-over-handles tool wanted for v1, or held back as proposed (12.2)?
2. Should the markets and settlement profiles be in the MVP or the beta? They roughly double the modelling and synthetic-data effort.
3. Default k for small-cell suppression and default amount-banding rules per model tier need a decision jointly with the privacy design.
4. Whether to keep approved mappings in git (reviewable diffs, CI) or in the database with export; recommendation is database as system of record with signed export to git.

### 19.3 Items not verified

- Cube and Malloy licences: GitHub reports no single SPDX licence for either; secondary sources say Apache-2.0/MIT mix and MIT respectively.
- GLEIF data terms; IVMS 101 licence; schema.org vocabulary licence; reuse terms for code lists and central-bank rate files.
- Current level of Substrait support in DuckDB; OpenLineage version; licences of business-calendar libraries and address parsers; transitive dependencies of name-matching libraries.
- Current goAML baseline schema version at UNODC (FIU pages indicate the 5.0.x line; UNODC's own page was not found stating it).
- OCSF ITU ratification outcome (reported as targeted for mid-2026; not confirmed, and not material to this design).
- The 70-90% LLM mapping-proposal accuracy range is an estimate, to be measured.

### 19.4 Challenge to baseline decisions

None. Two refinements within the baseline: (a) python-igraph exclusion is extended to `python-stdnum` (LGPL), with in-house check-digit validators instead; (b) no embedded graph database is recommended for v1, reinforced by the archival of Kuzu.

---

## 20. References

Standards and models

- FollowTheMoney 4.0 announcement: https://www.opensanctions.org/articles/2025-07-13-followthemoney
- FollowTheMoney data model article (November 2026): https://www.opensanctions.org/articles/2026-11-05-open-data-model/
- FollowTheMoney repository (MIT): https://github.com/opensanctions/followthemoney
- OpenSanctions open-source components: https://www.opensanctions.org/docs/opensource
- ISO 20022 message definitions: https://www.iso20022.org/iso-20022-message-definitions
- Swift, removal of unstructured addresses November 2026: https://www.swift.com/insights/news/iso-20022-milestone-november-2026-unstructured-addresses-be-removed and https://www.swift.com/standards/iso-20022/iso-20022-faqs/iso-20022-removal-unstructured-address
- GLEIF LEI data: https://www.gleif.org/en/lei-data/access-and-use-lei-data
- FIBO repository and releases (MIT): https://github.com/edmcouncil/fibo and https://spec.edmcouncil.org/fibo/
- STIX 2.1 OASIS Standard: https://docs.oasis-open.org/cti/stix/v2.1/os/stix-v2.1-os.html
- OCSF schema (Apache-2.0) and releases: https://github.com/ocsf/ocsf-schema/releases
- Elastic Common Schema (Apache-2.0): https://github.com/elastic/ecs
- FIX order state changes: https://www.fixtrading.org/?p=55656
- FIX Orchestra tooling and specification: https://github.com/FIXTradingCommunity/fix-orchestra and https://github.com/FIXTradingCommunity/fix-orchestra-spec
- ECB T2S change request referencing sese.023/.024/.025 versions: https://www.ecb.europa.eu/paym/target/t2s/governance/pdf/crg/ecb.targetseccrg250917_T2S-0859-SYS.en.pdf
- AFME, CSDR messaging recommendations: https://www.afme.eu/publications/position-papers/industry-recommendations-on-csdr-messaging-standards
- IVMS101.2023: https://cdn.jsdelivr.net/npm/ivms101@2.0.0/specs/ivms101-2023.md
- goAML (UNODC): https://goaml.unodc.org/goaml/en/overview.html ; Luxembourg FIU release notes: https://crf.public.lu/en/comment/faq/tech/releasenotes/goaml5.html
- FinCEN SAR XML Schema User Guide: https://bsaefiling.fincen.treas.gov/docs/XMLUserGuide_FinCENSAR.pdf ; SAR filing instructions: https://bsaefiling.fincen.gov/resources/FinCENSARFilingInstructions.pdf
- BCBS 239: https://www.bis.org/publ/bcbs239.pdf
- ICO special category and criminal offence data guidance: https://ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/lawful-basis/special-category-data/ and https://ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/lawful-basis/criminal-offence-data/

Semantic-layer and engine technology

- MetricFlow relicensing: https://www.getdbt.com/blog/open-source-metricflow-governed-metrics ; repository: https://github.com/dbt-labs/metricflow
- Open Semantic Interchange specification finalised: https://www.snowflake.com/en/blog/open-semantic-interchanges-specs-finalized/ ; Apache Ossie proposal: https://cwiki.apache.org/confluence/spaces/INCUBATOR/pages/430408796/OssieProposal ; repository: https://github.com/apache/ossie
- Cube: https://github.com/cube-js/cube ; Malloy: https://github.com/malloydata/malloy
- sqlglot (MIT): https://github.com/tobymao/sqlglot ; https://pypi.org/project/sqlglot/
- Ibis (Apache-2.0): https://pypi.org/project/ibis-framework/
- Substrait (Apache-2.0): https://github.com/substrait-io/substrait
- LinkML (Apache-2.0): https://github.com/linkml/linkml ; https://linkml.io/linkml/
- DuckDB (MIT): https://pypi.org/project/duckdb/
- cel-python (Apache-2.0): https://github.com/cloud-custodian/cel-python
- NetworkX (BSD-3-Clause): https://pypi.org/project/networkx/ ; rustworkx (Apache-2.0): https://pypi.org/project/rustworkx/
- Kuzu (archived): https://github.com/kuzudb/kuzu ; acquisition report: https://www.macrumors.com/2026/02/11/apple-acquires-new-database-app/ ; LadybugDB fork: https://github.com/LadybugDB/ladybug
- Splink (MIT): https://github.com/moj-analytical-services/splink
- nomenklatura (MIT): https://pypi.org/project/nomenklatura/
- schwifty (MIT): https://pypi.org/project/schwifty/ ; phonenumbers (Apache-2.0): https://pypi.org/project/phonenumbers/ ; python-stdnum (LGPL): https://pypi.org/project/python-stdnum/
- pandera (MIT): https://pypi.org/project/pandera/

Indicator sources

- FATF virtual assets red-flag indicators: https://www.fatf-gafi.org/en/publications/Methodsandtrends/Virtual-assets-red-flag-indicators.html
- FATF/Egmont trade-based money laundering risk indicators: https://www.fatf-gafi.org/en/publications/Methodsandtrends/Trade-based-money-laundering-indicators.html
- Egmont Group: https://egmontgroup.org/
- FinCEN advisories: https://www.fincen.gov/resources/advisoriesbulletinsfact-sheets/advisories
- UK NCA suspicious activity reports: https://www.nationalcrimeagency.gov.uk/what-we-do/crime-threats/money-laundering-and-illicit-finance/suspicious-activity-reports
