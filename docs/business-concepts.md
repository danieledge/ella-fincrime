# Business concepts: the governed definition library

Status at 2026-12-06: design only. This document defines how ELLA stores, resolves, tests and governs firm-specific
business terms such as "wholesale customer", "high-value", "dormant", "recent" and "high-risk jurisdiction", and the
metrics built on them. The pipeline that pre-populates the library from documents and source code is in
[knowledge-bootstrap.md](knowledge-bootstrap.md). The canonical model, mapping files, expression language and query
IR that concepts compile to are in [data-model-and-semantic-layer.md](data-model-and-semantic-layer.md).

Statements marked **Fact** carry a link checked on 2026-12-06. **Judgement** is the author's. `[UNVERIFIED]` marks
anything not confirmed against a primary source. Every numeric threshold here is a proposal to be measured.

## Contents

1. Position and recommendations
2. The problem in one example
3. What exists and what we take from it
4. The concept object
5. Schema (YAML)
6. Concept types, parameters and dependencies
7. Compilation to the query IR
8. How the planner resolves a term
9. Ambiguity and missing definitions
10. Tests, drift and verified queries
11. Lifecycle, approval and segregation of duties
12. Versioning, effective dates, time travel and replay
13. Multi-source and cross-system concepts
14. Metrics
15. User interface
16. Storage and export
17. Model-risk and audit treatment
18. Interoperability: import and export
19. Risks and open questions
20. Sources

---

## 1. Position and recommendations

1. **A defined term is configuration, not model output.** When a user's question contains a term that has an
   approved concept, the model's job is to pick the concept and its parameters. Code expands it into a predicate
   over the canonical model. The model never writes the predicate, and never writes SQL (PLAN ruling 7 already
   says so for all queries; this document closes the gap that ruling leaves, which is where the meaning of the
   filter comes from).
2. **Build the concept library ourselves, small, on the parts we already have**: the restricted expression language
   (data-model section 7.2), the query IR (section 10.1) and sqlglot. No semantic-layer product fits a federated,
   record-level, read-only, classification-aware tool, and the existing decision not to adopt one stands.
3. **Borrow the shapes that have proved themselves elsewhere**: metric types from MetricFlow, the verified-query
   repository from commercial text-to-SQL products, parameterised trusted examples, named filters from LookML.
   Offer importers for dbt semantic manifests, LookML, Cube models and Ossie (formerly OSI) files as bootstrap
   inputs, and an Ossie export once that format is stable.
4. **Three scopes, one mechanism.** Personal concepts let an analyst teach ELLA a term in chat and use it at once
   for exploration. Shared concepts need approval by someone other than the author. Only approved shared concepts
   may feed a triage recommendation, an indicator or an exported narrative. This is enforced by a deterministic
   guard on evidence items, not by instructions to the model.
5. **Every answer records the concept versions and parameter values it used.** Replay of a past answer uses the
   versions recorded, even if the concept has since changed.
6. **Every concept has tests**, proposed automatically and approved with the concept: an expected share of rows,
   must-include and must-exclude examples, set relations with other concepts, and a drift alert.
7. **When a term is not defined, ELLA says so.** It asks, or shows candidate definitions with row counts, or
   proceeds on an assumption that is labelled in the answer and cannot reach a recommendation or an export.

## 2. The problem in one example

"Show me 5 wholesale customers with recent transactions to high-risk jurisdictions" contains three firm-specific
terms. In one firm, wholesale means `segment_code in ('W','WI')` on the customer master. In another it means the
booking entity is the investment bank, and in a third it is a turnover band set by a nightly job. "Recent" is 30
days in one team and the scenario lookback in another. "High-risk jurisdiction" is a list maintained by the
financial-crime policy team, with an effective date, which differs from any public list.

A model asked to write the filter will pick something plausible. The answer will look right and be wrong, which is
the worst failure for an evidence tool. Independent evidence on this point is in section 3.3.

## 3. What exists and what we take from it

### 3.1 Semantic layers

The technology survey in [data-model-and-semantic-layer.md, section 3](data-model-and-semantic-layer.md) decided
against adopting a semantic-layer product. That decision is not reopened here. This table looks at the same
products for a narrower question: how do they represent a governed business definition, and what should we copy?

