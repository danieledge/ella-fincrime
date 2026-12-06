# Plugin Framework and Read-Only Enforcement

Status: design proposal, nothing built. Date of research: 2026-12-06.
Audience: senior engineers, security architects, CISO reviewers, connector authors.
Related documents: `docs/architecture.md`, `docs/data-model-and-semantic-layer.md`, `docs/security-secrets.md`,
`docs/privacy-llm-boundary.md`, `docs/licence-analysis.md`, `docs/agent-graphs.md`, `docs/self-discovery.md`
(source profiling and connection-time read-only verification), `docs/tm-knowledge-onboarding.md` (knowledge-source
plugins and MCP metadata providers).

Conventions used here: **Fact** means a cited, checked statement. **Judgement** means the author's design opinion.
`[UNVERIFIED]` marks a statement that was not checked against a primary source in this research pass (section 21
lists them). Legal and regulatory points are flagged "needs professional review".

## Table of contents

1. Purpose, scope and design principles
2. Architecture at a glance
3. The read-only capability model
4. The connector protocol (language-neutral)
5. The connector SDK (Python first)
6. The connector manifest
7. Capability negotiation
8. Versioning and compatibility policy
9. Plugin runtime and sandboxing
10. Network egress controls
11. Layered read-only enforcement
12. Query validators in detail
13. Residual risks that remain after all layers
14. Authentication to sources: delegated user versus service account
15. Source-system load protection
16. Generic connector classes
17. MCP compatibility assessment
18. Connector test kit and certification levels
19. Signing, provenance and the registry / marketplace story
20. The platform's own store, feedback capture and narrative export: why they are not "workflow"
21. Verification notes, open questions and challenges to the baseline

---

## 1. Purpose, scope and design principles

The platform reaches every external system (transaction-monitoring platforms, case managers, search indices,
warehouses, screening engines, KYC stores, document stores, order and settlement systems) through **connectors**.
A connector is a plugin: a separately packaged, separately versioned, separately sandboxed program that translates
a small, fixed set of read operations into whatever the source system speaks.

The plugin framework has to satisfy one product-defining constraint and several ordinary engineering ones.

**The hard constraint.** The assistant never writes to a source system and never performs workflow in one. This
document treats that as a security property to be enforced and evidenced by architecture. A system prompt saying
"do not write" is not a control. The property must hold if the LLM is fully compromised by prompt injection, if a
connector author makes a mistake, and if a connector is malicious.

**Design principles (judgement).**

| # | Principle | Consequence |
|---|-----------|-------------|
| P1 | Absence beats prohibition | The protocol has no write verb. There is nothing to forbid, mis-configure or jailbreak. |
| P2 | Defence in depth, each layer independently sufficient for its threat | Credentials, SDK surface, validators, egress proxy and sandbox each block writes on their own. |
| P3 | The LLM is never a principal | The model never holds credentials, never forms raw wire requests, never chooses hosts. It emits typed, validated intents. |
| P4 | Connectors are untrusted code; sources return untrusted data | Process isolation for the first; taint-tracking and the tokenisation gateway for the second. |
| P5 | Declarative before imperative | The manifest declares what a connector may do; the runtime enforces the declaration; tests compare behaviour to declaration. |
| P6 | Evidence is a first-class output | Every connector result carries provenance sufficient to build an evidence-ledger item and to replay the query. |
| P7 | Boring, permissive technology | gRPC, Protocol Buffers, OCI containers, standard Kubernetes controls; every bundled piece MIT/BSD/Apache-2.0/MPL-2.0. |
| P8 | Be a good guest | Source systems are production banking systems. Rate limits, cost estimation and circuit breakers are mandatory, not optional. |

**Out of scope here.** The canonical data model and mapping language (see `docs/data-model-and-semantic-layer.md`),
the PII tokenisation gateway (see `docs/privacy-llm-boundary.md`), and secrets back-ends (see
`docs/security-secrets.md`) are specified elsewhere; this document defines the interfaces to them.

---

## 2. Architecture at a glance

```mermaid
flowchart LR
  subgraph Core["Platform core (trusted)"]
    AG[LangGraph agent graphs]
    TB[Tool broker<br/>typed read intents only]
    PE[Policy engine<br/>OPA]
    QV[Query validators<br/>SQL / DSL / Cypher / GraphQL]
    CH[Connector host<br/>lifecycle, mTLS, quotas]
    EL[(Evidence ledger<br/>PostgreSQL + object store)]
    TG[Tokenisation gateway]
    SB[Secret broker<br/>references only]
  end
  subgraph Sandbox["Connector sandbox (untrusted code, one pod per connector instance)"]
    CP[Connector process<br/>SDK + adapter code]
    EP[Egress proxy sidecar<br/>host + method + path allow-list]
  end
  subgraph Ext["Source systems (customer-operated)"]
    S1[(Search-index store)]
    S2[TM platform]
    S3[Case manager]
    S4[(Warehouse)]
  end
  AG -->|tool call: verb + canonical query| TB
  TB --> PE
  TB --> QV
  TB -->|gRPC over mTLS| CH
  CH -->|gRPC over mTLS / UDS| CP
  SB -. short-lived read-only credential, mounted or leased .-> CP
  CP -->|all outbound traffic| EP
  EP -->|read-only requests| S1 & S2 & S3 & S4
  CP -->|result pages + provenance| CH
  CH --> EL
  EL --> TG
  TG -->|handles + tokenised summaries| AG
```

Key properties visible in the diagram:

- The agent talks to the **tool broker**, never to a connector and never to a source. The broker exposes only the
  seven read verbs of section 3 as typed tools.
- Connector code runs in its own pod with no route to anything except its egress proxy and the connector host.
- Credentials flow from the secret broker to the connector sandbox. They never pass through the agent graph, the
  LLM context, the evidence ledger or logs.
- Raw results go to the evidence ledger first, then through the tokenisation gateway. The agent receives handles
  and compact tokenised summaries.

---

## 3. The read-only capability model

### 3.1 The seven verbs

The connector protocol defines exactly seven operations. All are safe (no intended state change in the source) and
idempotent from the platform's point of view.

| Verb | Purpose | Typical source mapping |
|------|---------|------------------------|
| `discover` | List the datasets, indices, tables, entity types and alert queues the credential can see | catalogue or metadata APIs, `information_schema`, index listing |
| `describe` | Return the schema of one dataset: fields, types, cardinality hints, sample-free statistics, classification hints | mapping or column metadata |
| `search` | Filtered, sorted, paged retrieval of records expressed in the canonical query model | search DSL, SQL `SELECT`, REST list endpoints |
| `get` | Fetch one or a small batch of records by identifier, including attachments by reference | get-by-id APIs |
| `aggregate` | Group-by, metrics, histograms, top-N, cardinality, pushed down to the source | aggregations, `GROUP BY` |
| `traverse` | Bounded graph expansion: neighbours, paths, sub-graph around seeds, with hop and fan-out caps | graph query languages, network APIs of entity-resolution platforms |
| `stream` | Server-streamed large extract into the platform's object store as Parquet, for the per-investigation DuckDB workspace | scroll or cursor APIs, bulk export reads |

Two further RPCs exist for lifecycle only and touch no source data: `GetManifest` and `Health`.

### 3.2 Why no write verb exists

**Judgement.** A permission flag such as `allow_write: false` is the wrong design, because a flag can be flipped by
configuration drift, by a well-meaning administrator under delivery pressure, or by a future feature request. The
protocol therefore has no message type, no RPC and no SDK class that can express create, update, delete, assign,
comment, close, escalate, attach, acknowledge or transition. Adding one would be a breaking protocol change that
requires a new major protocol version, a governance decision recorded in the change log, and a change to the
product's intended-use statement (see `docs/model-risk-governance.md`).

This matters for regulators and model-risk reviewers: the claim "the system is advisory only" becomes a statement
about an interface definition file that can be read in ten minutes, not about the behaviour of a stochastic model.

### 3.3 How the absence is proven

The proof has four parts, each reproducible by a customer's own security team.

1. **Interface inspection.** The Protocol Buffers service definition is the complete list of things the core can
   ask a connector to do. It is published, versioned and small. A reviewer can enumerate the RPCs.
2. **Static conformance.** CI runs a conformance linter over every connector (section 18.3) that fails the build on
   write-capable client calls, non-allow-listed HTTP methods, and write keywords in embedded query templates.
3. **Runtime denial evidence.** The egress proxy and validators log every denied request. A scheduled
   **negative-test probe** (a canary connector that deliberately attempts `PUT`, `DELETE`, `POST` to a non-search
   path and a `DELETE FROM` statement) must be denied at each layer; the denials are recorded in the audit chain as
   positive evidence that the controls are live.
4. **Credential attestation.** For each connector instance, the platform records a periodic attestation of the
   effective privileges of the credential in use (for example the granted roles returned by the source's
   "who am I / my privileges" API), and raises a warning if any write privilege appears. The connector does not proceed until an administrator has
   acknowledged exactly that set of privileges, with a reason and an expiry (default 90 days); a new write
   privilege voids the acknowledgement, and the check re-runs on a schedule and at every reconnect. The warning
   stays visible in connector status for as long as it is true (ADR 0006). The source system's own
   audit log remains the authoritative external evidence; the documentation pack tells the deploying firm how to
   reconcile it against the platform's audit chain.

### 3.4 What the model sees

The agent's tools are thin wrappers over the verbs, bound to a connector instance and a canonical entity type.
Tool arguments are JSON-schema-validated canonical queries (filters, time window, projection, limit). The model
cannot supply a URL, an HTTP method, a host name, an index name outside the mapped pattern, or a raw query string
unless the connector declares a `raw_query` capability, in which case the string passes through the validators of
section 12 and is still executed under a read-only credential.

---

## 4. The connector protocol (language-neutral)

### 4.1 Transport