| Product | Licence (checked 2026-12-06) | How a business definition is expressed | What we take |
|---|---|---|---|
| dbt MetricFlow | **Fact:** Apache-2.0, version 0.214.0 ([PyPI](https://pypi.org/project/metricflow/), [repository](https://github.com/dbt-labs/metricflow)) | Semantic models with entities, dimensions and measures; metrics of type simple, ratio, cumulative and derived, with optional filters; saved queries ([metrics](https://docs.getdbt.com/docs/build/metrics-overview), [saved queries](https://docs.getdbt.com/docs/build/saved-queries)) | The metric type vocabulary; a metric as measure plus filter plus time grain; saved queries as named, tested question shapes. Import path from `semantic_manifest.json` |
| Cube | **Fact:** repository LICENSE says Apache-2.0 by default with some packages under MIT ([LICENSE](https://github.com/cube-js/cube/blob/master/LICENSE)) | Cubes with measures, dimensions and `segments`, where a segment is a named SQL filter ([reference](https://cube.dev/docs/product/data-modeling/reference/cube)) | The segment idea: a named, reusable row filter is a first-class object, separate from metrics. Import path from Cube YAML |
| LookML | Proprietary modelling language of a commercial BI product ([overview](https://cloud.google.com/looker/docs/what-is-lookml)); the `lkml` parser is MIT but its last push was January 2025 ([repository](https://github.com/joshtemple/lkml)) | Dimensions with SQL, `yesno` dimensions, named filters, explores with declared joins | A yes/no dimension is the same thing as our predicate concept. Declared joins as the only joins. Import path through `lkml`, treated as a low-velocity dependency |
| Malloy | **Fact:** MIT ([LICENSE](https://github.com/malloydata/malloy/blob/main/LICENSE)) | A query language with reusable `where` clauses, measures and nested queries ([documentation](https://docs.malloydata.dev/documentation/)) | Nothing adopted. A new language is the wrong cost for analysts and stewards |
| Apache Ossie (incubating), formerly Open Semantic Interchange | **Fact:** Apache-2.0; specification layers for model definition, two draft query interfaces and an ontology layer; a Python SDK with Pydantic models; reference converters in a second repository ([repository](https://github.com/apache/ossie)) | A YAML and JSON interchange format for datasets, relationships, dimensions and metrics, with a portable SQL expression subset | Import now as a bootstrap input. Export later. Its "portable SQL expression subset" is the same idea as our restricted scalar SQL, so we keep our subset close to it. Format is still pre-1.0 and incubating |
| dbt Fusion engine | **Fact:** mostly Elastic License 2.0 ([LICENSES.md](https://github.com/dbt-labs/dbt-fusion/blob/main/LICENSES.md)) | n/a | Not used. We read dbt artefacts and never run the engine |

None of these carries what a compliance tool needs on a definition: an owner and approver, a status, effective
dates, a citation to the policy paragraph or code line it came from, tests with examples, a scope, and a rule about
which uses are allowed before approval. Those are the parts we build.

### 3.2 Verified-query patterns in commercial products

| Pattern | Source | What we take |
|---|---|---|
| Verified query repository: pairs of question and SQL written against the semantic model's logical names, each with `verified_by` and `verified_at`, some shown as starter questions; the product suggests new entries from usage for a person to verify; verified queries double as the ground truth for evaluations | **Fact:** vendor documentation ([Snowflake Cortex Analyst VQR](https://docs.snowflake.com/en/user-guide/views-semantic/verified-query-repository)); field names taken from a search summary of that page and should be re-read before any importer is written | Verified questions are stored against the concept library, written in our IR and never in SQL; they serve as planner examples, regression tests and starter prompts. Suggestions from usage go to a review queue |
| Trusted assets: parameterised example queries and functions whose logic an author has verified; a response is labelled "Trusted" only when it used the verified asset as written | Vendor documentation ([Databricks Genie trusted assets](https://docs.databricks.com/aws/en/genie/trusted-assets)); wording taken from a search summary, page content not re-read `[UNVERIFIED]` | The label. An answer built only from approved concepts and a verified question shape is marked "defined"; anything else is marked "assumed" or "ad hoc". The user sees which one they got |

### 3.3 Text-to-SQL research on business-term grounding

| Finding | Source | Consequence for the design |
|---|---|---|
| **Fact:** BIRD made "external knowledge" between question and database content a named difficulty; the best model at publication reached 40.08% execution accuracy against 92.96% for people | [Li et al., arXiv 2305.03111](https://arxiv.org/abs/2305.03111), [benchmark site](https://bird-bench.github.io/) | Business knowledge has to be supplied, it cannot be inferred from the schema |
| **Fact:** EntSQL, a benchmark of 1,066 questions that depend on private business knowledge (internal metrics, reporting conventions, organisational rules), reports 15.9% for the best system when the knowledge is supplied as long documents | [Liao et al., arXiv 2606.03363](https://arxiv.org/abs/2606.03363) (preprint) | Handing the model the policy documents at question time does not work. The definitions must be extracted, reviewed and stored as structured objects beforehand |
| **Fact:** a production system at a large technology firm built a knowledge graph from metadata, query logs, wikis and code; expert review found 53% of responses correct or close to correct | [Chen et al., arXiv 2507.14372](https://arxiv.org/abs/2507.14372) | Mining code and query logs for definitions is established practice. Even so, model-written SQL stays unreliable, so we do not let the model write it |
| **Fact:** a 2026 preprint that confines the model to a planning step and compiles SQL deterministically reports 37 of 38 questions correct on every run, against 21 of 38 for direct generation, with no wrong-but-executed runs. The author notes the comparison is end to end and the compiled system also had governed definitions the baseline lacked | [Ai, arXiv 2608.16663](https://arxiv.org/abs/2608.16663) (single-author preprint, 38 questions) | Same architecture as ours. Small study; treat as supporting, not proving |
| Vendor benchmark: a semantic layer scored 98.2% and 100% on 11 questions for two models against 90.0% and 84.1% for text-to-SQL, after extra modelling work. Figures differ between versions of the post, and the vendor sells the semantic layer | [dbt Labs, 2026](https://docs.getdbt.com/blog/semantic-layer-vs-text-to-sql-2026) (vendor-reported) | Direction agrees. The post's own caveat matters to us: a semantic layer answers only what has been modelled, so coverage reporting and a clear "not defined" path are required |
| Spider 2.0 moved the field to enterprise-scale schemas and reports low scores for frontier models | [Lei et al., arXiv 2411.07763](https://arxiv.org/abs/2411.07763); figures not re-read `[UNVERIFIED]` | None beyond the above |

Open-source text-to-SQL assistants were also checked. **Fact:** WrenAI is multi-licensed by path and includes
AGPL-3.0 parts ([LICENSE](https://github.com/Canner/WrenAI/blob/main/LICENSE)); Vanna is MIT but its repository was
archived in 2026 ([repository](https://github.com/vanna-ai/vanna)). Neither is a candidate dependency. Both rely on
the model writing SQL from retrieved examples, which ruling 7 excludes.

### 3.4 Adopt, interoperate, build

| Item | Decision |
|---|---|
| Concept schema, lifecycle, tests, resolution, compiler | Build |
| Expression parsing and validation | Adopt sqlglot (already in the bill of materials) |
| Metric type vocabulary | Copy MetricFlow's four types; no dependency |
| dbt semantic manifest, LookML, Cube YAML, Ossie files | Interoperate: read as bootstrap inputs that produce draft concepts |
| Ossie export | Interoperate later, after the specification reaches a stable release |
| Text-to-SQL assistants | Not used |

## 4. The concept object

A concept is a named, versioned, declarative definition that compiles to a read-only fragment of the query IR over
the canonical model. It holds:

- identity: a stable id, a version number, a preferred name and synonyms;
- meaning: a description a compliance reviewer can read, and the definition itself;
- the canonical entity it applies to (Party, Account, Transaction, Alert and so on);
- parameters with types, defaults and bounds;
- dependencies on other concepts and on value sets;
- provenance: citations to the document paragraph, code line range or person it came from;
- governance: scope, owner, status, approver, effective dates, change class;
- tests and verified questions;
- usage rules: where it may be used before and after approval.

It does not hold credentials, hostnames, physical table names or source SQL. Physical names belong to mapping
files. A concept that cannot be written over canonical attributes signals a gap in the mapping or the canonical
model, and the right fix is a mapped attribute or a namespaced extension field (data-model section 6), not a concept
that reaches around the mapping.

## 5. Schema (YAML)

The authoritative schema is a JSON Schema published in the repository beside the mapping schema. Illustrative
objects follow. Identities of people are role or group references resolved by the identity provider.

```yaml
apiVersion: ella.concepts/v1
kind: Concept
id: party.wholesale_customer
version: 3
type: predicate                 # predicate | value_set | parameter | derived_attribute | metric
entity: Party
names:
  preferred: wholesale customer
  synonyms: [wholesale client, wholesale counterparty, WB customer]
  near_misses:                  # terms that must trigger a question, never a silent match
    - term: corporate customer
      note: Different segment; see party.corporate_customer
description: >
  A customer booked in the wholesale banking segment, excluding closed relationships and internal entities.
definition:
  where: >
    segment_code in ('W', 'WI')
    and relationship_status != 'CLOSED'
    and not concept('party.internal_entity')
depends_on: [party.internal_entity]
parameters: []
governance:
  scope: shared                 # personal | team | shared
  status: approved              # draft | in_review | approved | retired
  owner: group:wholesale-data-owners
  author: user-ref:u_4f1c
  approved_by: [user-ref:u_88a2]
  approved_at: 2026-11-18T14:02:00Z
  change_class: moderate        # per model-risk-governance.md section 15.2
  usable_in: [exploration, triage, indicator, narrative]
effective:
  from: 2026-04-01
  to: null
  supersedes: {id: party.wholesale_customer, version: 2}
provenance:
  origin: extracted             # imported | extracted | observed | stated | edited
  citations:
    - artefact: art_0192        # Customer segmentation policy v5
      version_sha256: 9c1e...
      locator: {page: 7, paragraph: 3}
      quote: "Wholesale customers are those assigned segment W or WI"
    - artefact: art_0231        # nightly customer-flag job
      commit: 4be7a1d
      locator: {path: etl/customer_flags.sql, lines: [112, 131]}
  conflicts: [cf_0044]          # policy says turnover band, code uses segment code; resolved by owner
tests:
  - kind: share_of_entity       # expected share of Party rows selected
    min: 0.02
    max: 0.06
    baseline: 0.037
    baseline_at: 2026-11-18
  - kind: must_include
    refs: [hash:7a2c..., hash:19be...]     # hash_ref of source keys, never raw identifiers
  - kind: must_exclude
    refs: [hash:c03d...]
  - kind: disjoint_with
    concept: party.retail_customer
  - kind: drift
    metric: share_of_entity
    alert_if_relative_change_over: 0.20
    window_days: 30
verified_questions:
  - id: vq_0031
    question: show me 5 wholesale customers
    plan_ref: plan_tpl_0031     # stored query IR with concept references, not SQL
    verified_by: user-ref:u_88a2
    verified_at: 2026-11-18
    starter: true
```

A parameterised time concept:

```yaml
apiVersion: ella.concepts/v1
kind: Concept
id: time.recent
version: 2
type: parameter
names:
  preferred: recent
  synonyms: [recently, lately, latest]
description: A trailing window ending at the reference date of the question.
parameters:
  - name: days
    type: integer
    default: 30
    min: 1
    max: 365
    context_defaults:            # first match wins
      - when: {alert_scenario_has_lookback: true}
        use: scenario.lookback_days
      - when: {entity: Order}
        value: 5
definition:
  window: {from: "reference_date - interval ':days' day", to: reference_date}
governance: {scope: shared, status: approved, owner: group:fc-policy, change_class: minor,
             usable_in: [exploration, triage, indicator, narrative]}
effective: {from: 2026-01-01, to: null}
provenance:
  origin: stated
  citations: [{stated_by: user-ref:u_88a2, at: 2026-11-18T14:10:00Z}]
tests:
  - kind: param_bounds
```

A value set:

```yaml
apiVersion: ella.concepts/v1
kind: Concept
id: geo.high_risk_jurisdiction
version: 14
type: value_set
entity: Location
names: {preferred: high-risk jurisdiction, synonyms: [HRJ, high risk country, HRC]}
definition:
  attribute: country_code
  values_ref: vs_0007           # versioned list in the store; each version has its own effective dates
  list_source: {artefact: art_0260, locator: {sheet: "HRJ list", range: "A2:B61"}}
governance: {scope: shared, status: approved, owner: group:fc-policy, change_class: moderate,
             usable_in: [exploration, triage, indicator, narrative]}
effective: {from: 2026-10-01, to: null}
tests:
  - {kind: cardinality, min: 40, max: 80}
  - {kind: values_exist_in_reference, reference: iso3166_alpha2}
  - {kind: observed_overlap, attribute: Transaction.counterparty_country, min_values_seen: 10}
```

A behavioural concept that needs linked records:

```yaml
apiVersion: ella.concepts/v1
kind: Concept
id: account.dormant
version: 1
type: predicate
entity: Account
names: {preferred: dormant account, synonyms: [dormant, inactive account]}
parameters:
  - {name: months, type: integer, default: 12, min: 3, max: 60}
definition:
  where: "status = 'OPEN'"
  linked:
    - link: Account.transactions
      window: {from: "reference_date - interval ':months' month", to: reference_date}
      filter: "initiated_by = 'CUSTOMER'"
      aggregate: {count: "*"}
      having: "count = 0"
governance: {scope: shared, status: draft, owner: group:retail-data-owners, change_class: moderate,
             usable_in: [exploration]}
```

## 6. Concept types, parameters and dependencies

| Type | What it is | Compiles to | Examples |
|---|---|---|---|
| `predicate` | A yes/no test on one canonical entity, optionally with conditions on linked records | `Filter`, or `Link` + `Aggregate` + `Filter` as a semi-join | wholesale customer, dormant account, cash-intensive business |
| `value_set` | A governed list of values for one attribute, with versions | An `in` filter | high-risk jurisdictions, internal account types, excluded transaction codes |
| `parameter` | A named value or window with a default | Bound values in `TimeWindow` or a comparison | recent, high-value threshold, month-end |
| `derived_attribute` | A scalar expression over attributes of one record | A projected column, or a filter operand | net amount in reporting currency, tenure in months, age band |
| `metric` | An aggregate with a grain and time dimension (section 14) | `Aggregate` | monthly cash deposits, cross-border share of turnover |

**Parameters.** Typed (integer, decimal, date, duration, enum, currency amount), with a default, bounds and
optional context defaults. The user may override in the question ("recent, say 90 days"). The model passes the
value; the compiler rejects anything outside bounds with a structured error. The value used and where it came from
(default, context, user) are recorded.

**"High-value" needs care.** It is commonly segment-dependent: 10,000 for retail and 1,000,000 for wholesale. A
parameter may be keyed by another concept:

```yaml
parameters:
  - name: threshold
    type: money
    by_concept:
      - {when: party.wholesale_customer, value: {amount: 1000000, currency: GBP}}
      - {when: party.retail_customer, value: {amount: 10000, currency: GBP}}
    default: {amount: 10000, currency: GBP}
```

Amount comparisons use the FX-normalised amount (data-model section 15.3). A concept that compares amounts must
say which currency basis it uses, and the validator rejects one that does not.

**Dependencies.** `concept('id')` inside an expression refers to another concept at its version effective on the
resolution date. The dependency graph must be acyclic. Maximum depth is 5 (proposal). An approved concept may
depend only on approved concepts. A change to a dependency marks every dependant "re-validation needed", re-runs
its tests, and notifies its owner. Until re-validated, the dependant continues to work and its answers carry a
"dependency changed" note.

**Composition at question time.** "Wholesale customers with recent transactions to high-risk jurisdictions" is
three concepts joined by declared links. Composition is done by the planner in the IR, not by creating a fourth
concept. If the same composition is asked often, the usage log proposes it as a verified question.

## 7. Compilation to the query IR

```mermaid
flowchart LR
  Q[Typed query spec with concept refs and parameter values] --> R[Resolve versions as of the resolution date]
  R --> X[Expand dependencies, bind parameters]
  X --> P[Parse expressions with sqlglot, validate against allow-list and canonical model]
  P --> I[Emit IR: Filter, Link, Aggregate, TimeWindow]
  I --> PL[Existing planning pipeline: policy, source resolution, pushdown, read-only re-validation]
  PL --> EV[Evidence item with concept versions, parameters, compiled IR and native query text]
```

Rules:

1. The expression language is the restricted scalar SQL subset already defined for mappings (data-model section
   7.2), with column references restricted to canonical attributes of the concept's entity. Three additions are
   allowed and nothing else: `concept('id', param => value)`, `param('name')` (also written `:name`), and
   `in_set('value_set_id')`.
2. Conditions on linked records are written in the structured `linked` block, not as subqueries. The link must be
   declared in the canonical model or a mapping. The compiler emits a bounded semi-join plan. This keeps the
   "no subquery, no table reference" rule intact.
3. Compilation is a pure function of (concept versions, parameter values, canonical model version, mapping
   versions). Same inputs, same IR, same native query text. A property test asserts this.
4. The compiled output passes through the same validators as any other IR: policy and entitlement checks, the
   mandatory time window on event entities, budgets, and the read-only re-validation of emitted SQL.
5. Classification propagates. A concept over a special-category attribute inherits that classification, and policy
   may forbid its use by role or its description reaching a given model tier.
6. A concept whose attributes are unmapped, or mapped with failing data quality, compiles to a refusal with the
   reason ("segment_code is not mapped for source X"). The existing rule that failing data quality blocks a
   "close" recommendation applies to concept inputs as well.

## 8. How the planner resolves a term

```mermaid
flowchart TD
  U[User question] --> T[Term spotting: deterministic match on names and synonyms, then candidate retrieval]
  T --> C[Candidate set: up to 8 concept cards]
  C --> M(Model fills the typed query spec: concept ids, parameter values, or 'undefined term')
  M --> V[Validator: ids exist, user may use them, scope and status allowed for this purpose]
  V -->|one clear concept| K[Compile deterministically]
  V -->|several plausible| A[Ambiguity path, section 9]
  V -->|none| N[Missing-definition path, section 9]
  K --> E[Execute through the planner; record concept versions in evidence]
```

1. **Term spotting is deterministic first.** The question is normalised (case, plural, hyphenation) and matched
   against preferred names, synonyms and near-misses with an Aho-Corasick style scan. Exact matches are the common
   case and need no model.
2. **Retrieval second.** Remaining noun phrases are looked up with lexical search over names, synonyms and
   descriptions, fused with a vector lookup where an embedding model is configured. The library is small (hundreds
   to a few thousand concepts), so lexical search carries most of the load.
3. **The model sees concept cards, not definitions.** A card is id, preferred name, one-line description,
   entity, parameters with defaults, and status. About 60 to 120 tokens each. The predicate text is not needed for
   selection and is left out, which also keeps methodology detail out of prompts.
4. **The model's output is a typed query spec** that names concept ids and parameter values in designated fields.
   It has no field in which to write a predicate for a defined term. If it places an ad hoc filter on an attribute
   that a matched concept already governs, the validator rejects the spec once with a hint, then falls to the
   ambiguity path.
5. **Precedence between scopes.** For exploration, a user's personal concept wins over a shared one of the same
   name, and the answer says so. For triage, indicators and narrative, only approved shared concepts are visible to
   resolution at all.
6. **Near-misses force a question.** If the user's phrase matches a `near_misses` entry, the planner asks instead
   of choosing.
7. **Caching.** The name and synonym index is built per library version and held in memory. Compiled IR is cached
   by (concept id, version, parameter values, mapping version). Concept cards are a stable prompt prefix per
   library version, which suits provider-side prompt caching where the firm's tier terms allow it.

## 9. Ambiguity and missing definitions

Three paths, chosen by policy and by what the user is doing.

| Situation | Default behaviour |
|---|---|
| Two or more approved concepts match (the firm has both a booking-entity and a segment-code meaning of "wholesale") | Ask. Show each candidate with its one-line description, owner and current row count. The user's choice is recorded for the conversation, and may be saved as a personal preference |
| No concept matches, and discovery has candidates (a column named `seg_cd` with a value `W`, a code-list entry "Wholesale") | Show up to three candidate definitions, each with its row count and three masked sample rows, plus "none of these". The choice creates a personal draft concept |
| No concept matches and there are no candidates | Ask the user what they mean. Offer the teach-in-chat flow (section 15.3) |
| The user says "just go ahead" or the session is non-interactive | Proceed on the top candidate as an **assumption** |

**The assumption rule.** An answer that used an assumption, a personal concept or a draft is marked at three
levels:

1. The answer text opens with the assumption in plain words: "Assuming wholesale means segment code W or WI (not
   an approved definition)."
2. The evidence item carries `definition_basis: assumed | personal | draft | approved`, with the lowest basis of
   any concept used.
3. A deterministic guard in the graph refuses to attach any evidence item whose basis is not `approved` to a triage
   recommendation, an indicator evaluation or a narrative export. The refusal is visible: "This result rests on an
   unapproved definition of 'wholesale customer' and cannot support a recommendation. Request approval or use the
   approved concept."

The guard reuses the trust-label mechanism already planned for evidence derived from untrusted text
(privacy-llm-boundary section 5.3, item 4). The label travels with derived handles: a table joined from an assumed
result is itself assumed.

Non-interactive runs (batch triage, shadow mode) never take the assumption path. An undefined term in a triage
plan is a plan failure and is logged as a coverage gap.

Every miss is logged as an unanswered-term event with the phrase, the user's role and what they chose. The weekly
gap report ranks these, and they drive the next round of bootstrap material requests
([knowledge-bootstrap.md, section 8](knowledge-bootstrap.md)).

## 10. Tests, drift and verified queries

| Test kind | What it asserts | Proposed automatically from |
|---|---|---|
| `share_of_entity` | The predicate selects between min and max of the entity's rows | The live profile at draft time, with a band of plus or minus 50% relative, floored at one row |
| `cardinality` | A value set has between min and max members | Current size |
| `must_include`, `must_exclude` | Named records are in or out. Stored as `hash_ref` of the source key | Reviewer picks from the preview; the bootstrap proposes boundary rows near each threshold |
| `subset_of`, `disjoint_with`, `partition_of` | Set relations with other concepts (retail and wholesale do not overlap; segments together cover all customers) | Code-list structure and observed overlap of zero |
| `values_exist_in_reference` | Every value is valid in a reference list | Attribute type |
| `observed_overlap` | Enough of the listed values occur in data for the list to be about this data | Profile |
| `param_bounds` | Compilation succeeds at default, minimum and maximum parameter values | Parameters |
| `drift` | The share or count has not moved more than a set fraction over a window | Baseline at approval |
| `fixture` | On the synthetic dataset the concept returns exactly the expected rows | Shipped example concepts and the evaluation set |

Tests run at draft preview, before approval, on every change to a dependency or mapping, and on a schedule
(daily by default, through the job queue, using aggregate-only queries under the same budgets as any other read).
A failing test on an approved concept does not disable it. It raises an alert to the owner, puts a visible warning
on the concept and on answers that use it, and, for concepts used by indicators, lowers the confidence cap in the
same way as a failing data-quality check. **Judgement:** disabling on failure would turn a data incident into an
outage; a warning plus the existing data-quality gate on "close" is the right severity.

**Verified questions.** A verified question is a natural-language question paired with a stored query plan in IR
that references concepts by id. It has three uses: as a retrieval-time example for the planner, as a regression
test, and as a starter question in the UI. When a user's question matches a verified question's shape and differs
only in parameters and limit, the stored plan is used directly, and the answer is labelled "verified question".
Verified questions are proposed from two places: reporting SQL found during bootstrap, translated to IR where all
its relations are mapped, and repeated question shapes in the usage log. Both go through review.

## 11. Lifecycle, approval and segregation of duties

```mermaid
stateDiagram-v2
  [*] --> draft: taught in chat, extracted by bootstrap, imported
  draft --> in_review: author submits with passing tests
  in_review --> draft: changes requested
  in_review --> approved: approver signs, effective date set
  approved --> in_review: new version proposed (old version stays active)
  approved --> retired: owner retires, effective end date set
  retired --> [*]
```

| Scope | Who may create | Who approves | Where usable |
|---|---|---|---|
| Personal | Any analyst, in chat | Nobody | That user's exploration only. Marked in every answer |
| Team | Senior investigator | A second senior investigator in the team | Exploration by the team. Not triage, indicators or narrative |
| Shared | Concept author (analyst, senior investigator, data engineer, or the bootstrap pipeline acting for a named requester) | The concept owner, who must not be the author; plus a second-line reviewer when `usable_in` includes triage, indicator or narrative | Everything listed in `usable_in` |

Rules:

- The author never approves. The model never approves. An approval is a signed record: who, when, which version,
  which test results.
- An owner is mandatory for shared concepts. An owner is a group, not a person, so that staff moves do not orphan
  definitions. Concepts whose owner group has no members are reported weekly.
- Promotion from personal to shared copies the concept into a new draft with the original author recorded.
  Personal concepts are never edited by others.
- Retirement is by effective end date. Retired concepts stay resolvable for replay and for questions asked "as of"
  an earlier date.
- Emergency change (a wrong definition is producing wrong answers): the owner can suspend a version at once, which
  reverts resolution to the previous approved version or to "undefined". Suspension is logged and reviewed after
  the fact.

**Roles.** The role catalogue in [security-secrets.md, section 10.2](security-secrets.md) has no role for owning a
business definition. This design needs two additions to that catalogue and its permission matrix: a **concept
owner** attribute (held by data owners and policy owners, scoped to a concept namespace such as `party.*`) and the
capability rows "propose shared concept" and "approve shared concept". Segregation rule: a principal may not approve
a concept they authored, and a platform or connector administrator may not approve any.

## 12. Versioning, effective dates, time travel and replay

Two time axes are kept apart.

- **Definition time.** Each version has `effective.from` and `effective.to`. Resolution takes a date and returns
  the version in force on it. The default date is today. A user can ask "wholesale customers as the term was
  defined in March"; the planner sets `definition_as_of` and the answer states which version was used.
- **Data time.** The window of records queried, and for sources that keep history, the state of the records as of
  a date. Whether a customer *was* wholesale in March depends on whether the source keeps segment history. If the
  mapping declares a history table or validity columns, the compiler adds the validity condition. If not, the
  answer says: "Current segment used; the source keeps no segment history."

Versions are immutable. Any change to `definition`, `parameters`, `depends_on`, `entity` or value-set contents
creates a new version. Changes to synonyms, description or tests create a revision within the version (`3.2`) and
do not change compiled output; they are still logged and reviewed by the owner.

**What every answer records** (in the evidence item, section 10.2 step 8 of the data-model document):

- concept id, version and revision for each concept used, including dependencies after expansion;
- parameter values and their source (default, context, user);
- `definition_as_of` and the reference date;
- library version (a hash over all approved concept versions);
- definition basis (approved, draft, personal, assumed);
- the compiled IR and native query text, as today.

**Replay** follows the three meanings in PLAN section 9. Reconstruct returns the stored record. Re-verify
recompiles the recorded concept versions and checks the IR matches the stored IR; it does not re-query the source.
Re-generate may call the model again and reports agreement only. A fourth, optional operation is useful here:
**re-evaluate under the current definition**, which runs the same question with today's version and shows the
difference in rows. It answers "would this have been different under the new definition?" for change-impact
analysis before an approval.

## 13. Multi-source and cross-system concepts

- **One concept, several sources.** The concept is written once over canonical attributes. Each mapping makes it
  work for its source. Where two source systems use different codes for the same segment, the mapping's enum map
  carries the difference and the concept stays single.
- **Attribute available in only some sources.** The compiler reports partial coverage: "wholesale customer is
  evaluable for 2 of 3 customer sources; source C does not map segment_code". The answer carries that note, and
  the existing sample-cannot-prove-absence rule applies to the uncovered part.
- **Same term, different meaning by legal entity or jurisdiction.** Model as variants of one concept selected by a
  context key, not as separate concepts with the same name:

  ```yaml
  variants:
    - when: {legal_entity: [UK-BANK]}
      definition: {where: "segment_code in ('W','WI')"}
    - when: {legal_entity: [EU-BANK]}
      definition: {where: "booking_unit = 'CIB'"}
  ```

  The variant used is recorded. A question spanning both entities runs each variant on its own scope and labels
  the union.
- **Concepts that join systems** (a customer is "PEP-linked" if the screening system holds a confirmed hit for any
  related party in the KYC system). These are `linked` predicates over declared links. Cross-source joins are done
  locally in DuckDB by the existing semi-join strategy. The key used for the join and its match rate are part of the
  evidence, since a poor key silently shrinks the result.
- **Materialised flag versus definition.** Many firms compute the flag in a nightly job and store it. The concept
  should point at the stored flag where one exists, so that ELLA agrees with the firm's other systems, and cite the
  job as the derivation. The bootstrap pipeline's reconciliation step checks that the flag and the re-derived
  predicate select the same rows and reports the difference
  ([knowledge-bootstrap.md, section 6](knowledge-bootstrap.md)).

## 14. Metrics

A metric is a concept of type `metric`. It uses the same lifecycle, tests, resolution and recording.

```yaml
apiVersion: ella.concepts/v1
kind: Concept
id: metric.cash_deposit_total
version: 1
type: metric
entity: Transaction
names: {preferred: total cash deposits, synonyms: [cash in, cash credits]}
definition:
  metric_type: simple            # simple | ratio | derived | cumulative
  measure: {agg: sum, expr: amount_reporting_ccy}
  filter: "concept('txn.cash_deposit')"
  time_dimension: booked_at
  default_grain: month
  allowed_group_by: [Account, Party, branch_code, channel]
  null_handling: exclude
tests:
  - {kind: non_negative}
  - {kind: reconciles_with, concept: metric.cash_deposit_count, relation: "total >= count * 0.01"}
```

Rules taken from MetricFlow's model: four types only. A ratio metric names a numerator and a denominator metric. A
derived metric is an arithmetic expression over other metrics. A cumulative metric has a window. A metric compiles
to the IR's `Aggregate` operator and its fixed list of aggregate functions. Group-by is restricted to
`allowed_group_by`, which prevents fan-out errors from joins the author did not intend.

The model never types a metric value. It asks for the metric by id, receives a handle, and view specs reference the
handle, as the UI document already requires.

Indicators in indicator packs already carry their own logic. Where an indicator's logic uses a firm term ("cash
deposits by a cash-intensive business"), the pack should reference the concept id, so the indicator and a chat
answer cannot disagree about what the term means. That is a change to the pack format in
[typologies-and-indicator-packs.md](typologies-and-indicator-packs.md): an optional `concepts:` block listing the
ids and minimum versions an indicator needs.

## 15. User interface

Conventions follow [ui-ux.md](ui-ux.md): `¦` marks machine ink; chips open the cited record; everything is
keyboard-operable.

### 15.1 "How this was answered" panel

Opens from any assistant answer or rendered view (`h`). It is the user-facing form of the evidence record.

```
+--------------------------------------------------------------------------------------------------+
| HOW THIS WAS ANSWERED                                         answer a_5521   basis: DEFINED     |
+--------------------------------------------------------------------------------------------------+
| Question   show me 5 wholesale customers with recent transactions to high-risk jurisdictions     |
|                                                                                                  |
| Terms      wholesale customer   party.wholesale_customer v3   approved 18 Nov   [inspect]        |
|            recent               time.recent v2   days = 30 (default)            [change]         |
|            high-risk jurisdiction  geo.high_risk_jurisdiction v14  61 countries [inspect]        |
|                                                                                                  |
| Plan       Party where wholesale customer                                                        |
|             -> accounts -> transactions in window 06 Nov to 06 Dec                               |
|             where counterparty country in high-risk jurisdiction                                 |
|            limit 5, ordered by latest transaction                                                |
|                                                                                                  |
| Sources    customer master (mapping v7)   payments index (mapping v12)                           |
| Coverage   2 of 2 customer sources. Segment history not kept: current segment used.              |
| Rows       214 customers matched; 5 shown; not sampled                                           |
| Evidence   [EV-000812] [EV-000813]            Native queries [show]   Verified question: no      |
+--------------------------------------------------------------------------------------------------+
| [i] inspect term  [p] change parameter  [d] dispute a definition  [x] open in explorer           |
+--------------------------------------------------------------------------------------------------+
```

When the basis is not `DEFINED` the header reads `ASSUMED` or `PERSONAL` with a warning icon and text, and the
first line of the panel states which term lacked an approved definition. Colour is not the only signal.

The view-spec envelope ([ui-ux.md, section 4.3](ui-ux.md)) needs two added fields so that any table, chart or graph
shows its basis: `definitionBasis` and `concepts` (a list of id, version and parameter values). The server
validator fills them from the evidence record. The model does not write them.

### 15.2 Concept inspector

```
+--------------------------------------------------------------------------------------------------+
| CONCEPT  wholesale customer      party.wholesale_customer   v3  APPROVED   effective 01 Apr 2026 |
+----------------------------------------------+---------------------------------------------------+
| DEFINITION                                   | SOURCE                                            |
| Entity: Party                                | Customer segmentation policy v5, p.7 para 3       |
| segment_code in ('W','WI')                   |  "Wholesale customers are those assigned          |
| and relationship_status != 'CLOSED'          |   segment W or WI"                  [open]        |
| and not internal entity  [party.internal..]  | etl/customer_flags.sql lines 112-131 @4be7a1d     |
|                                              |                                     [open]        |
| Also called: wholesale client, WB customer   | Conflict cf_0044 (resolved): policy mentions a    |
| Not the same as: corporate customer          |  turnover band; owner confirmed segment code      |
+----------------------------------------------+---------------------------------------------------+
| TESTS  5 of 5 passing   last run 06 Dec 04:10         | USED BY                                  |
| share of Party  3.7%  (expected 2 to 6%)              | indicators: 3   verified questions: 4    |
| must include 2  must exclude 1  disjoint with retail  | concepts: party.high_value_wholesale     |
| drift 30d  +1.1%                                      | answers in last 30 days: 187             |
+-------------------------------------------------------+------------------------------------------+
| PREVIEW (masked)  214 of 5,790 parties            [rehydrate: needs authorisation]               |
| PARTY_0041  seg W   status ACTIVE   opened 2019        PARTY_0388  seg WI  status ACTIVE         |
+--------------------------------------------------------------------------------------------------+
| Owner: wholesale-data-owners   Approved by: u_88a2 18 Nov   Versions: v1 v2 [v3]   [diff v2..v3] |
| [e] propose change  [t] run tests  [v] versions  [u] usage  [y] export YAML                      |
+--------------------------------------------------------------------------------------------------+
```

### 15.3 Teach-in-chat

```
You:    show me 5 wholesale customers
ELLA: ¦ "Wholesale customer" has no approved definition here. I found three candidates:
      ¦   1  segment_code in ('W','WI')          214 parties   from: customer master code list
      ¦   2  booking_unit = 'CIB'                 171 parties   from: column values
      ¦   3  annual_turnover >= 25,000,000         96 parties   from: segmentation policy v5 p.7
      ¦   4  none of these, I will describe it
      ¦ Pick one to continue. Your choice is saved as a personal definition and marked in answers.
You:    1, but leave out closed relationships
ELLA: ¦ Draft: Party where segment_code in ('W','WI') and relationship_status != 'CLOSED'
      ¦ Selects 201 of 5,790 parties (3.5%).  Preview: PARTY_0041, PARTY_0388, PARTY_0412 ... [open]
      ¦ Excluded by your change: 13 closed.
      ¦ [Use for this conversation]  [Save as personal]  [Submit as shared draft for approval]
```

How the draft is built: the user's wording goes to the model with the candidate cards and the list of canonical
attributes of the entity. The model returns a structured edit (attribute, operator, value from the attribute's code
list), not an expression string. Code assembles the expression, validates it, and runs the preview. A user with the
right role may also type the expression directly in the inspector's editor, which is validated the same way.

Submitting as a shared draft opens the concept in the knowledge-review workspace
([knowledge-bootstrap.md, section 7](knowledge-bootstrap.md)) with the owner group proposed from the attribute's
data owner.

## 16. Storage and export

Concepts live only in ELLA's own PostgreSQL store. Nothing is written to a source system, a catalogue or the
firm's repositories.

| Table | Content |
|---|---|
| `concept` | Stable id, type, entity, namespace, current pointers |
| `concept_version` | Immutable definition as canonical JSON, content hash, effective dates, status, signatures |
| `concept_name` | Preferred name, synonyms, near-misses, language, with a lexical index and an optional vector column |
| `concept_dependency` | Edges between versions |
| `value_set_version` | List contents with effective dates and source citation |
| `concept_test`, `concept_test_run` | Test definitions and results over time |
| `verified_question` | Question text, plan IR, verification record |
| `concept_citation` | Links to the provenance tables shared with the TM profile (artefact version, chunk, span hash, or repository, commit, path, line range) |
| `concept_review_decision` | Accept, edit, reject, approve events with actor and reason |
| `library_version` | Hash over all approved versions at a point in time; referenced by evidence items |
| `unanswered_term` | Miss log for the gap report |

Every write to these tables is an audit-log event in the hash-chained log.

**Export and git.** Any concept, namespace or whole library exports as one YAML file per concept, in a
deterministic key order so that diffs are readable. The export contains no personal data: `must_include` and
`must_exclude` references are hashes, and preview rows are never exported. Two operating modes:

- **Store-authoritative (default).** Approval happens in the UI. Each approval also writes the YAML export of the
  new library version to the object store, and optionally to a directory the firm mirrors into its own git by its
  own job. ELLA holds no push credentials.
- **Git-authoritative (optional).** The firm reviews concept YAML in its own repository and merge process, builds a
  signed bundle, and ELLA loads the bundle read-only. Teach-in-chat then produces only personal concepts and
  export-ready drafts. This matches the "governed artefacts live in version control" statement in
  [model-risk-governance.md, section 15.4](model-risk-governance.md) literally; the default mode meets its intent
  through signed versions and the audit log.

## 17. Model-risk and audit treatment

The regulatory analysis is in [regulatory-map.md](regulatory-map.md) and
[model-risk-governance.md](model-risk-governance.md) and is not repeated. What this design adds:

- **Approved concepts are controlled model inputs.** They join the list in model-risk-governance section 15.1 of
  things whose change is a model change. Proposed classes: a concept referenced by an indicator pack, a rubric or a
  TM profile link is **moderate** (golden run with paired comparison, owner and second-line approval). Any other
  shared concept is **minor** (tests pass, owner approval, reported monthly). A value-set refresh that follows a
  published policy list is minor if the owner signs it. Personal concepts are outside change control because the
  guard keeps them out of governed outputs; their use is still logged.
- **Evaluation.** The golden sets gain a family of business questions with known result sets
  ([knowledge-bootstrap.md, section 10](knowledge-bootstrap.md)). A concept change that alters any golden result is
  shown in the approval diff.
- **KRIs** (proposals): share of chat answers with basis `assumed` (target under 10% after onboarding); number of
  approved concepts with failing tests; number with no owner; median age of unanswered high-frequency terms;
  count of guard refusals (an assumed result that someone tried to attach to a recommendation).
- **Audit questions this design can answer from the store:** what did "wholesale customer" mean on a given date,
  who approved it, on what source, and which answers and recommendations used that version.
- **Inventory.** The concept library version is added to the version set recorded in every recommendation
  record, beside the prompt set, indicator pack and mapping versions.

## 18. Interoperability: import and export

Importers produce **draft** concepts with `origin: imported` and a citation to the file and key path. They go
through the same review as anything else. An imported definition is written over the firm's physical or semantic
names, so each importer needs the mapping to translate to canonical attributes. Where a referenced column is not
mapped, the draft is kept with status "blocked: unmapped attribute" and appears in the coverage report.

| Source | What is read | Notes |
|---|---|---|
| dbt `semantic_manifest.json` and `manifest.json` | Metrics, measures, dimensions, saved queries, model and column descriptions | Artefact files only. We never run dbt (see knowledge-bootstrap section 4) |
| LookML files | `yesno` dimensions, filters, measures, explore joins | Through `lkml` (MIT), pinned; SQL fragments parsed by sqlglot |
| Cube YAML models | Segments, measures, dimensions, joins | YAML only. JavaScript model files are not executed and are parsed as text for static object literals where possible |
| Ossie (formerly OSI) files | Datasets, relationships, dimensions, metrics | Through the project's Python SDK if its dependency tree passes the licence gate `[UNVERIFIED]`, otherwise our own reader over the published JSON Schema |
| Catalogue glossary exports | Terms, descriptions, owners, linked columns | Terms without logic become glossary entries and unanswered-definition prompts for the owner |
| Verified-query files from other tools | Question and SQL pairs | SQL is translated to IR if every relation is mapped; otherwise kept as a reference example that the planner never executes |

Export to Ossie is deferred until the format has a stable release. Our concept types map onto it only in part: it
has no lifecycle, effective dating or citation fields, so an export would carry those as extension metadata.

## 19. Risks and open questions

| # | Risk or question | Position |
|---|---|---|
| 1 | The expression subset is too small for real definitions (windowed behaviour, "first transaction after onboarding", peer comparisons) | The `linked` block covers counts, sums and existence over a window. Anything beyond that should be an indicator or a named analysis function, not a concept. Track the share of bootstrap candidates that could not be expressed |
| 2 | Synonym collisions between teams | Near-miss lists, the ambiguity path, and a lint that flags two approved concepts sharing a synonym |
| 3 | Concept sprawl: hundreds of near-duplicate personal concepts | Personal concepts expire after 180 days without use (proposal); promotion review shows similar existing concepts by predicate overlap on data |
| 4 | Owners do not respond to approval requests | Queue ageing shown on the governance dashboard; drafts remain usable for exploration with the assumed label |
| 5 | A wrong approved definition is trusted more than a model guess would be | Tests with examples, the preview at approval, drift alerts, and the dispute action in the answer panel |
| 6 | Users learn to ignore the "assumed" label | The guard does not depend on users noticing. The KRI on assumed share shows whether the library is keeping up |
| 7 | Concepts leak methodology to a cloud model | Cards sent to the model omit predicates; thresholds in parameters are sent only where the model needs to explain them, under the tier policy for TM methodology |
| 8 | Evaluating concepts costs source load | Tests use aggregate-only queries, replicas where declared, and the existing budgets; schedule is configurable |
| 9 | Segment history is absent in most sources, so "as of" questions are approximate | Stated in the answer each time. No workaround without source history |
| 10 | Open: should an analyst be able to see a concept's predicate if they cannot see the underlying attribute? | Default no: the inspector shows description and counts only |
| 11 | Open: language. Synonyms in several languages for one concept | Schema allows a language tag on names; retrieval by language is a post-MVP item |

## 20. Sources

- dbt MetricFlow: https://github.com/dbt-labs/metricflow , https://pypi.org/project/metricflow/ ,
  https://docs.getdbt.com/docs/build/metrics-overview , https://docs.getdbt.com/docs/build/saved-queries
- dbt Fusion licences: https://github.com/dbt-labs/dbt-fusion/blob/main/LICENSES.md
- Cube: https://github.com/cube-js/cube/blob/master/LICENSE , https://cube.dev/docs/product/data-modeling/reference/cube
- LookML: https://cloud.google.com/looker/docs/what-is-lookml ; parser https://github.com/joshtemple/lkml
- Malloy: https://github.com/malloydata/malloy/blob/main/LICENSE , https://docs.malloydata.dev/documentation/
- Apache Ossie (incubating): https://github.com/apache/ossie
- Snowflake Cortex Analyst verified query repository:
  https://docs.snowflake.com/en/user-guide/views-semantic/verified-query-repository
- Databricks Genie trusted assets: https://docs.databricks.com/aws/en/genie/trusted-assets
- BIRD: https://arxiv.org/abs/2305.03111 , https://bird-bench.github.io/
- EntSQL: https://arxiv.org/abs/2606.03363
- Text-to-SQL for Enterprise Data Analytics: https://arxiv.org/abs/2507.14372
- Bounded Semantic Planning and Deterministic Compilation: https://arxiv.org/abs/2608.16663
- Spider 2.0: https://arxiv.org/abs/2411.07763 , https://spider2-sql.github.io/
- dbt Labs benchmark post: https://docs.getdbt.com/blog/semantic-layer-vs-text-to-sql-2026
- WrenAI licence: https://github.com/Canner/WrenAI/blob/main/LICENSE ; Vanna: https://github.com/vanna-ai/vanna
- sqlglot: https://github.com/tobymao/sqlglot

Not verified: the exact field names of the Snowflake verified-query YAML and the wording of the Databricks trusted
label (both from search summaries); Spider 2.0 figures; the dependency licences of the Ossie Python SDK; Cube's
per-package licence split beyond the top-level LICENSE statement.