gRPC over HTTP/2, Protocol Buffers v3 messages, mutual TLS between connector host and connector. Within a pod a
Unix domain socket may be used. **Fact:** `grpcio` is Apache-2.0 and `protobuf` is BSD-3-Clause
([PyPI grpcio](https://pypi.org/project/grpcio/), [PyPI protobuf](https://pypi.org/project/protobuf/); versions
1.86.0 and 7.36.2 checked 2026-12-06).

### 4.2 Service outline (illustrative, not code)

```text
service Connector {            // protocol: caveat.connector.v1
  rpc GetManifest(Empty)            returns (Manifest);
  rpc Health(HealthRequest)         returns (HealthStatus);
  rpc Discover(DiscoverRequest)     returns (stream DatasetRef);
  rpc Describe(DescribeRequest)     returns (DatasetSchema);
  rpc Search(SearchRequest)         returns (stream ResultPage);
  rpc Get(GetRequest)               returns (stream Record);
  rpc Aggregate(AggregateRequest)   returns (AggregateResult);
  rpc Traverse(TraverseRequest)     returns (stream GraphPage);
  rpc Stream(StreamRequest)         returns (stream ArrowBatch);
  rpc Estimate(EstimateRequest)     returns (CostEstimate);   // dry-run cost, touches metadata only
}
```

`Estimate` is a helper for load protection (section 15); it is a read of planner or count metadata.

### 4.3 Request envelope

Every request carries:

| Field | Meaning |
|-------|---------|
| `request_id`, `trace_context` | Correlation; W3C trace context for OpenTelemetry |
| `investigation_id`, `purpose` | Purpose binding for audit; never sent to the source unless the manifest says the source requires a reason code |
| `principal` | Opaque reference to the acting analyst (for delegated auth and need-to-know checks). No credential material |
| `dataset` | A dataset reference previously returned by `discover` and approved in the semantic-layer mapping |
| `query` | Canonical query AST (filters, time window, projection, sort, limit) or, if permitted, a `raw_query` already validated by the core |
| `limits` | Hard caps applied by the core: max rows, max bytes, max duration, max hops, max fan-out |
| `page_token` | Opaque continuation token |
| `deadline` | gRPC deadline; connectors must propagate cancellation to the source |

### 4.4 Result envelope and provenance

Every response page carries a provenance block. This is what lets the core mint an evidence-ledger item.

| Field | Meaning |
|-------|---------|
| `source_system_id`, `connector_id`, `connector_version`, `mapping_version` | What produced the data |
| `native_query` | The exact query sent to the source (for replay and audit), with literal values present. Stored only in the ledger, classified at the level of the highest-classified literal |
| `native_query_hash`, `result_hash` | SHA-256 over canonical serialisation |
| `executed_at`, `source_as_of` | When the query ran; the source's own data-freshness timestamp where available |
| `row_count`, `truncated`, `sampling` | Whether limits clipped the result and how any sample was drawn (method, seed, fraction) |
| `native_record_refs` | Stable identifiers and, where the source has one, a deep-link template so the UI can open the record in the source system's own UI |
| `field_classifications` | Per-field classification as declared in the manifest and refined by the mapping |
| `warnings` | Partial shard failures, stale replicas, schema drift detected |

### 4.5 Handles, not rows

`search` returns pages to the **core**, which writes them to the evidence store and returns to the agent a handle
(`EV-…`) plus a compact summary (row count, column profile, top values after tokenisation, time range). `stream`
writes Arrow batches that the core lands as Parquet for DuckDB. The agent never receives bulk rows. Details of
summarisation are in `docs/data-model-and-semantic-layer.md`.

### 4.6 Errors

A closed taxonomy so that agents and UI can react deterministically: `UNAUTHENTICATED`, `PERMISSION_DENIED`
(source refused), `POLICY_DENIED` (platform refused), `VALIDATION_REJECTED` (validator refused, with rule id),
`LIMIT_EXCEEDED`, `COST_TOO_HIGH`, `RATE_LIMITED`, `SOURCE_UNAVAILABLE`, `CIRCUIT_OPEN`, `SCHEMA_DRIFT`,
`UNSUPPORTED_CAPABILITY`, `DEADLINE_EXCEEDED`, `INTERNAL`. Error messages from sources are treated as untrusted
text (they can contain injected instructions) and are sanitised and length-capped before any model sees them.

---

## 5. The connector SDK (Python first)

### 5.1 Why Python first, and what "language-neutral" means

**Judgement.** The backend is Python; bank integration teams commonly have Python and Java skills; most source
systems have Python clients. The SDK is therefore Python first. Because the contract is the gRPC protocol and the
manifest, a connector may be written in any language with a gRPC implementation. A Java/Kotlin SDK is the likely
second (many TM and case platforms ship JVM client libraries). The conformance suite (section 18) is
language-agnostic: it tests the running container over gRPC, not the source code.

### 5.2 SDK shape

The SDK gives a connector author:

| Component | What it does |
|-----------|--------------|
| Base classes per connector class | `SearchIndexConnector`, `SqlConnector`, `AlertFeedConnector`, `GraphAnalyticsConnector`, `CaseReadConnector`, and so on. Each requires only the verbs meaningful to that class |
| Canonical query AST and translators | Typed filter tree; reference translators to search DSL, SQL (via sqlglot), and REST query parameters |
| `ReadOnlyHttpClient` | The **only** HTTP client the SDK offers. It exposes `get()`, `head()` and `post_read(endpoint_id, body)` where `endpoint_id` must be declared in the manifest. It has no `put`, `patch`, `delete` or generic `request` method |
| `ReadOnlySqlSession` | Wraps a DB-API connection; forces read-only session settings; passes every statement through the SQL validator; exposes no `executemany`, no autocommit toggle |
| Paging, back-pressure, deadlines | Uniform cursor handling; cancellation propagation |
| Provenance builder | Produces the result envelope of 4.4 |
| Secret handle API | `secrets.get("source_api")` returns an object usable by the SDK clients; its `repr()` and string form are redacted; it cannot be serialised into a result page |
| Structured logging with redaction | Log fields are allow-listed; payloads and credentials are never logged |
| Test harness | Record/replay, contract tests, read-only conformance checks (section 18) |

### 5.3 The SDK is a convenience, not the boundary

**Judgement, and an important honesty point.** A Python SDK without write methods does not stop a determined or
careless author from importing another HTTP library and issuing a `DELETE`. The SDK makes the right thing easy and
makes violations detectable by static analysis. The actual enforcement is outside the connector's process:
credentials (L1), egress proxy (L5) and sandbox (L6) in section 11. Reviewers should not accept "the SDK has no
write verb" as sufficient on its own, and this project's documentation must not claim it is.

### 5.4 Connector author workflow

1. Scaffold from a template for the chosen connector class.
2. Fill in the manifest (section 6).
3. Implement the translation from canonical query to native query, and from native records to canonical records
   (most field renaming is done by the semantic-layer mapping, not in code).
4. Record fixtures against a non-production source, scrub them, commit them.
5. Run the test kit locally; fix conformance failures.
6. Build the OCI image with the provided hardened base; sign it; publish with SBOM and provenance.

---

## 6. The connector manifest

### 6.1 Role

The manifest is the single declaration of what a connector is, what it can do, what it needs and what it may
touch. The connector host refuses to start a connector whose runtime behaviour (observed capabilities, egress
attempts) departs from its manifest. Administrators approve a manifest, not a container.

### 6.2 Full example (illustrative)

```yaml
apiVersion: connector.caveat.dev/v1          # manifest schema version
kind: ConnectorManifest

metadata:
  id: org.example.search-index-generic        # reverse-DNS, globally unique
  name: Generic search-index store connector
  version: 1.4.2                              # connector semver
  protocol: caveat.connector.v1               # wire protocol major
  protocolMinor: 3                            # highest minor implemented
  sdk: { language: python, version: 1.6.0 }
  class: search-index                         # one of the generic connector classes (section 16)
  publisher: { name: Example Org, id: pub-7f3a, verified: false }
  licence: Apache-2.0
  description: Read-only access to document indices via index patterns and field mappings.
  homepage: https://example.org/connectors/search-index
  maturity: beta                              # experimental | beta | stable | deprecated

capabilities:
  verbs: [discover, describe, search, get, aggregate, stream]   # traverse not offered
  rawQuery:
    supported: true
    languages: [search-dsl-v2]
    validator: builtin/search-dsl             # must name a core validator; connectors cannot bring their own
  pushdown:
    filters: [eq, in, range, prefix, exists, text_match, geo_bbox, nested]
    sort: true
    projection: true
    aggregations: [terms, date_histogram, stats, cardinality, percentiles, top_hits_limited]
    joins: false
    timeTravel: false                         # can query "as of" a past time
  pagination:
    modes: [search_after, snapshot_cursor]
    maxPageSize: 1000
    stableOrdering: true
  consistency: eventual
  estimates: { rowCount: true, cost: coarse }

entities:                                     # canonical entity types this connector can serve
  - type: Transaction
    datasetsPattern: "txn-*"
  - type: Party
    datasetsPattern: "party-*"
  - type: Document
    datasetsPattern: "docs-*"

auth:
  methods:
    - id: service-oauth2-cc
      type: oauth2_client_credentials
      scopesRequired: [search.read]
      secretRefs: { client: "secret://connectors/search-index/client" }
    - id: mtls
      type: mtls_client_cert
      secretRefs: { cert: "secret://connectors/search-index/tls" }
    - id: delegated-obo
      type: oauth2_token_exchange             # RFC 8693, per-user delegated access
      audience: "https://search.example.internal"
  default: service-oauth2-cc
  leastPrivilegeProfile: profiles/search-index-readonly.md   # documented source-side role to create
  privilegeAttestation:
    supported: true                           # connector can report effective privileges of its credential
    forbiddenIfPresent: ["indices:data/write*", "indices:admin/*", "cluster:admin/*"]

dataClassification:
  maxClassification: restricted               # highest level this connector may ever return
  categories: [customer_pii, account_identifiers, transaction_content, free_text]
  specialCategoryRisk: possible               # free text may contain special-category data
  fieldHints:
    - match: "*.name"          ; class: pii.direct
    - match: "*.iban|*.account_number" ; class: pii.financial_identifier
    - match: "*.narrative"     ; class: free_text.untrusted
  residency: { dataLeavesSourceRegion: false }
  untrustedContent: true                      # outputs may carry injected instructions

egress:
  defaultDeny: true
  allow:
    - host: "{{ config.host }}"               # resolved from instance config at approval time, then frozen
      port: 9200
      tls: { required: true, minVersion: "1.2", caRef: "secret://pki/source-ca" }
      http:
        - { id: search,      method: POST, path: "^/[a-z0-9\\-\\*,_]+/_search$",  bodyValidator: builtin/search-dsl }
        - { id: msearch,     method: POST, path: "^/_msearch$",                    bodyValidator: builtin/search-dsl-multi }
        - { id: count,       method: POST, path: "^/[a-z0-9\\-\\*,_]+/_count$",   bodyValidator: builtin/search-dsl }
        - { id: get_doc,     method: GET,  path: "^/[a-z0-9\\-_]+/_doc/[^/]+$" }
        - { id: mapping,     method: GET,  path: "^/[a-z0-9\\-\\*,_]+/_mapping$" }
        - { id: field_caps,  method: GET,  path: "^/[a-z0-9\\-\\*,_]+/_field_caps$" }
        - { id: resolve,     method: GET,  path: "^/_resolve/index/.+$" }
        - { id: snapshot_cursor_open,  method: POST,   path: "^/[a-z0-9\\-\\*,_]+/_search/point_in_time$", sideEffect: source_transient_state }
        - { id: snapshot_cursor_close, method: DELETE, path: "^/_search/point_in_time$",                     sideEffect: source_transient_state }
  dns: { resolvers: cluster-default }

limits:
  rateLimit: { requestsPerSecond: 5, burst: 10, concurrent: 4 }
  perRequest: { maxRows: 10000, maxBytes: 64Mi, maxDuration: 30s }
  perInvestigation: { maxRowsPerHour: 2000000 }
  timeWindow: { maxSpan: 400d, requireTimeFilterOn: [Transaction] }
  transientState: { maxOpenCursors: 4, maxCursorTtl: 2m }
  circuitBreaker: { errorRateThreshold: 0.5, window: 60s, openFor: 120s }
  sourceTimeout: 25s

health:
  probe: { verb: discover, expectAtLeast: 1, interval: 60s, timeout: 5s }
  degradedIf: ["latency_p95 > 5s", "error_rate > 0.1"]

provenance:
  nativeQueryRecorded: true
  recordIdFields: ["_index", "_id"]
  deepLinkTemplate: null                      # this class has no user-facing record UI
  sourceAsOfField: "@ingested"

config:                                       # non-secret, per-instance settings; JSON Schema validated
  schema:
    type: object
    required: [host, indexPatterns]
    properties:
      host: { type: string, format: hostname }
      indexPatterns: { type: array, items: { type: string }, minItems: 1 }
      timeField: { type: string, default: "@timestamp" }

runtime:
  image: registry.example.org/connectors/search-index@sha256:…
  resources: { cpu: 500m, memory: 512Mi }
  sandboxProfile: standard                    # standard | hardened | microvm (section 9)
  filesystem: read-only
  user: nonroot

supplyChain:
  sbom: { format: cyclonedx, ref: "oci-referrer" }
  provenance: { slsaLevel: 3, ref: "oci-referrer" }
  signature: { scheme: sigstore-cosign, identity: "https://github.com/example-org/…" }
```

Note on syntax: the `fieldHints` rows above use `;` only to keep the example compact; the real schema uses ordinary
YAML mappings.

### 6.3 Field-by-field explanation

| Block | Purpose | Enforcement point |
|-------|---------|-------------------|
| `metadata` | Identity, connector semver, wire protocol version, SDK version, class, publisher, maturity | Registry, connector host at load |
| `capabilities.verbs` | Which of the seven verbs are implemented | Tool broker only generates tools for declared verbs; host rejects undeclared RPC use in either direction |
| `capabilities.rawQuery` | Whether a native-language query may be passed, and which **core** validator guards it | Validators run in the core, never in the connector |
| `capabilities.pushdown` | What the source can compute, so the query planner knows what to push down and what to compute in DuckDB | Query planner |
| `capabilities.pagination`, `consistency`, `estimates` | Paging modes, ordering stability, cost estimation support | Planner, load protection |
| `entities` | Canonical entity types served and dataset patterns | Semantic layer; a request for an entity or dataset outside the pattern is refused |
| `auth` | Supported authentication methods, **secret references** (never values), least-privilege profile, privilege attestation | Secret broker, attestation job |
| `dataClassification` | Highest classification, categories, field hints, residency, untrusted-content flag | Policy engine, tokenisation gateway, model-tier routing |
| `egress` | Default-deny allow-list of host, port, TLS, HTTP method, path pattern and body validator | Egress proxy and network policy (section 10) |
| `limits` | Rate limits, per-request and per-investigation caps, time-window caps, transient-state caps, circuit breaker | Connector host (authoritative) and SDK (cooperative) |
| `health` | Probe definition and degradation rules | Connector host, observability |
| `provenance` | What identifies a record natively and how to deep-link | Evidence ledger, UI citation chips |
| `config` | JSON Schema for non-secret instance settings | Admin UI form generation and validation |
| `runtime` | Image digest, resources, sandbox profile | Kubernetes admission, runtime class selection |
| `supplyChain` | SBOM, SLSA provenance, signature identity | Admission policy (section 19) |

**The `sideEffect` marker.** Some sources cannot page large results without creating short-lived server-side state
(a search snapshot cursor, a scroll context, a server-side cursor). The manifest must mark such endpoints with
`sideEffect: source_transient_state`. They are the only non-GET/HEAD/POST-read requests the egress proxy will
admit, they must be individually approved by an administrator, they are capped by `limits.transientState`, and
they are reported in the residual-risk register (section 13). A connector that can page without them (for example
`search_after` on a stable sort) should prefer to, and the `standard` certification level requires a mode that
creates no transient state to be available.

### 6.4 JSON Schema outline

The manifest is validated against a published JSON Schema (draft 2020-12). Outline:

```text
ConnectorManifest
├─ apiVersion            const "connector.caveat.dev/v1"
├─ kind                  const "ConnectorManifest"
├─ metadata              required: id (pattern reverse-DNS), version (semver), protocol (enum), class (enum of 10)
├─ capabilities
│   ├─ verbs             array, uniqueItems, items enum[discover, describe, search, get, aggregate, traverse, stream]
│   │                    -- the enum is closed; additionalItems false; no other verb can validate
│   ├─ rawQuery          { supported: boolean, languages: enum[], validator: pattern "^builtin/" }
│   ├─ pushdown          { filters: enum[], sort, projection, aggregations: enum[], joins, timeTravel }
│   ├─ pagination        { modes: enum[], maxPageSize: integer ≤ platform max, stableOrdering }
│   └─ estimates
├─ entities[]            { type: ref canonical-model enum or "x-" extension, datasetsPattern }
├─ auth
│   ├─ methods[]         oneOf by type: oauth2_client_credentials | oauth2_token_exchange | mtls_client_cert |
│   │                    kerberos | api_key | basic | cloud_workload_identity | db_dynamic_credential
│   │                    secretRefs values: pattern "^secret://" (literal secrets fail validation)
│   └─ privilegeAttestation
├─ dataClassification    { maxClassification: enum, categories: enum[], fieldHints[], residency, untrustedContent }
├─ egress
│   ├─ defaultDeny       const true
│   └─ allow[]           { host, port, tls{required const true unless class=file-drop}, http[]:
│                          { id, method: enum[GET, HEAD, POST, DELETE], path: regex, bodyValidator?, sideEffect? } }
│                          -- if method=POST then bodyValidator OR readEndpointJustification required
│                          -- if method=DELETE then sideEffect must equal source_transient_state
│                          -- PUT and PATCH cannot validate
├─ limits                required; every numeric bounded by platform maxima
├─ health, provenance, config.schema, runtime, supplyChain
└─ additionalProperties  false at every level except "x-" extension keys
```

Two schema-level guarantees are worth stating plainly: a manifest containing a literal secret does not validate,
and a manifest that declares `PUT` or `PATCH` does not validate.

---

## 7. Capability negotiation

Negotiation happens at three moments.

1. **Load time.** The host calls `GetManifest` and compares it byte-for-byte (by hash) with the approved manifest
   in the registry record. A mismatch stops the connector. The host and connector agree the highest common
   protocol minor version.
2. **Planning time.** The query planner reads `pushdown`, `pagination` and `estimates`. If the agent asks for an
   aggregation the source cannot push down, the planner either (a) rewrites to `stream` a bounded extract into
   DuckDB and aggregates there, if the estimated size is under policy limits, or (b) returns
   `UNSUPPORTED_CAPABILITY` with a machine-readable alternative. The agent never guesses what a source can do.
3. **Tool-generation time.** For each approved connector instance the tool broker generates only the tools implied
   by `verbs` × `entities`. A connector without `traverse` produces no graph-expansion tool. This keeps the model's
   tool list minimal, which also reduces prompt-injection surface and token cost.

Capabilities are declarative and static per connector version. A connector must not change capabilities at run
time; any change requires a new version and re-approval. This is deliberately stricter than protocols that allow
dynamic tool lists (see section 17).

---

## 8. Versioning and compatibility policy

Four things are versioned independently.

| Thing | Scheme | Compatibility rule |
|-------|--------|--------------------|
| Wire protocol (`caveat.connector.vN`) | Major in the package name, minor as an integer | Minor versions are additive only (new optional fields, new optional RPCs that are still reads). The core supports the current and previous major for at least 18 months after a new major ships |
| Manifest schema (`apiVersion`) | `v1`, `v2`… with `v1beta` style pre-releases | Additive within a version; conversion tooling provided across versions |
| Connector | Semantic versioning | Major: output shape or required config changed. Minor: new capability. Patch: fixes. Any change to `egress`, `auth` or `dataClassification` forces at least a minor bump and re-approval regardless of code diff |
| SDK | Semantic versioning | Each SDK release states the protocol minors it implements |

Further rules:

- **Pinning.** A connector instance is pinned by image digest, not tag. Evidence items record connector version and
  digest, so any past recommendation can be replayed against the same connector build (subject to source data
  having changed).
- **Deprecation.** A deprecated capability keeps working for two minor platform releases and emits a warning
  metric. Removal happens only at a major.
- **Compatibility matrix.** Generated in CI by running the conformance suite for each supported connector version
  against each supported core version; published with every release.
- **Governance hook.** Adding a verb is a protocol-major event requiring sign-off under the change-control process
  in `docs/model-risk-governance.md`. This is the procedural lock on P1.

---

## 9. Plugin runtime and sandboxing

### 9.1 Options considered

| Option | Isolation | Language freedom | Network control | Maturity for this use | Verdict |
|--------|-----------|------------------|-----------------|-----------------------|---------|
| In-process Python plugin (entry points) | None: shares memory, credentials and network with the core | Python only | None | Trivial to build | **Rejected.** A connector bug or malicious dependency gets the core's privileges, including the evidence store and every other connector's secrets |
| Out-of-process on the same host, HTTP/JSON | Process boundary | Any | Shared network namespace unless containerised | Simple | Viable but weaker contract: no streaming back-pressure, weaker typing |
| **Out-of-process container, gRPC, one pod per connector instance** | Namespaces, cgroups, seccomp; optionally a sandboxed runtime | Any | Per-pod network policy and egress proxy | Standard Kubernetes practice | **Recommended baseline** |
| WebAssembly components (WASI) | Strong capability-based sandbox; no ambient authority | Limited in practice | Host grants sockets explicitly | Improving, not there for this workload | **Not now; revisit** (9.3) |
| MicroVM per connector (Kata Containers, Firecracker) | Hardware virtualisation boundary | Any | Per-VM | Good; more operational weight | **Optional hardened profile** |

### 9.2 Why gRPC rather than HTTP/JSON at the plugin boundary

**Judgement.**

- A schema-first contract with generated stubs is the mechanism that makes "no write verb" inspectable (3.3).
- Server streaming with flow control suits paged results and Arrow batches; deadlines and cancellation propagate.
- mTLS and per-RPC authorisation are first-class.
- Cost: gRPC is harder to debug by hand and requires HTTP/2 end to end. This is acceptable for an internal
  boundary. Connectors continue to speak whatever the *source* needs (usually HTTPS/JSON).
- An HTTP/JSON façade can be generated from the same definition for teams that cannot use gRPC, but it is not the
  primary path and must enforce the same schema.

### 9.3 WebAssembly assessment

**Facts.** WASI 0.3.0, which adds native async to the component model, was released on 11 June 2026 according to
the Bytecode Alliance and the WASI site, with support in Wasmtime 43+ ([WASI 0.3 release page](https://wasi.dev/releases/wasi-p3),
[Bytecode Alliance announcement](https://bytecodealliance.org/articles/WASI-0.3)). The Extism Python plug-in kit
states that only pure-Python dependencies work, because packages that need native shared libraries are not
supported ([extism/python-pdk](https://github.com/extism/python-pdk)). Secondary sources report that the component
model had not reached a formal 1.0 as of August 2026 and that Extism does not use the component model
`[UNVERIFIED: secondary sources only]`.

**Judgement.** WebAssembly's capability model (no ambient file, network or environment access unless the host
grants it) is the ideal shape for untrusted connectors. It is not yet practical here because real connectors
depend on vendor client libraries, database drivers, Kerberos/GSSAPI, TLS stacks and Arrow, many of which are
native code that does not run in a Wasm guest today. Forcing connector authors into pure-Python or Rust would
shrink the connector ecosystem to nearly nothing. Recommendation: design the protocol so that a Wasm-hosted
connector is possible later (the manifest already expresses egress as explicit grants, which maps cleanly to WASI
socket capabilities), and re-evaluate at v1 planning. A plausible first use is small, pure-logic plugins such as
field transformers in the semantic layer, not source connectors.

### 9.4 Container hardening baseline (`standard` profile)

Every connector pod, by admission policy:

- Runs as non-root with a read-only root filesystem, no privilege escalation, all Linux capabilities dropped,
  `RuntimeDefault` seccomp profile, no host namespaces, no service-account token mounted
  (see the [Kubernetes Pod Security Standards, "restricted" profile](https://kubernetes.io/docs/concepts/security/pod-security-standards/)).
- Uses a minimal base image without shell or package manager (distroless style;
  [GoogleContainerTools/distroless](https://github.com/GoogleContainerTools/distroless), Apache-2.0
  `[UNVERIFIED: licence not re-checked in this pass]`). Chainguard-style images are an alternative; check their
  current terms before recommending them.
- Has CPU, memory, PID and ephemeral-storage limits.
- Has no volume mounts except a `tmpfs` scratch directory and the projected secret or secret-agent socket.
- Has exactly two permitted network peers: the connector host (ingress) and its egress proxy (egress).

### 9.5 Stronger sandboxes (`hardened` and `microvm` profiles)

**Facts (from vendor and practitioner comparisons; indicative, not peer-reviewed).** gVisor intercepts system calls
in a user-space kernel, whereas Kata Containers and Firecracker isolate with hardware virtualisation; comparisons
generally regard the VM-based options as the stronger boundary for adversarial code, with gVisor adequate as
defence in depth where the operator controls the code; Kata integrates through a standard Kubernetes
`RuntimeClass`; gVisor carries a syscall and I/O overhead that some estimates put at 10-30% on I/O-heavy work
([Northflank comparison, Jan 2026](https://northflank.com/blog/kata-containers-vs-firecracker-vs-gvisor),
[computingforgeeks benchmark](https://computingforgeeks.com/gvisor-vs-kata-containers-vs-runc/)). Treat the numbers
as indicative.

**Recommendation (judgement).**

| Profile | Runtime | Use for |
|---------|---------|---------|
| `standard` | runc with the hardening of 9.4 | First-party connectors and connectors written in-house by the deploying firm, which are reviewed code |
| `hardened` | gVisor via `RuntimeClass` | Community connectors and any connector that parses complex untrusted formats (documents, archives). Connectors are network-I/O bound and low-throughput, so the overhead is tolerable |
| `microvm` | Kata Containers via `RuntimeClass` | Firms whose policy requires a hypervisor boundary for third-party code, or multi-tenant deployments |

Firecracker directly is not recommended: on Kubernetes it is normally consumed through Kata, and operating it raw
adds orchestration work with no benefit here. On Docker Compose (evaluation only) the `standard` profile applies
and the documentation states clearly that Compose is not a production isolation posture.

### 9.6 Lifecycle

The connector host (a core component, or a Kubernetes operator in production) creates one pod per approved
connector instance, injects configuration and secret references, waits for `Health`, compares the manifest hash,
and registers the instance with the tool broker. Connectors are stateless; scaling is horizontal within the
manifest's concurrency limits. A kill switch per connector instance, per connector type and global is exposed to
administrators and is honoured by the host within seconds by closing the mTLS channel and scaling the pod to zero.

---

## 10. Network egress controls

Three independent layers, because each has a known gap.

### 10.1 Layer A: Kubernetes NetworkPolicy (L3/L4)

Default-deny ingress and egress in the connector namespace; each connector pod may reach only its egress proxy and
DNS. **Fact:** the standard `NetworkPolicy` API selects peers by pod/namespace label and IP block
([Kubernetes NetworkPolicy docs](https://kubernetes.io/docs/concepts/services-networking/network-policies/)); it
has no host-name selector `[UNVERIFIED in this pass; long-standing behaviour]`. It is therefore necessary but not
sufficient for sources addressed by DNS name.

### 10.2 Layer B: FQDN-aware policy (where the CNI supports it)

**Fact:** Cilium's `toFQDNs` rules allow egress by exact DNS name or pattern, learn IPs by intercepting DNS through
an in-agent proxy, can be combined with port and layer-7 rules, and do nothing unless a DNS rule covering the
endpoint is also present ([Cilium DNS-based policies](https://docs.cilium.io/en/stable/security/dns/),
[Cilium L7 policies](https://docs.cilium.io/en/latest/security/policy/layer7/),
[Cilium policy troubleshooting](https://docs.cilium.io/en/stable/security/policy/troubleshooting/)). Cilium's
documentation also cautions that the IPs learned are only as trustworthy as the DNS servers consulted.

Where Cilium (Apache-2.0 `[UNVERIFIED: licence not re-checked]`) or an equivalent is available, the Helm chart
renders an FQDN policy from each manifest's `egress.allow`. Where it is not, Layer C carries the load and Layer A
pins the proxy as the only route.

### 10.3 Layer C: the egress proxy (L7, authoritative)

A per-connector forward proxy sidecar (Envoy is the reference choice; Apache-2.0
`[UNVERIFIED: licence not re-checked]`) is the only network path out. It is configured by the connector host from
the approved manifest and is not writable by the connector container. It enforces:

- **Host and port allow-list**, with TLS origination or TLS pass-through pinned to a declared CA.
- **HTTP method allow-list**: `GET` and `HEAD` to declared paths; `POST` only to individually declared
  read endpoints (for example a search endpoint), each bound to a body validator; `DELETE` only for declared
  transient-state clean-up endpoints; **`PUT` and `PATCH` never**.
- **Path allow-list** by anchored regular expression. Unknown paths are denied, which is what blocks
  update-by-query, bulk, reindex, admin and scripting endpoints even if the credential were over-privileged.
- **Body validation** by calling the core's validator service (external authorisation filter) for POST-read
  endpoints, so a body cannot smuggle a write or a script (section 12).
- **Header hygiene**: strips method-override headers (`X-HTTP-Method-Override`, `X-Method-Override`,
  `X-HTTP-Method`) and rejects `_method` query parameters, since some frameworks honour them to turn a POST into a
  PUT or DELETE.
- **Size, rate and concurrency caps**, enforced even if the connector ignores its SDK limits.
- **Full decision logging** to the audit chain: allowed and denied, with rule id.

For TLS, the preferred pattern is that the connector speaks plaintext HTTP to the localhost proxy and the proxy
originates TLS to the source, so the proxy can inspect method, path and body without interception certificates.
Client certificates for mTLS to the source are then held by the proxy, not by connector code, which further
reduces what connector code can do with them.

**Non-HTTP protocols** (database wire protocols, Bolt, Kafka, Kerberos) cannot be method-filtered by an HTTP
proxy. For those, the proxy enforces host and port only, and read-only assurance rests on credentials (L1),
session settings (L3) and core-side query validation (L4). The manifest must declare the protocol, and the
connector class specification states which layers apply. Protocol-aware proxies (for example a PostgreSQL-aware
proxy that rejects non-`SELECT`) are an optional enhancement, not a baseline assumption.

### 10.4 Docker Compose (evaluation)

Each connector container is attached only to an internal network shared with its proxy container; the proxy is
the only container on the outward network. This demonstrates the pattern but is weaker than Kubernetes policy and
is documented as such.

---

## 11. Layered read-only enforcement

```mermaid
flowchart TB
  L0[L0 Protocol: no write verb exists] --> L1
  L1[L1 Source credentials: read-only role, least privilege, short-lived] --> L2
  L2[L2 SDK: read-only clients only] --> L3
  L3[L3 Session settings: read-only transactions / access modes] --> L4
  L4[L4 Core query validators: parse, allow-list, reject] --> L5
  L5[L5 Egress proxy: host + method + path + body allow-list] --> L6
  L6[L6 Sandbox: no other route, no other credentials] --> L7
  L7[L7 CI conformance: static + dynamic write detection] --> L8
  L8[L8 Runtime audit proof: denials logged, canary probes, privilege attestations]
```

| Layer | Control | Threat it addresses on its own | Who owns it |
|-------|---------|--------------------------------|-------------|
| L0 | Protocol and tool surface contain only read verbs | Prompt injection or model error asking for a write: there is no tool to call | Project |
| L1 | Read-only credential issued by the source system, scoped to needed datasets, short-lived or dynamic where possible | Everything downstream being wrong: the source itself refuses writes | **Deploying firm** (the project supplies least-privilege profiles per connector class) |
| L2 | SDK offers only read clients; secret handles unusable outside them | Honest author mistakes | Project and connector author |
| L3 | Read-only session or transaction mode on protocols that have one | Validator gaps on SQL and graph protocols | Connector, verified by test kit |
| L4 | Validators in the core parse every raw query and POST body | Write or side-effecting constructs hidden in a "read" request; over-broad credentials | Project |
| L5 | Egress proxy denies any non-allow-listed method, host or path | Malicious or buggy connector code that bypasses the SDK | Project (config generated from manifest); firm operates |
| L6 | Sandbox: no alternative network path, no access to other secrets | Lateral movement; exfiltration to arbitrary hosts | Project chart; firm's cluster |
| L7 | Conformance suite and static analysis in CI | Regressions; dependency changes introducing write paths | Project and connector author |
| L8 | Audit chain entries for allow/deny, canary probes, privilege attestations | Silent control failure; gives auditors positive evidence | Project provides; firm reviews |

**Judgement on relative weight.** L1 is the strongest single control because it is enforced by the system being
protected and is outside this project's code. It is also the one the project cannot guarantee, because the
deploying firm creates the credential. The project therefore (a) ships a documented least-privilege role recipe for
each connector class, (b) implements privilege attestation that fails closed when a write privilege is detected and
no administrator has acknowledged it (ADR 0006: the warning is never hidden, and the request layer is the primary
control while it stands), and (c) assumes in its threat model that L1 will sometimes be wrong, which
is why L4 and L5 exist.

### 11.1 L1 in practice: read-only credentials and roles

- **Relational sources.** A dedicated role with `SELECT` on specific schemas or views only; no `INSERT`, `UPDATE`,
  `DELETE`, DDL, `EXECUTE` on side-effecting routines, `COPY … TO PROGRAM` or file privileges. PostgreSQL offers a
  predefined `pg_read_all_data` role for broad read access
  ([PostgreSQL predefined roles](https://www.postgresql.org/docs/current/predefined-roles.html))
  `[UNVERIFIED in this pass]`; narrower grants on curated views are preferred. Prefer read replicas where they
  exist: this also removes load from the primary.
- **Search-index stores.** A role with index-level read actions on named index patterns only. **Fact:** in
  OpenSearch's security plugin the `read` action group grants `indices:data/read*`,
  `indices:admin/mappings/fields/get*` and `indices:admin/resolve/index`; the `cluster_composite_ops_ro` group
  grants multi-get, multi-search, scroll and alias reads; the `write` group grants `indices:data/write*` and
  `indices:admin/mapping/put`; `cluster_composite_ops` adds `indices:data/write/bulk` and
  `indices:data/write/reindex`
  ([OpenSearch default action groups](https://docs.opensearch.org/latest/security/access-control/default-action-groups/)).
  The least-privilege profile therefore pairs `cluster_composite_ops_ro` with `read` on the approved patterns and
  nothing else. The exact action names needed for snapshot cursors and search templates were not confirmed in this
  pass `[UNVERIFIED]`; the profile must be finalised by testing against the target version, as the OpenSearch
  documentation itself suggests.
- **Graph sources.** A reader role; for Neo4j-compatible stores, sessions opened in read access mode with a role
  lacking write privileges `[UNVERIFIED in this pass]`.
- **Vendor application APIs (TM platforms, case managers).** A service account whose application role is
  view-only. Many such products model permissions by function rather than by HTTP verb, so the profile must be
  written per product by someone who knows it. Vendor-specific notes do not belong in this public document.
- **Dynamic credentials.** Where the secrets back-end supports database secret engines, use per-lease database
  users with a time-to-live of minutes to hours, created from a read-only role template (see
  `docs/security-secrets.md`).

### 11.2 L3 in practice: session settings

| Protocol | Setting | Caveat |
|----------|---------|--------|
| PostgreSQL | `BEGIN TRANSACTION READ ONLY` per query, or role-level `default_transaction_read_only = on` | A session can turn the default off unless the role is prevented from doing so; it is a guard-rail, not a privilege boundary. Functions with side effects still run. `[UNVERIFIED in this pass; see PostgreSQL docs on SET TRANSACTION]` |
| MySQL/MariaDB | `SET SESSION TRANSACTION READ ONLY`; connect to a replica with `read_only` | Same caveat |
| SQL Server | `ApplicationIntent=ReadOnly` to a readable secondary | Routes rather than restricts; rely on grants |
| Snowflake, BigQuery, Databricks | No session read-only switch of equivalent strength; rely on role grants and validators | `[UNVERIFIED]` |
| Bolt (Neo4j-compatible) | Session access mode READ | Routing hint on clusters; rely on role |
| JDBC generic | `Connection.setReadOnly(true)` | Driver-dependent hint |

The honest summary is that session read-only modes are useful tripwires and none of them should be described as a
security boundary in the documentation pack.

---

## 12. Query validators in detail

Validators run **in the core**, before the request reaches a connector, and again in the egress proxy for HTTP
POST bodies. A connector cannot ship or weaken a validator. All validators are allow-list based: a construct that
is not recognised is rejected, and an input that fails to parse is rejected.

### 12.1 SQL

Tooling: **sqlglot** (MIT, version 30.38.0 on PyPI at 2026-12-06,
[PyPI sqlglot](https://pypi.org/project/sqlglot/)), parsing with the dialect declared in the manifest.

Rules:

1. The input must parse; exactly **one** statement. Multi-statement input is rejected (a published write-up of this
   class of guard reports a semicolon-delimited `COMMIT` being used to end a read-only transaction early
   ([readonly-sql-guard notes](https://pypi.org/project/readonly-sql-guard/))).
2. The root must be a `SELECT`, a set operation over `SELECT`s, or a `WITH` whose every CTE and whose final
   statement are `SELECT`s. Data-modifying CTEs (`WITH x AS (DELETE … RETURNING …)`) are rejected by walking the
   full tree for any insert, update, delete, merge, DDL, grant, call, copy, set, transaction-control or
   command node.
3. `SELECT … INTO`, `CREATE TABLE AS`, `COPY`, `EXPORT`, `INSERT OVERWRITE`, `UNLOAD` and equivalents: rejected.
4. Locking clauses (`FOR UPDATE`, `FOR SHARE`): rejected (they take locks on the source).
5. **Function allow-list per dialect.** Only functions on a curated list may appear. This is what blocks
   side-effecting or dangerous functions that are syntactically ordinary inside a `SELECT`: sequence advancement,
   advisory locks, large-object and file access, dblink and foreign-server calls, sleep functions, session setting
   functions, extension-provided shell or HTTP functions. The guard library cited above makes the same point: a
   well-formed `SELECT` can read files, open sockets or escape a read-only transaction, and a deny-list is never
   provably complete, so the database role must be read-only as well.
6. **Object allow-list.** Every referenced table or view must resolve to a dataset approved in the semantic-layer
   mapping. System catalogues are permitted only for the `discover` and `describe` verbs through fixed templates.
7. A `LIMIT` is injected or tightened to the request's row cap; a time-range predicate is required on entity types
   that the manifest lists under `requireTimeFilterOn`.
8. Comments and hints are stripped and the statement is **re-serialised from the AST**; the connector receives the
   regenerated SQL, not the original text. This removes parser-differential tricks where the validator and the
   database disagree about what a string means.

Residual weakness: sqlglot is a general transpiler, not a reference implementation of any vendor grammar. Where it
cannot parse a legitimate vendor construct the query is refused (fail closed), which will annoy power users; where
it mis-parses an exotic construct the regeneration step is the mitigation. The validator has its own fuzz and
differential test corpus (section 18.5).

### 12.2 Search-index DSL (OpenSearch / Elasticsearch family)

Two checks: endpoint and body.

**Endpoint allow-list** (enforced by the egress proxy from the manifest): search, multi-search, count, get-by-id,
mapping, field capabilities, index resolution, and (if approved) snapshot-cursor open and close. Everything else is
denied by default, which covers: `_update`, `_update_by_query`, `_delete_by_query`, `_bulk`, `_reindex`, document
index/create, index create/delete/close, alias changes, `_scripts`, ingest pipelines, snapshot and restore,
security and cluster settings APIs, SQL/PPL plugin endpoints unless separately approved with the SQL validator,
and asynchronous search (which stores results on the cluster).

**Body allow-list** (validator `builtin/search-dsl`):

- Permitted top-level keys: `query`, `aggs`/`aggregations`, `sort`, `_source`, `fields`, `size`, `from`,
  `search_after`, `track_total_hits`, `timeout`, `highlight` (bounded), `collapse`, `pit` (only an id issued to
  this connector instance). Unknown keys are rejected.
- **Scripts are rejected everywhere**: `script` queries, `script_score`, `script_fields`, scripted sort, scripted
  metric aggregations, `runtime_mappings`, and stored-script references. Scripting is the main route by which a
  "search" can execute arbitrary logic or consume unbounded resources.
- Stored search templates are rejected unless an administrator has registered the specific template id; inline
  templates are rejected.
- Expensive constructs are bounded or rejected by policy: leading-wildcard and regular-expression queries, fuzzy
  queries over un-analysed fields, deep nesting, `terms` lookups that fetch terms from another index, very large
  `terms` lists, `size` above the cap, deep `from` paging, aggregation bucket counts above a cap, nesting depth of
  aggregations above a cap.
- Cross-cluster index expressions (`cluster:index`) and index names outside the approved patterns are rejected,
  including when supplied inside a multi-search body.
- `size` and `timeout` are injected or tightened.

**Snapshot-cursor (point-in-time) and scroll abuse.** These create server-side state that holds segments open and
consumes heap. Controls: a hard cap on concurrently open cursors per connector instance, a short maximum
keep-alive, mandatory close in a `finally` path, a host-side janitor that closes any cursor the connector leaked,
and a preference for stateless `search_after` paging. Cursor ids are bound to the connector instance; an id
supplied by the agent or found in data is never honoured.

### 12.3 Cypher and openCypher

Reject any query containing write clauses (`CREATE`, `MERGE`, `SET`, `DELETE`, `DETACH DELETE`, `REMOVE`,
`FOREACH`, `LOAD CSV`), schema or administration commands, `CALL { … } IN TRANSACTIONS`, and any `CALL` of a
procedure not on an allow-list of procedures known to be read-only (procedure libraries include writers, file
loaders and HTTP fetchers). Require `LIMIT`, cap variable-length path bounds (`*1..3` rather than `*`), and inject
a transaction timeout. Preferred mechanism: use the database's own planner to classify the query as read-only
(for example an `EXPLAIN` that reports query type) in addition to the syntactic check, because a mature
permissively-licensed Cypher parser for Python was not identified in this pass `[UNVERIFIED: tooling gap; needs a
spike]`. Until that spike is done, the `raw_query` capability for Cypher should stay disabled and graph access
should go through the typed `traverse` verb only.

### 12.4 Gremlin

Gremlin is harder to validate because traversals may be sent as scripts. Rules: accept only bytecode traversals,
never script submission; reject mutation steps (`addV`, `addE`, `property` with cardinality, `drop`, `mergeV`,
`mergeE`, `sideEffect` with lambdas, `io` write, `program`, `call` to unlisted services) and all lambda steps.
Where the server supports it, rely on a read-only traversal source or strategy `[UNVERIFIED]`. Same recommendation:
typed `traverse` first, raw Gremlin disabled by default.

### 12.5 GraphQL

Parse the document with a specification-compliant parser; allow `query` operations only; reject `mutation` and
`subscription`; apply depth, breadth and complexity limits; disallow introspection outside `discover`/`describe`.
Prefer a server-side allow-list of persisted query hashes. Caveat: a GraphQL `query` field resolver may have side
effects in a badly designed API; the connector certification checklist asks the author to attest which fields are
used and that each is side-effect free.

### 12.6 REST and RPC-style application APIs

No query language to parse, so the control is the per-endpoint allow-list in the manifest. Each `POST` read
endpoint needs a written justification in the manifest and a body schema. Endpoints whose names suggest reads but
which record state ("mark as viewed", "lock for review", "assign to me on open", "export and log") must be
identified during connector development and excluded; this is the main reason application-API connectors need a
human review at certification level 2 and above.

---

## 13. Residual risks that remain after all layers

The following cannot be engineered away entirely. They belong in the model card's limitations section and in the
deploying firm's risk acceptance.

| # | Residual risk | Why it remains | Mitigation |
|---|---------------|----------------|------------|
| R1 | **Side-effecting reads.** A `GET` or search in the source application changes state: last-viewed timestamps, "alert opened" status, read receipts, auto-assignment or record locks when a case is opened | Behaviour of the source product, invisible at protocol level | Prefer back-end data stores, reporting replicas or export feeds to UI-facing APIs; per-connector side-effect review at certification; shadow test in a non-production environment comparing source state before and after a read sweep |
| R2 | **Source-side logging.** Every read is recorded in the source's own audit and query logs, attributed to the connector's account | Intended behaviour of the source | Treat as desirable evidence; use a clearly named service identity; with delegated auth the analyst is attributed. Firms must decide whether assistant reads should be distinguishable from analyst reads in their own audit reporting |
| R3 | **Transient server-side state** (cursors, scroll contexts, temp tables created by the engine, query caches) | Required for consistent paging on some sources | `sideEffect` declaration, caps, janitor, prefer stateless paging |
| R4 | **Load and availability impact.** Heavy reads can degrade a production TM platform or search cluster | Reads consume shared resources | Section 15; replicas; off-peak scheduling for hunting jobs |
| R5 | **Behavioural side effects in adaptive systems.** Reads may feed the source's usage analytics, relevance tuning or licence metering | Source product design | Disclose; check vendor terms (needs professional review) |
| R6 | **Over-privileged credentials.** The firm issues a credential with write rights | Outside project control | Privilege attestation warns and blocks until an administrator acknowledges it (ADR 0006); L4 and L5 still deny, and are the primary control while the warning stands |
| R7 | **Non-HTTP protocols** cannot be method-filtered at the proxy | Wire-protocol limits | L1, L3, L4; optional protocol-aware proxy |
| R8 | **Validator gaps and parser differentials** | Vendor grammars are large and evolve | AST regeneration, fail-closed parsing, fuzzing, function allow-lists, L1 |
| R9 | **Data exfiltration via permitted reads** (not a write, but a harm): a malicious connector encodes data into queries sent to an allowed host | The allowed host is by definition reachable | Allowed hosts are the firm's own sources; no third-party hosts for internal-data connectors; adverse-media and public-data connectors run in a separate trust zone that receives only tokenised or public query terms |
| R10 | **Tipping-off via external lookups.** A query to an external adverse-media or registry service reveals interest in a named subject to a third party | Inherent in external search | Policy decides which identifiers may leave; prefer bulk-downloaded datasets queried locally; log every external query; needs professional review against applicable tipping-off and confidentiality law |
| R11 | **Humans as the write path.** An analyst copies a wrong recommendation into the case system | By design the human acts | Governance, automation-bias controls and QA sampling (see `docs/model-risk-governance.md`) |
| R12 | **The platform's own store grows into a shadow case system** | Product drift | Section 20 guard-rails |

---

## 14. Authentication to sources: delegated user versus service account

| Dimension | Service account (per connector instance) | Per-user delegated (token exchange / on-behalf-of) |
|-----------|-------------------------------------------|-----------------------------------------------------|
| Who the source sees | One technical identity | The analyst (often with the platform as actor) |
| Need-to-know enforcement | Must be re-implemented in the platform's policy engine; risk of the assistant seeing more than the analyst may | Enforced by the source's own entitlements; the assistant can never see more than the analyst |
| Ethical walls | Platform must mirror wall membership | Inherited from the source |
| Background and scheduled jobs (hunting, shadow mode) | Works | Needs a user context or a separate service identity |
| Source support | Almost universal | Requires OAuth 2.0 Token Exchange ([RFC 8693](https://datatracker.ietf.org/doc/html/rfc8693)), Kerberos constrained delegation or SAML bearer flows; many legacy systems lack it |
| Credential lifetime | Can be dynamic and short-lived via the secrets back-end | Short-lived by nature |
| Caching of results across users | Possible but must be entitlement-aware | Per-user only, or entitlement-keyed |
| Audit clarity in the source | Shows "the assistant did it" | Shows "analyst X via the assistant" if the actor claim is preserved |

**Recommendation (judgement).**

1. **Default to delegated access wherever the source supports it**, because it makes the source system the
   authority on need-to-know and ethical walls, and removes a whole class of "the assistant leaked a walled case"
   failures. Use RFC 8693 token exchange from the analyst's OIDC session; request a down-scoped, audience-bound,
   read-only token; never forward the analyst's original token to a connector.
2. **Where delegation is impossible, use a service account plus mandatory platform-side entitlement filtering**:
   the connector instance is bound to an entitlement mapping (for example business unit, jurisdiction, case
   team), the policy engine filters every query, and the connector must be configured with the narrowest dataset
   scope that works. The deployment guide treats this as a higher-risk configuration needing explicit sign-off.
3. **Background jobs** use a dedicated service identity with its own narrower scope, and their outputs are subject
   to the same entitlement filter when later shown to an analyst.
4. **Per-connector, never shared.** Each connector instance has its own credential; no credential is valid for two
   sources; revocation of one does not affect others.
5. **The LLM never sees any of this.** Token exchange happens between the core, the identity provider and the
   secret broker. Tool arguments and results contain no tokens.

The manifest's `auth.methods` lists what a connector supports; the instance configuration chooses one; the choice
is recorded on every evidence item (as method id, not secret).

---

## 15. Source-system load protection

Source systems are production systems owned by other teams. The platform must be demonstrably incapable of taking
one down. Controls, in order of evaluation:

| Control | Where | Behaviour |
|---------|-------|-----------|
| **Scope caps** | Tool broker | Mandatory time-window on high-volume entities; maximum span; maximum hops and fan-out for `traverse`; maximum projection width |
| **Cost estimation** | Planner via `Estimate` | Row-count or planner-cost estimate before execution (count queries, `EXPLAIN` without execution, index statistics). Above a soft threshold the agent must narrow or sample; above a hard threshold the request is refused with `COST_TOO_HIGH`; between the two a human confirmation interrupt can be required |
| **Sampling** | Planner | Deterministic, seeded sampling pushed down where the source supports it; recorded in provenance so results are reproducible and so the model is told it is looking at a sample |
| **Rate limiting** | Connector host (authoritative), SDK (cooperative), egress proxy (backstop) | Token bucket per connector instance; separate budgets for interactive and background work; per-investigation and per-user budgets to stop one runaway agent loop starving others |
| **Concurrency caps** | Connector host | Bounded in-flight requests per source |
| **Timeouts and cancellation** | End to end | gRPC deadline propagated; connector must cancel the native query (search task cancellation, `pg_cancel_backend`-style cancellation, HTTP abort) when the caller gives up |
| **Circuit breaker** | Connector host | Opens on error-rate or latency thresholds or on explicit back-pressure signals from the source (HTTP 429/503, rejected-execution errors); half-open probes; state visible in the UI so analysts know a source is paused |
| **Agent loop guard** | Agent graph | Maximum tool calls per run and per source; duplicate-query detection served from cache |
| **Result caching** | Core | Evidence items are immutable; an identical query within a freshness window is served from the ledger (entitlement-keyed) rather than re-run |
| **Scheduling** | Background jobs | Hunting and shadow-mode sweeps run in agreed windows with lower budgets |
| **Replica preference** | Instance config | Point at read replicas, reporting stores or exports where available |
| **Global and per-source kill switch** | Admin | Immediate |

Budgets are part of the instance configuration agreed with the source system's owner; the defaults are deliberately
conservative. The observability pack exports per-source request rate, latency, rejected count and breaker state so
the owning team can see the platform's footprint.

---

## 16. Generic connector classes

Each class is a profile of the protocol: which verbs are required, which canonical entities are produced, and
what class-specific rules apply. Canonical entity names refer to `docs/data-model-and-semantic-layer.md`. In the
tables, R = required, O = optional, N = not applicable.

### 16.0 Two plugin types: data connectors and knowledge sources

The framework carries two plugin types. **Data connectors** are the ten classes below; they return records that
become evidence. **Knowledge sources** return descriptive material about the firm's own controls: TM scenario and
rule documentation, threshold rationale, tuning history, policy and procedure text, data dictionaries. A knowledge
source uses the same manifest, sandbox, egress rules, signing and certification as a data connector and is limited
to `discover`, `describe`, `search` and `get`. Its output is reference material for the agent and the analyst and
is cited as such; it is never treated as evidence about a customer. Metadata can also arrive from an MCP server
through the bridge of section 17.3 under the same pinning and allow-list rules. The knowledge-source type and the
onboarding process for TM knowledge are specified in `docs/tm-knowledge-onboarding.md`.

When any plugin instance is first connected, the platform profiles the source and checks that the credential is
read-only before the instance can be enabled. That procedure, which extends the privilege attestation of section
3.3 and the L1 controls of section 11, is specified in `docs/self-discovery.md`.

### 16.1 Verb matrix

| Class | discover | describe | search | get | aggregate | traverse | stream |
|-------|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| Search-index / document store | R | R | R | R | R | N | O |
| SQL / warehouse | R | R | R | O | R | N | R |
| TM alert feed | R | R | R | R | O | N | O |
| Entity-resolution / graph analytics | R | R | R | R | O | R | O |
| Case manager (read) | R | R | R | R | O | N | N |
| Screening / watchlist | R | R | R | R | N | N | O |
| KYC / CDD | R | R | R | R | O | O | N |
| Documents / adverse media | R | R | R | R | N | N | N |
| Order / trade / settlement | R | R | R | R | R | N | R |
| File drop (CSV / Parquet) | R | R | R | O | R | N | R |

### 16.2 Search-index / document-store connector

- **Purpose.** Read access to document indices holding transactions, parties, events or free text.
- **Instance configuration.** Host; one or more **index patterns** (for example a prefix with a date suffix
  wildcard); the time field; optional routing or tenant filter that is appended to every query and cannot be
  removed by the agent.
- **Field mapping.** `describe` returns the merged mapping across the pattern, flags type conflicts between
  indices, and reports nested and multi-field structure. The semantic-layer mapping (YAML, human-approved) binds
  source fields to canonical fields and classifications; the connector applies it for projection and filter
  translation.
- **Operations.** `search` translates the canonical filter AST to the native DSL (term, range, prefix, exists,
  full-text match, nested, geo). `aggregate` supports terms, date histogram, statistics, cardinality and
  percentiles, with bucket caps. `stream` uses stateless ordered paging where a stable sort exists.
- **Canonical outputs.** Whatever entities the mapping declares; typically `Transaction`, `Party`, `Account`,
  `Event`, `Document`.
- **Class-specific rules.** Scripts and runtime fields are never used; highlighting returns bounded snippets
  flagged as untrusted free text; total-hit counts are capped to avoid expensive exact counts; index pattern
  expansion is checked against the approved patterns after resolution, not before.

### 16.3 SQL / warehouse connector

- **Purpose.** Relational databases, warehouses and lakehouse SQL endpoints.
- **Instance configuration.** DSN reference (secret), dialect, allowed schemas and views, replica preference,
  statement timeout.
- **Operations.** Canonical queries compile to SQL through sqlglot; `raw_query` permitted only with the SQL
  validator (12.1). `aggregate` maps to `GROUP BY`. `stream` exports through a server-side read cursor or Arrow
  result sets straight to Parquet.
- **Canonical outputs.** Any; this class is the workhorse for ledgers, payments, customer masters.
- **Class-specific rules.** Read-only transaction per statement; no temporary tables; no session variables;
  `Estimate` uses `EXPLAIN` without execution; statement timeout always set; identifiers quoted by the generator,
  never concatenated.

### 16.4 TM alert-feed connector

- **Purpose.** Read alerts produced by a transaction-monitoring platform: the alert, the rule or scenario or model
  that fired, scores, the triggering transactions and parties, and prior alert history.
- **Required operations.** `search` alerts by queue, status, date, scenario, subject, score; `get` one alert with
  its full trigger context; `discover` available queues and scenarios; `describe` scenario metadata (logic
  description, thresholds, version) where the source exposes it.
- **Canonical outputs.** `Alert` (id, created time, scenario reference and version, score, status as read from the
  source, subject references, triggering-event references), `AlertTrigger`, `Scenario`, plus references to
  `Transaction` and `Party` that other connectors resolve.
- **Class-specific rules.**
  - The connector reads the alert's status; it never sets it, never assigns, never acknowledges, never adds a
    note. If the source marks alerts as "opened" on read through its UI API, the connector must use a different
    access path (back-end store, reporting view, export) or the instance cannot be certified above level 1.
  - Supports an **incremental poll** (`search` with a high-water mark held in the platform's own store) for shadow
    mode and triage queues. Event-push from the source into the platform is an inbound feed, handled by an ingest
    endpoint on the platform side; it is not a write to the source and is specified in `docs/architecture.md`.
  - Scenario logic text is treated as trusted configuration only if it comes from the source's configuration API;
    alert narrative fields are untrusted free text.

### 16.5 Entity-resolution / graph-analytics connector

- **Purpose.** Read resolved entities and their networks from an entity-resolution or network-analytics platform,
  or from a graph database.
- **Required operations.** `search` resolved entities by name, identifier or attribute (the platform passes real
  values to the connector; tokenisation applies only on the path to the LLM); `get` an entity with its source
  record lineage and match confidence; `traverse` for neighbours, k-hop expansion, shortest or all-simple paths
  between seeds, and sub-graph extraction, always with caps on hops, fan-out per node, total nodes and edges, and
  with edge-type and time filters.
- **Canonical outputs.** `ResolvedEntity` (with `sourceRecordRefs`, match scores and the resolution-model version),
  `Relationship` (typed, directed, time-bounded, with provenance and a derived-versus-observed flag), `GraphPage`
  (nodes, edges, truncation markers per node so the UI can show "more neighbours exist"), optional precomputed
  `NetworkScore` and `Community` attributes if the source computes them.
- **Class-specific rules.** Super-node protection (refuse or sample expansion of nodes above a degree threshold
  and say so); no request may trigger a resolution or scoring batch job in the source (some platforms expose
  "run" endpoints: these are excluded from the allow-list); derived relationships are never presented as observed
  facts; the entity-resolution model version is recorded for replay.

### 16.6 Case-manager read connector

- **Purpose.** Read existing cases and their history so the assistant can see prior dispositions, linked alerts,
  previous narratives and outcomes for the same subject.
- **Required operations.** `search` cases by subject, alert id, status, date, type; `get` a case with its linked
  alerts, parties, timeline of actions, notes and attachment metadata; `discover` case types and status
  vocabularies.
- **Canonical outputs.** `Case`, `CaseEvent` (who did what when, as recorded by the source), `CaseNote`
  (untrusted free text), `AttachmentRef` (metadata and a retrieval reference; content fetched on demand through
  `get` with size and type limits), `Disposition` (the human decision recorded in the source), and
  `FilingRef` (existence, date and reference of a regulatory filing **only if** policy allows; see below).
- **Class-specific rules.**
  - Strictly view-only. No status change, assignment, note, attachment upload, link creation or "open for review"
    lock. This is the connector where side-effecting reads (R1) are most likely, so certification requires the
    before-and-after state comparison test.
  - **Regulatory-filing sensitivity.** Suspicious-activity filing records and their contents are subject to strict
    confidentiality rules in most jurisdictions. The manifest classifies them at the highest level; by default the
    connector returns only the existence flag to users whose role permits it and returns nothing about filings to
    any model tier other than the in-perimeter tier. Needs professional review per jurisdiction.
  - Human dispositions read from the case manager are the ground truth for shadow-mode evaluation; they are read,
    never written back.
  - The assistant's draft narrative is **not** delivered through this connector. The analyst copies it by hand.

### 16.7 Screening / watchlist connector

- **Purpose.** Read existing screening results (sanctions, PEP, internal lists) and, optionally, query a
  screening engine's match API in a way that does not create a screening record.
- **Operations.** `search` historical hits for a party; `get` a hit with matched list entry, score and prior
  disposition; `search` against list data for exploratory matching.
- **Canonical outputs.** `ScreeningHit`, `ListEntry`, `MatchExplanation`.
- **Class-specific rules.** Some screening engines persist every query as a screening event or create an alert on
  a match. Such endpoints are writes in effect and are excluded. The preferred pattern for exploratory matching is
  a **stateless matcher over a local copy of list data** (for example an open-source matching API over open
  sanctions data, deployed by the firm as an external service), which has no workflow side effects. Check the data
  licence of any list source: some open datasets carry non-commercial terms for the data even where the software
  is permissive (see `docs/landscape-and-build-vs-buy.md` and `docs/licence-analysis.md`).

### 16.8 KYC / CDD connector

- **Purpose.** Read customer due-diligence records: identity attributes, risk rating and its history, expected
  activity, beneficial ownership, onboarding documents (by reference), periodic-review outcomes.
- **Canonical outputs.** `Party` (person or organisation), `PartyRole`, `OwnershipRelationship`, `RiskRating`
  (with effective dates and method), `ExpectedActivityProfile`, `ReviewRecord`, `IdentityDocumentRef`.
- **Class-specific rules.** Highest density of direct identifiers and, potentially, special-category data: field
  classifications are mandatory for every mapped field, and unmapped fields are dropped, not passed through.
  `traverse` is optional for ownership chains with a depth cap.

### 16.9 Documents / adverse-media connector

- **Purpose.** Retrieve documents (statements, correspondence, onboarding files) and adverse-media or
  open-source results.
- **Operations.** `search` with text and metadata filters; `get` returning extracted text plus page or offset
  anchors so citations can point to a passage; attachments by reference with type and size limits.
- **Canonical outputs.** `Document`, `DocumentPassage` (with stable anchors), `MediaArticle`, `SourceReliability`
  attributes where available.
- **Class-specific rules.**
  - **All content is untrusted** and is the primary indirect-prompt-injection vector. The manifest must set
    `untrustedContent: true`; the core applies the content-isolation measures in `docs/privacy-llm-boundary.md`.
  - Parsing of complex formats happens in the connector sandbox under the `hardened` profile, never in the core.
  - **Internal versus external trust zones.** A connector that calls a third-party service on the internet must
    not also have access to internal data, and the identifiers it may send out are governed by policy (R10).
  - Copyright and licence terms of media sources are the deploying firm's responsibility (needs professional
    review).

### 16.10 Order / trade / settlement connector

- **Purpose.** Read order-lifecycle, execution, allocation and settlement data for market-abuse and
  settlement-anomaly use cases.
- **Canonical outputs.** `Order` and `OrderEvent` (new, amend, cancel, partial fill, fill, with exchange and
  internal timestamps at source precision), `Execution`, `Allocation`, `SettlementInstruction`,
  `SettlementStatusEvent` (matched, failed with reason code, settled), `Instrument`, `Venue`, `TraderRef`,
  `BookRef`.
- **Class-specific rules.** Very high volumes: a time window and at least one of instrument, account, trader or
  book is mandatory for `search`; `aggregate` push-down and `stream` to Parquet are required so that sequence
  analytics (order-to-trade ratios, cancel rates, self-match detection, settlement-fail clustering) run in DuckDB,
  not in the model. Timestamp precision and clock source are recorded in provenance because ordering matters.
  Field vocabularies should align with ISO 20022 and FIX semantics where the source uses them (see the data-model
  document).

### 16.11 File-drop connector (CSV / Parquet)

- **Purpose.** Evaluation, synthetic data, and firms whose only practical integration is a periodic export.
- **Operations.** `discover` files under an approved prefix in a read-only mounted volume or object-store bucket;
  `describe` by schema inference (reported as inferred, pending human approval); `search`/`aggregate`/`stream` via
  DuckDB reading the files in place.
- **Class-specific rules.** The mount or bucket credential is read-only; paths are canonicalised and confined to
  the prefix (no traversal, no symlink following); file types are allow-listed; DuckDB runs with external access
  restricted to the approved prefix and with extension auto-install disabled `[UNVERIFIED: exact DuckDB setting
  names to be confirmed during the spike]`; CSV content is untrusted (formula-injection is neutralised on any
  later export).

---

## 17. MCP compatibility assessment

### 17.1 Current state of the protocol (verified 2026-12-06)

**Facts.**

- The current Model Context Protocol specification revision is **2026-07-28**, which superseded 2025-11-25
  ([2026-07-28 changelog](https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/docs/specification/2026-07-28/changelog.mdx),
  [announcement](https://blog.modelcontextprotocol.io/posts/2026-07-28/)).
- That revision made the core **stateless**: the initialise handshake and session identifier were removed;
  protocol version, client information and client capabilities travel in `_meta` on every request; servers
  implement `server/discover`. Server-initiated requests were replaced by multi round-trip requests, in which a
  server returns an `input_required` result and the client retries with the answers. Tasks moved into an
  extension; an `extensions` capability field was added. Roots, sampling, logging and the HTTP+SSE transport were
  deprecated, as was dynamic client registration in favour of client-ID metadata documents. A deprecation policy
  with a minimum twelve-month window was introduced (same changelog).
- **Tool annotations** remain `title`, `readOnlyHint` (default false), `destructiveHint` (default true),
  `idempotentHint` (default false) and `openWorldHint` (default true). The schema states that all properties are
  hints, "not guaranteed to provide a faithful description of tool behavior", and that clients "should never make
  tool use decisions based on ToolAnnotations received from untrusted servers"
  ([schema reference, ToolAnnotations](https://modelcontextprotocol.io/specification/2026-07-28/schema)). The tools
  page repeats that clients must consider annotations untrusted unless the server is trusted
  ([tools](https://modelcontextprotocol.io/specification/2026-07-28/server/tools)).
- **Structured tool output**: tools may declare an `outputSchema`; results carry `structuredContent`, which
  servers must make conform and clients should validate (same tools page).
- **Tool lists can change**: a server may notify subscribed clients that its tool list changed, and the set of
  tools may vary by the authorisation presented (same tools page).
- **Authorisation** is optional. When used over HTTP, the server is an OAuth 2.1 resource server; servers must
  publish protected-resource metadata (RFC 9728); clients must send a resource indicator (RFC 8707); servers must
  validate that tokens were issued for them and "MUST NOT accept or transit any other tokens"; stdio servers take
  credentials from the environment instead
  ([authorization](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization)).
- **Elicitation** survives as an input request inside the multi round-trip mechanism (tools page example).
- **Registry**: the official MCP Registry launched in preview in September 2025
  ([registry preview announcement](https://blog.modelcontextprotocol.io/posts/2025-09-08-mcp-registry-preview/));
  the official documentation found in this pass still describes it as a preview without durability guarantees
  ([registry docs](https://modelcontextprotocol.io/registry/about)). General availability by December 2026 could
  not be confirmed `[UNVERIFIED]`.
- **Known attack classes**: tool poisoning (instructions hidden in tool descriptions, schema strings, error
  messages or resource content), rug pulls (a server changes tool definitions after approval), and
  confused-deputy problems (token pass-through, over-privileged static credentials, OAuth proxy mistakes) are
  documented by the Cloud Security Alliance
  ([tool poisoning and rug pulls, May 2026](https://labs.cloudsecurityalliance.org/research-rb/csa-whitepaper-mcp-security-tool-poisoning-20260506-csa-styl/),
  [agentic attack surface and confused deputy, May 2026](https://labs.cloudsecurityalliance.org/research-rb/csa-whitepaper-mcp-security-agentic-attack-surface-20260516/))
  and in academic work testing clients against them ([arXiv 2603.21642](https://arxiv.org/html/2603.21642)).

### 17.2 Assessment against this product's needs

| Need | MCP as it stands | Gap |
|------|------------------|-----|
| Provable absence of write capability | Tools are arbitrary functions; read-only is an untrusted hint | **Fundamental.** MCP cannot be the security boundary |
| Static, approved capability set | Tool lists may change at run time and vary by token | Must be pinned and hash-checked by the consumer |
| Typed canonical queries, push-down negotiation, cost estimates | Free-form tool schemas per server | Not standardised |
| Bulk data without passing through the model | Results are designed to be shown to a model; resource links exist | Needs out-of-band handle conventions |
| Provenance sufficient for an evidence ledger | Not specified | Must be added by convention |
| Data-classification declaration | Not specified | Must be added by convention |
| Interoperability with the wider agent ecosystem | Excellent and improving | This is MCP's value |
| Authorisation | Sound OAuth 2.1 resource-server model with audience binding | Optional; many servers use static keys |

**Judgement.** MCP is the right **interoperability** surface and the wrong **trust** surface. It is designed so a
model can discover and call tools, including write tools, with a human in the loop for consent. This product's
defining property is the opposite: there must be nothing to consent to. The baseline decision stands: native gRPC
connectors are primary; MCP is supported through a bridge, in both directions, with constraints.

### 17.3 Consuming MCP servers safely: the MCP bridge

The bridge is a first-party connector of class "MCP bridge" that presents selected tools of an external MCP server
as `search`/`get`-shaped reads. Rules:

1. **Explicit tool allow-list.** An administrator approves individual tools by name after reading their
   definitions. `readOnlyHint` is displayed as information and is never the basis for approval.
2. **Definition pinning.** The approved tool's name, description, input schema, output schema and annotations are
   hashed. On every listing the bridge recomputes the hash; any difference disables the tool until re-approved.
   Tool-list-changed notifications are never auto-accepted. This is the rug-pull control.
3. **Descriptions never reach the model.** The agent sees a description written by the administrator or generated
   and human-approved inside the platform, not the server's text. This is the tool-poisoning control.
4. **Outputs are untrusted data.** They go to the evidence ledger, through the tokenisation gateway and the
   content-isolation path, exactly like document text. `structuredContent` is validated against the pinned
   `outputSchema`; non-conforming results are rejected.
5. **Same sandbox and egress rules.** The bridge runs in a connector pod with an egress allow-list naming the MCP
   server's host. For HTTP transports the proxy admits only `POST` to the MCP endpoint with the method header
   restricted to `tools/call`, `tools/list` and `server/discover`, and tool names restricted to the approved set
   (the 2026-07-28 revision's required `Mcp-Method` and `Mcp-Name` headers make this practical at the proxy
   without parsing bodies). Stdio servers run inside the sandbox as a child process with no other network access.
6. **No sampling, no elicitation, no roots.** The bridge declares no such client capabilities and answers any
   `input_required` result with a refusal. A server cannot ask the platform's model to do anything or ask the
   user for input through this path.
7. **Authorisation.** OAuth with resource indicators and audience-bound tokens where the server supports it; the
   platform never passes a token issued for one resource to another. Static API keys are held by the secret
   broker like any other connector credential.
8. **Read-only is still the firm's responsibility at L1.** If an MCP server fronts a system with a write-capable
   credential, the bridge cannot make it read-only. The deployment guide says so in plain words, and such a bridge
   instance is limited to certification level 1 ("unverified read-only").
9. **Classification.** Because MCP has no classification declaration, the administrator supplies one at approval;
   the default is the most restrictive handling.

### 17.4 Exposing connectors as MCP servers

Optionally, the platform can expose its *already-governed* read verbs as an MCP server so that other approved
agent hosts inside the firm can use the connectors. Constraints:

- Only the seven read verbs, as tools with `outputSchema` and `readOnlyHint: true` (truthfully, in this case).
- OAuth 2.1 resource-server mode is mandatory; no anonymous or static-key access; tokens are audience-bound.
- Requests pass through the same policy engine, validators, limits, tokenisation gateway and audit chain. An MCP
  client receives handles and tokenised summaries by default, exactly as the internal agent does.
- This feature is off by default, because it widens the data-egress surface: it lets another model, possibly
  governed under a different model-risk approval, read financial-crime data. Enabling it should be a recorded
  governance decision.

---

## 18. Connector test kit and certification levels

### 18.1 What ships in the kit

| Component | Purpose | Licence of main dependency |
|-----------|---------|----------------------------|
| Protocol contract tests | Black-box gRPC tests against the running container: every declared verb behaves per spec; undeclared verbs return `UNSUPPORTED_CAPABILITY`; paging, deadlines, cancellation, error taxonomy | pytest (MIT) `[UNVERIFIED: not re-checked]` |
| Manifest validator | JSON Schema validation plus semantic checks (literal secrets, unbounded limits, POST without validator) | jsonschema (MIT) `[UNVERIFIED]` |
| Record/replay fixtures | Capture source responses once from a non-production system; scrub; replay deterministically in CI without network | vcrpy (MIT, [PyPI](https://pypi.org/project/vcrpy/)) for HTTP; SDK-level recorder for other protocols |
| Fixture scrubber | Removes credentials and replaces personal data with synthetic values before a fixture can be committed; CI secret-scanning backstop | first-party |
| Mock sources | Reference mock TM platform, mock case manager, local search index and DuckDB warehouse loaded with the synthetic dataset (see `docs/synthetic-data-and-evals.md`) | first-party |
| Read-only conformance suite | Section 18.3 | first-party |
| Property-based and fuzz tests | Section 18.5 | Hypothesis (MPL-2.0, [PyPI](https://pypi.org/project/hypothesis/); test-time dependency only, not bundled in the runtime) |
| Performance and load-safety tests | Throughput, latency, memory under paging; verifies rate limiting, breaker and cancellation actually protect the mock source | first-party |
| Canonical-output checker | Validates emitted records against the canonical model and classification completeness | first-party |

### 18.2 Contract tests

Consumer-driven: the core publishes the expectations (request and response shapes, invariants) for each connector
class; a connector passes if it satisfies them for its declared class and verbs. The same suite runs against every
supported protocol minor to produce the compatibility matrix of section 8. Pact-style tooling
([pact-python](https://pypi.org/project/pact-python/), MIT) was considered; **judgement:** gRPC with generated
stubs plus a first-party black-box suite is simpler than introducing a contract broker, so Pact is not adopted.

### 18.3 Read-only conformance suite

Static checks (run on source and on the built image):

- No import or call of write-capable client methods (HTTP `put`/`patch`/`delete`/generic `request`; database
  `executemany`; search-client `index`, `bulk`, `update`, `delete`, `reindex`, `update_by_query`,
  `delete_by_query`; object-store put/delete; message-broker produce). Implemented as an AST linter for Python
  with rule packs per popular client library, plus a dependency scan that flags HTTP stacks other than the SDK's.
- No query template containing write keywords for its language.
- No dynamic code execution, no subprocess, no raw socket creation.
- Manifest `egress` contains no forbidden method; every POST has a validator or a justified read schema.

Dynamic checks (run against a recording proxy and the mock sources):

- Exercise every verb with generated inputs; assert that **every** outbound request matches the manifest's egress
  allow-list (declared behaviour equals observed behaviour).
- Assert that the mock source's state hash is identical before and after the run (no documents, rows, statuses,
  locks, assignments or "viewed" flags changed; transient cursors all closed).
- Negative tests: feed the connector canonical queries and raw queries crafted to induce writes (injection in
  filter values, method-override headers, path traversal in ids, multi-statement SQL, scripted DSL) and assert
  denial.
- Privilege attestation works and reports truthfully against a mock credential that has a write grant.

For connectors not written in Python, static checks are limited to manifest and image inspection; the dynamic
checks carry the weight, and the certificate says so.

### 18.4 Record/replay discipline

Fixtures are evidence about a real system's behaviour and are easy to get wrong. Rules: record only from
non-production; scrub before commit; store the source product version with the fixture; re-record on a schedule
or when the source is upgraded; CI fails if a fixture is older than a configured age for `stable` connectors.

### 18.5 Fuzzing

- **Validators**: grammar-based and mutation fuzzing of SQL, DSL, Cypher and GraphQL inputs with the oracle "if
  the validator accepts, executing the regenerated query against an instrumented mock under a *write-capable*
  credential must change nothing". Differential tests compare validator verdicts with the mock engine's own
  read-only classification where available. Since ADR 0006 every connector's suite also runs an evasion battery
  (case, comment, encoding, stacked-statement and Unicode tricks, write endpoints, unlisted tools) against an
  acknowledged write-capable account and asserts that nothing reaches the wire.
- **Connectors**: property-based generation of canonical queries (boundary dates, Unicode, huge `in` lists, deep
  nesting) and of malformed source responses (truncated pages, wrong types, oversized fields, injected
  instructions in text fields) to check that the connector fails cleanly and that untrusted text is never interpreted.
- **Protocol**: malformed gRPC messages and manifest edge cases against the connector host.

### 18.6 Certification levels

| Level | Name | Requirements | Typical use |
|-------|------|--------------|-------------|
| 0 | Experimental | Manifest validates; runs in sandbox | Local development only; cannot be enabled outside a development namespace |
| 1 | Conformant | Contract tests and automated read-only conformance pass; signed image, SBOM | Evaluation environments; MCP-bridge instances whose source-side privileges are unverified |
| 2 | Verified read-only | Level 1, plus: human review of every POST endpoint and of side-effecting-read risk; before/after state test against a real non-production instance of the source; least-privilege profile documented; fuzz suite passed; performance and load-safety tests passed | Production use within a firm |
| 3 | Production-certified (per deployment) | Level 2, plus: privilege attestation live and clean in the target environment; source-system owner has signed off rate limits; canary probes scheduled; listed in the firm's connector inventory with an owner | Required for connectors feeding recommendations shown to analysts |

Levels 0 to 2 are properties of a connector version and can be asserted by a publisher. Level 3 is a property of a
deployed instance and can only be granted by the deploying firm. **Judgement:** the project should say clearly that
it does not, and cannot, certify a connector as safe for a particular bank; it provides the tests and the evidence
format.

---

## 19. Signing, provenance and the registry / marketplace story

### 19.1 Supply-chain requirements for a connector artefact

- OCI image referenced by digest.
- **Signature** with Sigstore cosign (keyless with an OIDC identity, or key-based for air-gapped publishers)
  ([Sigstore cosign](https://docs.sigstore.dev/cosign/signing/overview/)) `[UNVERIFIED in this pass]`.
- **Provenance attestation** in SLSA format stating the source repository, commit and builder
  ([SLSA specification](https://slsa.dev/spec/)) `[UNVERIFIED in this pass]`; target build level 3 for first-party
  connectors, level 2 minimum for community connectors.
- **SBOM** (CycloneDX or SPDX) attached as an OCI referrer.
- **Manifest** and **conformance report** (machine-readable test results with suite version) attached and signed.
- A **licence scan** result. A connector that bundles a copyleft or commercially restricted client library is
  flagged; whether it can be listed is a registry policy matter (see 19.3).

**Admission.** In Kubernetes, an admission policy (for example the Sigstore policy controller or Kyverno
verify-images rules `[UNVERIFIED: tool choice to be confirmed in docs/architecture.md]`) refuses any connector pod
whose image is not signed by an identity on the firm's trusted-publisher list and whose attached manifest hash is
not in the approved set. In air-gapped deployments, signatures are verified against a locally mirrored trust root
and images come from the firm's private registry.

### 19.2 Registry model

| Tier | Operated by | Contents | Trust |
|------|-------------|----------|-------|
| **Private in-house registry** | The deploying firm | Its own connectors and mirrored, re-verified copies of any external ones | The only registry a production deployment pulls from. This is the default and the expected norm for banks |
| **Community registry** | The project | Index of metadata (not necessarily hosting images): manifest, publisher identity, signatures, conformance report, certification level claimed, licence | Free to list and free to use. Entries are namespaced by verified publisher identity |
| **First-party catalogue** | The project | Reference connectors for each generic class, the MCP bridge, the file-drop connector, the mocks | Built in the project's CI with full provenance |

Community registry policies:

- **Verified publishers.** Namespace ownership verified through the publisher's code-hosting organisation or DNS
  domain, mirroring the approach taken by the MCP Registry preview
  ([registry preview announcement](https://blog.modelcontextprotocol.io/posts/2025-09-08-mcp-registry-preview/)).
  "Verified" means identity, never quality or safety.
- **No auto-update.** The platform never pulls a newer connector version on its own. Every version change is an
  administrative approval, because a new version is new code with access to financial-crime data.
- **Takedown and revocation.** A revocation list is published and signed; the connector host checks it at start
  and periodically (or from a mirrored copy when air-gapped) and refuses revoked digests.
- **Vendor-specific connectors.** Connectors for named commercial products may be published by anyone entitled to
  do so, including the vendors themselves. The project's own public repository stays generic; whether a
  vendor-specific connector may be published at all can depend on that vendor's API terms, which is the
  publisher's responsibility (needs professional review).
- **No telemetry.** The registry client sends no usage data. Firms will not accept a tool that reveals which
  source systems they run.

### 19.3 May third parties sell connectors?

This depends on the licence finally chosen and on how its restriction on selling is worded. The analysis belongs
in `docs/licence-analysis.md`; this section records the plugin-framework requirements that the licence text needs
to accommodate. **Judgement, pending legal review:**

- The connector **protocol definition, manifest schema and SDK** should be released under a plainly permissive
  licence (Apache-2.0) separate from the core platform's no-sale licence. Reasons: connector authors, including
  vendors and banks, must be able to link the SDK into their own code under whatever licence they choose without
  touching the no-sale terms; a restrictive SDK licence would deter exactly the vendor participation that makes a
  connector ecosystem viable; and interface definitions under permissive terms reduce lock-in concerns for
  adopters.
- A connector is then an **independent work** that talks to the platform over a network protocol. On that basis a
  third party charging for a connector it wrote would not be selling the platform. Whether the project *wants* to
  allow that is a product decision; the author's recommendation is to allow it (it funds the long tail of vendor
  integrations no volunteer will build) while prohibiting anyone from selling the platform itself or a hosted
  version of it, and requiring that paid connectors are not listed as "community" entries.
- A system integrator charging for the *service* of building a bespoke connector for a bank should be clearly
  permitted; the licence analysis should state this explicitly so that integrators are not left guessing.
- The community registry itself remains free to list in and free to consume.

These points are flagged as a **decision for the product owner** and as needing counsel's review; see the
challenge box in section 21.

---

## 20. The platform's own store, feedback capture and narrative export: why they are not "workflow"

### 20.1 The distinction

The hard rule concerns **source systems and operational workflow**: the platform must never change a record,
status, assignment, queue or filing in a TM platform or case manager, and must never be the place where the firm's
official case decision is made or recorded. It does not, and could not sensibly, mean that the platform stores
nothing. A system that produced recommendations and kept no record of them would fail every audit, record-keeping
and model-risk expectation discussed in `docs/regulatory-map.md`.

**Judgement.** The line is drawn as follows.

| The platform's own store holds (permitted) | The platform's own store must never hold or do (workflow) |
|---------------------------------------------|-------------------------------------------------------------|
| Evidence ledger: immutable snapshots of what was read, with provenance | The authoritative status of an alert or case |
| Recommendations with reasoning, citations, confidence and all version pins | Assignment of work to people or queues; due dates; SLAs |
| Audit hash-chain of every query, tool call, policy decision and view | Approval chains, four-eyes sign-off of the *case* |
| Analyst feedback on the recommendation (agree, disagree, reason) | The decision of record, or anything a regulator would be shown as the firm's case file |
| Investigation notebooks, annotations, saved searches, evidence boards (analyst working papers) | Filing or submission of any report; any customer or third-party communication |
| Draft narratives marked as drafts | Any outbound message, ticket, e-mail or API call that triggers action elsewhere |
| LangGraph checkpoints for replay | Any automatic synchronisation back to a source |

### 20.2 Architectural guard-rails that keep it that way

- **No outbound integration surface.** The core has no webhook sender, no e-mail sender, no ticketing client and
  no message-bus producer towards business systems. Its only outbound paths are connectors (read), the LLM
  provider, the identity provider, the secrets back-end and observability sinks. Egress policy enforces this for
  the core as it does for connectors.
- **Data model omissions.** The platform's schema has no `assignee`, `queue`, `due_date`, `case_status` or
  `approval` fields of its own. Source statuses appear only as read values inside evidence items.
- **Every recommendation is labelled** as advisory, machine-generated and not a decision of record, in the UI and
  in every export.
- **Recommendations are immutable** once issued; a later run produces a new recommendation that references the
  earlier one. There is no "close" or "resolve" action on a recommendation.
- **Retention and access** for the platform's store follow the same confidentiality rules as the underlying
  material (see `docs/security-secrets.md`), because the store contains evidence snapshots and can reveal that an
  investigation exists.

### 20.3 Feedback capture

When an analyst has taken their decision **in the source system**, the platform learns of it in one of two
read-only ways:

1. **Observed outcome.** The case-manager or alert-feed connector later reads the human's recorded disposition.
   This is the preferred ground truth for shadow mode, uplift measurement and drift monitoring, because it
   requires no extra analyst effort and cannot diverge from the system of record.
2. **Explicit feedback.** In the assistant's UI the analyst may mark the recommendation as agreed, partly agreed
   or disagreed, with a reason code and optional comment. This is stored only in the platform's store, attributed
   and time-stamped, and is clearly worded as feedback on the assistant ("Was this recommendation useful and
   correct?"), never as an action on the alert ("Close alert").

**Is explicit feedback in scope?** **Judgement: yes, with constraints.** Without it, the model-risk programme has
no data on why humans disagree, automation-bias monitoring is blind, and the evaluation harness cannot learn from
overrides. Constraints: the feedback buttons must not look like, or be named like, workflow actions; feedback must
never be a precondition for anything in the source systems; where explicit feedback and the observed outcome
conflict, the observed outcome wins and the discrepancy is itself a monitored signal; and feedback data is never
used to change prompts, indicator packs or models except through the governed change process.

One ordering rule matters for automation-bias control: in configurations that require an independent human
assessment, the UI collects the analyst's own provisional view before revealing the recommendation. That, too, is
stored only in the platform's store.

### 20.4 Narrative export

The narrative-draft graph produces a draft for a human to use. Export is deliberately manual:

- Mechanisms: copy to clipboard, or download as a file (Markdown, DOCX or PDF). There is no API push to a case
  manager and no "send to" button.
- Every export is watermarked as a machine-assisted draft requiring human review, carries the recommendation id
  and evidence ids so it can be traced back, and is logged in the audit chain (who exported what, when).
- The exported text is **rehydrated** (real names in place of tokens) only for users authorised to see them, and
  only in the browser or the export service, never by the LLM.
- Citation chips become footnotes with source system and native record identifiers so a reviewer can check each
  claim in the source system.
- The export contains no instructions or wording addressed to the customer and nothing intended for sending
  outside the firm.
- **Honest limitation.** Once text is on the clipboard the platform has no control over where it goes. Preventing
  onward disclosure, including disclosure that could tip off a subject, rests on the firm's existing procedures,
  training and data-loss-prevention controls. The platform's contribution is to make no outbound channel available
  and to log exports.

A clipboard copy is not a write to a source system by the platform; the human performs the write, with their own
credentials, in the source system's own UI, and is accountable for it. That is the intended allocation of
responsibility.

---

## 21. Verification notes, open questions and challenges to the baseline

### 21.1 What was verified in this research pass

Checked against primary sources on 2026-12-06: the MCP 2026-07-28 changelog, tools page, authorisation page and
`ToolAnnotations` schema text; OpenSearch default action groups; WASI 0.3 release status; PyPI licences and
versions for sqlglot, grpcio, protobuf, hypothesis, vcrpy and pact-python; Cilium FQDN policy behaviour (via the
Cilium documentation as summarised by search). Sandbox-runtime comparisons come from vendor and practitioner
articles and are indicative only.

### 21.2 Items marked `[UNVERIFIED]` and what to do about them

| Item | Action |
|------|--------|
| Exact search-index permission names for snapshot cursors and search templates | Determine empirically against the target version during the Phase 0 spike |
| PostgreSQL, MySQL, SQL Server, Bolt and warehouse read-only session semantics as summarised in 11.2 | Confirm against each vendor's current documentation when the relevant connector is built |
| Licences of Envoy, Cilium, distroless, pytest, jsonschema | Confirm in the dependency audit (`docs/licence-analysis.md`) |
| Availability of a permissively licensed Cypher parser for Python; Gremlin read-only strategies | Spike; keep raw graph queries disabled until resolved |
| DuckDB hardening setting names for the file-drop connector | Spike |
| MCP Registry general-availability status; component-model 1.0 status; Extism's component-model position | Re-check at design freeze |
| Sigstore, SLSA and admission-controller specifics | Owned by `docs/architecture.md` supply-chain section |

### 21.3 Open questions

1. Should `raw_query` exist at all in v1? It gives expert analysts power and gives the validators their hardest
   job. Recommended default: **off** globally, enabled per connector instance for SQL only after the validator's
   fuzz corpus is mature; typed canonical queries cover the MVP.
2. Should transient-state paging (snapshot cursors) be allowed in production, or should `stream` be restricted to
   stateless ordered paging and accept weaker snapshot consistency? Recommended default: stateless only for MVP.
3. Which sandbox profile is the default for community connectors: `hardened` (gVisor) as proposed, or `microvm`?
   Depends on the target clusters of early adopters.
4. Does the project host images in the community registry or only an index? An index-only registry lowers the
   project's supply-chain liability and hosting cost; recommended.
5. How are inbound push feeds from TM platforms (events sent to the platform) governed so they do not become a
   bidirectional integration? Specified in `docs/architecture.md`; the rule here is that acknowledgement semantics
   must not alter alert state in the source.

### 21.4 Challenge to baseline decision

> **Challenge to baseline decision 14 (licence), limited to the connector SDK.** The shared brief sets a single
> licence intent for the project: source-available, no selling. This document recommends that the connector
> protocol definition, manifest schema, SDK and test kit be carved out under Apache-2.0, and that third parties be
> allowed to charge for connectors they author (section 19.3). Without the carve-out, a vendor or integrator
> cannot safely build a connector, and the plugin ecosystem this document describes is unlikely to form. This is
> a product-owner decision and needs legal review; it does not change any architectural decision.

> **Refinement to baseline decision 5 (read verbs only), not a contradiction.** Consistent paging on some sources
> requires opening and closing a short-lived server-side cursor, which on the wire is a `POST` and a `DELETE` to
> non-search endpoints. These are not writes to business data, but they are not pure reads either. The manifest
> models them explicitly as `sideEffect: source_transient_state`, default off, individually approved and capped
> (sections 6.3, 12.2, 13 R3). The lead should decide whether the public claim is "no writes to source data"
> (accurate with cursors enabled) or the stronger "GET/HEAD/POST-search only" (requires cursors disabled).
