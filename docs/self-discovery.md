# Self-Discovery and Self-Configuration (strictly read-only)

Status: plan, nothing built. Date of research: 2026-12-06. Working product name: ELLA ("the platform" below).

This document specifies how the platform, given read-only access to a data source and a scope chosen by a person,
works out how to configure itself: it profiles the source, proposes a connector configuration and a semantic-layer
mapping to the canonical investigation model, reports which indicators and typologies the data can support, and
states its own readiness. **Nothing it proposes becomes active until a named person approves it.**

Conventions: **Fact** = verified and cited; **Judgement** = the author's recommendation; `[UNVERIFIED]` = could not be
confirmed today. Legal and regulatory statements need professional review by the deploying firm.

Related documents (written in parallel; this document is self-sufficient where they overlap):
[plugin-framework.md](plugin-framework.md) (connector classes, read-only enforcement layers),
[data-model-and-semantic-layer.md](data-model-and-semantic-layer.md) (canonical model, mapping format),
[privacy-llm-boundary.md](privacy-llm-boundary.md) (PII vault, model tiers),
[tm-knowledge-onboarding.md](tm-knowledge-onboarding.md) (learning the firm's TM semantics),
[model-risk-governance.md](model-risk-governance.md), [ui-ux.md](ui-ux.md), [roadmap.md](roadmap.md).

## Contents

1. Summary and position
2. Principles and non-goals
3. Feature catalogue (SD-xx)
4. The discovery pipeline (LangGraph graph)
5. Read-only enforcement during discovery
6. Deterministic profilers: what is measured and how
7. Entity-type, relationship and code-list inference
8. LLM-assisted mapping to the canonical model
9. Privacy during discovery
10. Outputs (with illustrative examples)
11. Human review, approval and activation
12. Re-discovery and schema drift
13. Edge cases
14. UI: mapping review and the connect-to-shadow-mode demo flow
15. Governance: lineage, validation evidence, change control
16. Evaluating mapping accuracy on synthetic datasets
17. Tools to lean on: adopt / avoid (licences verified)
18. Roadmap slice and acceptance criteria
19. Risks, open questions and challenges to the baseline
20. Sources

---

## 1. Summary and position

**What it is.** A guided, auditable onboarding capability. A connector administrator registers a secret *reference*
to a read-only credential, selects the schemas, tables, index patterns or API resources in scope, and starts a
discovery run. Deterministic profilers introspect and sample the source under strict limits. An LLM, shown only
schema, statistics and masked or tokenised sample shapes, proposes mappings to the canonical model with a confidence
score and cited evidence per mapping. A person reviews every proposal side by side with the source, then accepts,
edits or rejects it. The approved result is a set of versioned declarative files under change control. A coverage
report states which indicator packs can run, which are degraded and which cannot run with this data.

**Why it matters (Judgement).** Mapping a bank's schemas by hand is the largest hidden cost of any investigation
tool and the main source of silent error: a mis-mapped "amount" or "booking date" corrupts every downstream indicator
and every recommendation while looking plausible. Making discovery a governed product feature, rather than a
professional-services activity, is both the adoption lever and a model-risk control, because the mapping *is* part of
the model's input-data assumptions.

**Why it is the riskiest phase.** It is the first contact with systems the platform knows nothing about, with
credentials whose privileges are unknown, and with raw client data in the samples. So the design is deliberately
conservative: inspect the credential *without attempting a write*, warn loudly and stay blocked until an administrator acknowledges any write capability (ADR 0006), sample
rather than scan, throttle, prefer replicas, and keep raw values away from any LLM.

**Honest limits (Judgement).**

- Published LLM schema-matching results are useful but not dependable enough for unattended use: reported top-1
  accuracy on hard benchmarks is well below 100% and varies widely by benchmark and metric (section 17.3). Human approval of every mapping is therefore mandatory.
- "Attempt-free" privilege verification is conclusive for most SQL engines and cloud warehouses, and often
  *inconclusive* for search-index stores and bespoke REST APIs, where a user cannot always read its own role
  definitions. In those cases the platform requires a recorded administrator attestation; it never "tests" by writing.
- Discovery infers; it does not know business meaning. Enumerations, sign conventions and timezone semantics
  frequently need a person or the firm's documentation (see tm-knowledge-onboarding.md).

## 2. Principles and non-goals

| # | Principle | Consequence |
|---|---|---|
| P1 | Read-only by construction | Discovery uses only the SDK read verbs (`discover`, `describe`, `search`, `get`, `aggregate`, `stream`). No write verb exists. No temp tables, no `EXPLAIN ANALYZE`, no stored procedures. |
| P2 | Verify before touching data | The first action on any new connection is privilege inspection. Detected write capability raises a warning and blocks the run until an administrator acknowledges it (ADR 0006). |
| P3 | Sample, never scan | Bounded samples and approximate sketches. Every query carries a timeout, a row cap and a byte cap. |
| P4 | Deterministic first, LLM second | Profilers, detectors and validators are deterministic code. The LLM only proposes semantics over their compact output. |
| P5 | The LLM never sees raw client values | Schema, statistics, format masks and vault tokens only, enforced by a gate that fails closed. |
| P6 | Nothing activates without approval | Proposals are drafts. Activation needs a named approver who is not the proposer (four-eyes). |
| P7 | Everything is declarative and versioned | Connector config, mapping, code lists and data dictionary are YAML in a config repository; the run is reproducible. |
| P8 | State what is not known | Low-confidence mappings, unresolved enumerations, missing permissions and unsupported indicators are reported, never hidden. |
| P9 | Protect the source system | Replica preference, throttling, concurrency limits, circuit breakers, quiet-hours scheduling. |

Non-goals: building a general data catalogue; data migration or ETL; fixing data quality in the source; automated
activation; any tuning of or write-back to the source or the TM platform.

## 3. Feature catalogue

| ID | Feature | Phase |
|---|---|---|
| SD-01 | Connection wizard using secret references only | MVP |
| SD-02 | Attempt-free read-only verification with warn/acknowledge outcomes and least-privilege guidance | MVP |
| SD-03 | Scope selection (schemas, tables, index patterns, API resources) with volume preview | MVP |
| SD-04 | Schema introspection (information schema, index mappings, OpenAPI) | MVP |
| SD-05 | Bounded sampling and statistical profiling | MVP |
| SD-06 | Deterministic PII and field-class detection | MVP |
| SD-07 | Entity-type inference | MVP |
| SD-08 | Key, join and relationship inference | MVP (single source), Beta (cross-source) |
| SD-09 | Code-list (enumeration) discovery and mapping | Beta |
| SD-10 | LLM-assisted mapping proposals with confidence and evidence | MVP |
| SD-11 | Mapping-review UI (side by side, accept/edit/reject, diff, versions) | MVP |
| SD-12 | Data-quality scoring and report | MVP |
| SD-13 | Volume, cost and load estimation | MVP |
| SD-14 | Freshness and latency checks | MVP |
| SD-15 | Coverage report against indicator packs and typologies | MVP (basic), Beta (full) |
| SD-16 | Generated data dictionary | MVP |
| SD-17 | Discovery audit log (hash-chained, every query recorded) | MVP |
| SD-18 | Approval, activation and rollback under change control | MVP |
| SD-19 | Drift detection, re-discovery and alerts | Beta |
| SD-20 | Readiness score and gated hand-off to shadow mode | Beta |
| SD-21 | Mapping-accuracy evaluation suite on synthetic schemas | Phase 0 spike, gated from MVP |
| SD-22 | Import of existing metadata (catalogue exports, dbt manifests, DDL, JSON Schema, OpenLineage) | Beta |
| SD-23 | Multi-source entity-linking proposals | v1 |
| SD-24 | Local-model-only discovery mode | MVP |

## 4. The discovery pipeline

### 4.1 Shape

One LangGraph `StateGraph`, checkpointed in PostgreSQL so that a long run survives restarts and every step can be
inspected or replayed. Of sixteen nodes, three call an LLM. All source access happens inside the out-of-process
connector, behind the query gate described in section 5.

```mermaid
flowchart TD
    A[register_connection<br/>secret reference only] --> B[verify_read_only<br/>attempt-free privilege inspection]
    B -->|write capability found| X[WARNING, blocked until<br/>an administrator acknowledges]
    B -->|inconclusive| H0{{human: administrator attestation}}
    B -->|read-only confirmed| C[scope_selection]
    H0 --> C
    C --> H1{{human: confirm scope and load budget}}
    H1 --> D[introspect_schema]
    D --> E[estimate_volume_and_cost]
    E --> F[plan_sampling]
    F --> G[sample_and_profile]
    G --> I[detect_pii_and_field_classes]
    I --> J[infer_keys_and_relationships]
    J --> K[discover_code_lists]
    K --> L[privacy_gate<br/>build LLM-safe profile]
    L --> M[[LLM: infer_entity_types]]
    M --> N[[LLM: propose_mappings]]
    N --> O[validate_mappings<br/>deterministic tests on samples]
    O -->|failed tests, attempts left| N
    O --> P[[LLM: explain_and_flag_gaps]]
    P --> Q[score_quality_and_freshness]
    Q --> R[compute_coverage]
    R --> S[assemble_outputs]
    S --> H2{{human: mapping review}}
    H2 -->|edits| O
    H2 --> H3{{human: approve and activate, four-eyes}}
    H3 --> T[publish versioned config]
    T --> U[first shadow-mode triage]
```

### 4.2 Node table

| Node | Kind | Purpose | Inputs | Outputs | Failure handling |
|---|---|---|---|---|---|
| register_connection | Deterministic | Record source type, endpoint, secret *reference*, connector class | Wizard form | Connection draft | Reject inline secrets; reference must resolve connector-side |
| verify_read_only | Deterministic | Inspect grants, roles, scopes (section 5.2) | Connection | `CONFIRMED_READ_ONLY`, `WRITE_CAPABLE`, `INCONCLUSIVE` + findings | `WRITE_CAPABLE` blocks the run until acknowledged (ADR 0006) |
| scope_selection | Deterministic | List visible objects; person selects | Catalogue listing | Scope | Unreadable objects listed as "no permission" |
| confirm scope (interrupt) | Human | Approve scope, load budget, sampling window, replica choice | Scope, estimates | Signed scope | Run does not start without it |
| introspect_schema | Deterministic | Columns, types, constraints, mappings, aliases, API schemas | Scope | Physical schema model | Partial results kept; gaps recorded |
| estimate_volume_and_cost | Deterministic | Row/doc counts, sizes, partitions from metadata only | Schema | Volume model | Falls back to bounded count |
| plan_sampling | Deterministic | Choose sample strategy and budgets per object | Volume, source type | Sampling plan | Over-budget objects need explicit approval |
| sample_and_profile | Deterministic | Run the plan; compute profiles in the in-perimeter DuckDB workspace | Plan | Column profiles, sample handles | Timeouts lower the sample; circuit breaker pauses |
| detect_pii_and_field_classes | Deterministic (+ in-perimeter NER) | Pattern, checksum and NER detectors | Samples | Field-class candidates, PII flags | Unknown stays "unclassified = treat as sensitive" |
| infer_keys_and_relationships | Deterministic | Uniqueness, inclusion dependencies, join candidates | Profiles, sketches | Key and FK candidates with scores | Capped pair comparisons |
| discover_code_lists | Deterministic | Low-cardinality value sets with frequencies | Profiles | Code-list candidates | High-cardinality fields skipped |
| privacy_gate | Deterministic | Build the LLM-safe profile; block anything raw | All above | Safe profile | Fails closed |
| infer_entity_types | LLM (structured output) | Which canonical entity each object represents | Safe profile | Entity-type proposals + rationale | Schema-validated; abstain allowed |
| propose_mappings | LLM (structured output) | Field-to-canonical mappings, transforms, code-list maps | Safe profile, canonical model, shortlists | Mapping proposals with confidence and evidence refs | Constrained to shortlisted candidates |
| validate_mappings | Deterministic | Execute proposed transforms on samples; type, range, referential and plausibility tests | Proposals, samples | Pass/fail per mapping | Max two repair loops, then flag for human |
| explain_and_flag_gaps | LLM | Plain-language notes, open questions for the reviewer | Proposals, test results | Review notes | Optional; run completes without it |
| score_quality_and_freshness | Deterministic | Data-quality dimensions, freshness lag | Profiles, mapping | DQ report | - |
| compute_coverage | Deterministic | Evaluate indicator-pack data requirements against the mapping | Mapping, pack manifests | Coverage report | - |
| assemble_outputs | Deterministic | Write draft artefacts and audit bundle | All | Draft config set | - |
| mapping review (interrupt) | Human | Accept, edit, reject each mapping | Draft | Reviewed mapping | Edits re-run validation |
| approve and activate (interrupt) | Human, second person | Four-eyes approval | Reviewed draft, reports | Signed version | Approver must differ from reviewer |
| publish | Deterministic | Commit versioned config; register lineage | Signed version | Active mapping version | Atomic; rollback by version pointer |

**Judgement.** The graph is a fixed pipeline with two bounded loops. An agent that
freely composes queries against an unknown production system is the wrong risk posture for this phase. The LLM never
authors a query during discovery; all queries come from fixed, reviewed templates parameterised by the planner.

### 4.3 State (outline)

`connection_ref`, `source_type`, `privilege_findings`, `scope`, `load_budget`, `physical_schema`, `volume_model`,
`sampling_plan`, `profile_handles` (DuckDB/Parquet handles, never rows), `field_classes`, `key_candidates`,
`relationship_candidates`, `code_lists`, `safe_profile_ref`, `entity_proposals`, `mapping_proposals`,
`validation_results`, `dq_report`, `coverage_report`, `review_decisions`, `approvals`, `model_pin`
(provider, model, prompt version), `budget_counters` (queries, rows, bytes, seconds, tokens), `audit_refs`.

## 5. Read-only enforcement during discovery

Defence in depth. Any one layer may fail; the design assumes it will. The generic layers (SDK without write verbs,
egress proxy, validators) are specified in plugin-framework.md; this section adds what is specific to first contact.

| Layer | Control | Stops |
|---|---|---|
| L0 Credential | A dedicated least-privilege read-only role, issued by the source owner | Everything, if done properly |
| L1 Connection-time verification | Attempt-free privilege inspection; warn and block on write capability until acknowledged | Over-privileged credentials |
| L2 Session | Read-only session/transaction settings, timeouts | Accidental writes, runaway queries |
| L3 Query templates | Fixed, reviewed templates; no LLM-authored queries in discovery | Creative or injected queries |
| L4 Parser/allow-list | Parse every statement or request; allow-list of statement types, functions, endpoints | DDL/DML, side-effecting functions, scripts |
| L5 Egress proxy | Method and path allow-list per connector | Anything the connector should not call |
| L6 Budgets | Row, byte, time, rate and concurrency limits; circuit breaker | Load impact |
| L7 Audit | Every statement and response size logged, hash-chained | Undetected deviation |

### 5.1 Outcomes of verification

| Outcome | Meaning | Behaviour |
|---|---|---|
| `CONFIRMED_READ_ONLY` | Inspection shows no write, DDL, admin or ownership capability on any reachable object | Proceed |
| `WRITE_CAPABLE` | Any write, DDL, ownership, superuser or admin capability detected | **Warn and block.** Loud banner, findings listed, generated least-privilege role script offered. An administrator can acknowledge the exact privilege set with a mandatory reason; the acknowledgement expires (default 90 days), is voided by any new write privilege, and the banner stays visible while it is true (ADR 0006). |
| `INCONCLUSIVE` | Privileges cannot be fully read by this credential | Blocked until an administrator attestation is recorded: the role definition export is attached, a named source-system owner attests it is read-only, and the platform parses the export where the format is known. |
| `BROADER_THAN_SCOPE` | Read-only, but can read more than the selected scope | Warn; recommend narrowing; proceed only inside scope (enforced by L4) |

**Judgement on the override question (changed by ADR 0006).** This document first ruled that there is no "proceed
anyway" for `WRITE_CAPABLE`. The owner reversed that: real accounts are often over-privileged and cannot always be
fixed quickly. The acknowledgement is admin-only, per connector instance, bound to the exact privilege set, has a
mandatory reason and an expiry, and is written to the audit log. It does not hide the warning. The better remedy is
still a new credential, and the platform still generates the role script. Safety while an acknowledgement stands
rests on the request layer, which is tested with an evasion battery under a write-capable account.

**Why attempt-free.** Probing by attempting a write (even one expected to fail, or one rolled back) is itself a write
attempt against a production system, may trip security monitoring, and in the worst case succeeds. Verification is
therefore by metadata inspection only.

### 5.2 What to inspect, by source type

**PostgreSQL and compatible** (Fact: functions and settings per the
[PostgreSQL documentation on access-privilege inquiry functions](https://www.postgresql.org/docs/current/functions-info.html),
[predefined roles](https://www.postgresql.org/docs/current/predefined-roles.html) and
[client connection defaults](https://www.postgresql.org/docs/current/runtime-config-client.html)):

- Role attributes in `pg_roles` for the session user and every role it is a member of (recursively):
  `rolsuper`, `rolcreatedb`, `rolcreaterole`, `rolreplication`, `rolbypassrls` must all be false.
- Membership of predefined roles: refuse on `pg_write_all_data`, `pg_write_server_files`, `pg_execute_server_program`,
  `pg_read_server_files`, `pg_signal_backend`, `pg_maintain`, `pg_checkpoint`; `pg_read_all_data` produces a
  `BROADER_THAN_SCOPE` warning.
- `has_database_privilege(..., 'CREATE')`, `has_database_privilege(..., 'TEMP')` (temp-table creation is a write to
  the server and is refused by default), `has_schema_privilege(..., 'CREATE')` for every schema.
- `has_table_privilege` for `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE`, `REFERENCES`, `TRIGGER` on every table and view
  visible; `has_sequence_privilege(..., 'UPDATE')`; object ownership (`pg_class.relowner`) because owners can always
  write and alter.
- `EXECUTE` on functions is unavoidable for built-ins, so function control is done at L4 (allow-list), not here.
- Session posture set by the connector and then read back: `default_transaction_read_only = on`,
  `statement_timeout`, `lock_timeout`, `idle_in_transaction_session_timeout`; `pg_is_in_recovery()` tells the wizard
  whether this is a standby.

Fact: a read-only transaction in PostgreSQL is a useful backstop but not a security boundary on its own. The
documentation for [`SET TRANSACTION`](https://www.postgresql.org/docs/current/sql-set-transaction.html) lists what it
blocks (writes to non-temporary tables, DDL, `COMMENT`, `GRANT`, and so on); functions with external side effects,
advisory locks and backend signalling are not covered by it. Hence the function allow-list at L4.

**Other SQL engines** (same pattern, engine-specific catalogue views):

| Engine | Inspect | Refuse on |
|---|---|---|
| SQL Server | [`sys.fn_my_permissions`](https://learn.microsoft.com/en-us/sql/relational-databases/system-functions/sys-fn-my-permissions-transact-sql) at server, database and object level; role membership via `IS_ROLEMEMBER`/`IS_SRVROLEMEMBER` | `CONTROL`, `ALTER`, `INSERT`, `UPDATE`, `DELETE`, `EXECUTE` on user procedures, `db_owner`, `db_datawriter`, `db_ddladmin`, `sysadmin` |
| Oracle | [`SESSION_PRIVS`](https://docs.oracle.com/en/database/oracle/oracle-database/19/refrn/SESSION_PRIVS.html), `SESSION_ROLES`, `USER_TAB_PRIVS`, `USER_SYS_PRIVS` | Any `CREATE`/`ALTER`/`DROP`/`INSERT`/`UPDATE`/`DELETE`/`EXECUTE ANY` privilege, `DBA`, `RESOURCE`; `SELECT ANY TABLE` warns |
| MySQL/MariaDB | [`SHOW GRANTS`](https://dev.mysql.com/doc/refman/8.4/en/show-grants.html) for current user and active roles | Anything other than `USAGE`, `SELECT`, `SHOW VIEW` |
| Snowflake-class warehouse | [`SHOW GRANTS TO ROLE`](https://docs.snowflake.com/en/sql-reference/sql/show-grants) across the role hierarchy | `OWNERSHIP`, `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE`, `CREATE *`, `MODIFY`, `OPERATE` on warehouses beyond `USAGE` |
| BigQuery-class warehouse | [`testIamPermissions`](https://cloud.google.com/bigquery/docs/reference/rest/v2/tables/testIamPermissions) for a fixed list of write permissions on each dataset/table | Any `*.update`, `*.create`, `*.delete`, `tables.updateData`; note query jobs need `jobs.create`, which is a billing-side permission and is accepted |

Syntax and view names above are cited from vendor documentation; behaviour on each engine version must be covered by
the connector's conformance tests before the check is trusted (`[UNVERIFIED]` until those tests exist).

**Search-index stores** (OpenSearch/Elasticsearch-compatible):

- Elasticsearch-compatible clusters expose a
  [has-privileges API](https://www.elastic.co/docs/api/doc/elasticsearch/operation/operation-security-has-privileges)
  that answers "does the current user hold privilege X on index pattern Y" without performing X. The check asks about
  `write`, `index`, `create`, `delete`, `create_index`, `delete_index`, `manage`, `all` on `*` and on the scope
  patterns, and the cluster privileges `manage*`, `all`. Any `true` means `WRITE_CAPABLE`.
- OpenSearch's security plugin documents permissions and roles in its
  [permissions reference](https://docs.opensearch.org/latest/security/access-control/permissions/) and exposes the
  caller's identity and mapped roles through an account/authinfo endpoint
  ([security API](https://docs.opensearch.org/latest/security/access-control/api/)). A non-admin user generally cannot
  read the *definition* of its roles, and an equivalent of has-privileges is `[UNVERIFIED]` for current OpenSearch
  versions. So on OpenSearch the default outcome is `INCONCLUSIVE` unless either (a) the mapped roles are all
  recognised built-in read-only roles, or (b) the administrator supplies the role definition export, which the
  platform parses: allowed index permissions are an allow-list (`read`, `search`, `get`, `indices:data/read/*`,
  `indices:admin/mappings/get`, `indices:admin/get`, `indices:admin/aliases/get`, `indices:monitor/stats` and
  similar read-only monitor actions); anything matching `indices:data/write/*`, `indices:admin/*` beyond the listed
  gets, `cluster:admin/*`, `crud`, `write`, `manage*`, `indices_all`, `cluster_all` or `*` is refused.
- Record whether field-level security, field masking or document-level security is active for the credential,
  because it changes what discovery can see (section 13.6).

**REST and GraphQL APIs** (TM platform, case manager, KYC services):

- OAuth2: read the granted scopes from the token response or by
  [token introspection (RFC 7662)](https://www.rfc-editor.org/rfc/rfc7662); refuse on any scope that is not on the
  connector manifest's read-scope allow-list (typical refusals: `*.write`, `*.manage`, `admin`, wildcard scopes).
- Where the product exposes a "who am I / my permissions" endpoint, read roles and refuse on any non-read role.
- Parse the OpenAPI document ([OpenAPI Specification](https://spec.openapis.org/oas/latest.html)): build the endpoint
  allow-list from `GET`/`HEAD` operations plus individually named search-style `POST` operations approved by a person.
  Record which write operations exist so the egress proxy explicitly denies them.
- API keys with no introspection are `INCONCLUSIVE`: attestation required, and the egress allow-list is the main
  compensating control. Note the known residual risk: some products implement side effects behind `GET` (for example
  "mark as viewed", lock-on-open). Each case-manager and TM connector must document and test for this.

**File drops (CSV/Parquet in object storage):** inspect the bucket policy or use the provider's policy-simulation or
`testIamPermissions`-style call; refuse on put/delete permissions.

### 5.3 Least-privilege role guidance

For each source type the wizard generates a script or checklist *for the source owner to run* (the platform never
runs it). Illustrative PostgreSQL shape:

```sql
-- Run by the database owner, not by the platform. Review before use.
CREATE ROLE ella_discovery NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT CONNECT ON DATABASE <db> TO ella_discovery;
GRANT USAGE ON SCHEMA <schema> TO ella_discovery;
GRANT SELECT ON <schema>.<table_1>, <schema>.<table_2> TO ella_discovery;   -- named objects only
REVOKE TEMPORARY ON DATABASE <db> FROM ella_discovery;
ALTER ROLE ella_discovery SET default_transaction_read_only = on;
ALTER ROLE ella_discovery SET statement_timeout = '30s';
ALTER ROLE ella_discovery SET lock_timeout = '1s';
ALTER ROLE ella_discovery CONNECTION LIMIT 2;
-- Login user created separately with short-lived credentials issued by the secret manager.
```

Search-index equivalent: a role with cluster permission limited to what search needs, index permissions `read` plus
get-mappings/get-aliases/stats on the named index patterns only, and field-level security excluding fields that
investigations do not need. Recommended additions: a read replica or a snapshot-restored copy as the target;
short-lived dynamic credentials; a resource group or workload-management queue with low priority.

### 5.4 Query allow-listing and parsing

- **SQL.** Every statement is parsed with sqlglot (Fact: MIT, see section 17) in the source dialect and must satisfy:
  exactly one statement; root node `SELECT` (or `WITH ... SELECT` whose CTEs are all `SELECT`); no `INTO`, no
  `FOR UPDATE/SHARE`, no DML inside CTEs, no `CALL`/`EXEC`/`DO`, no `COPY`, no `SET` other than the connector's fixed
  session preamble, no `EXPLAIN ANALYZE`; all functions on a per-dialect allow-list (aggregates, casts, string/date
  functions, approximate-distinct, sampling). Explicitly denied families: sequence functions, advisory locks, large
  objects, backend signalling, file access, `dblink`/foreign-data calls, sleep, extended stored procedures, any
  user-defined function. Every table reference must resolve inside the approved scope. A `LIMIT`/`TOP`/`FETCH FIRST`
  is injected if absent. Unparseable means rejected.
- **Search DSL.** Allow-listed endpoints only: `_search`, `_count`, `_field_caps`, `_mapping`, `_alias`,
  `_cat/indices` or `_stats` (metadata), point-in-time open/close where permitted. Body validation: `size` capped,
  `timeout` and `terminate_after` mandatory, `track_total_hits` bounded, aggregation count and bucket count capped,
  **no `script`, `script_fields`, `scripted_metric`, runtime mappings, `_update_by_query`, `_delete_by_query`,
  `_reindex`, `_bulk`**, no stored-script or search-template invocation, no wildcard-leading or regex queries on text
  fields during discovery.
- **REST.** Method and path allow-list from the approved OpenAPI subset; query parameters validated against the
  schema; page size capped.
- **No LLM-authored queries in discovery.** Templates only (section 4.2, Judgement).

### 5.5 Timeouts, limits and load controls

Defaults (configurable downwards freely, upwards only by policy change):

| Control | Default |
|---|---|
| Statement timeout | 30 s (SQL), 20 s (search) |
| Lock timeout | 1 s |
| Rows fetched per query | 10,000 |
| Bytes per response | 32 MiB |
| Sample per object | 50,000 rows or 1% (whichever is smaller), max 3 strata |
| Concurrency per source | 2 |
| Request rate | 2 queries/s with jitter |
| Total run budget | 500 queries, 60 minutes, 5 million rows, per source |
| Circuit breaker | Pause 5 min after 3 timeouts or if p95 latency doubles against the first 20 queries; abort after 3 pauses |
| Scheduling | Optional quiet-hours window; default "ask" for sources tagged production-primary |

Target preference, in order: (1) reporting replica or hot standby, (2) snapshot-restored or cloned copy, (3) cross-
cluster replica or data-lake export, (4) production primary, only with explicit owner approval and quiet hours. The
wizard records which was used. Fact: PostgreSQL standbys are inherently read-only for user queries
([hot standby](https://www.postgresql.org/docs/current/hot-standby.html)), which also strengthens L2.

Never used: full scans of large tables, `COUNT(DISTINCT)` on unbounded data (approximate sketches instead),
`ORDER BY random()`, cross joins, unbounded `SELECT *`, deep pagination (`from` + `size`) on search indexes.

### 5.6 Credentials

Secret-manager references only (for example `openbao://kv/connectors/<id>#password`). Resolution happens inside the
connector process at connection time. The orchestrator, the LangGraph state, traces, logs, the review UI and every
LLM prompt carry the reference string at most. Short-lived dynamic credentials are preferred, and discovery
credentials should be distinct from run-time credentials so they can be revoked after onboarding. Detail in
security-secrets.md.

## 6. Deterministic profilers

All profile computation happens in the in-perimeter DuckDB workspace over the bounded sample, or is pushed down as
cheap aggregates. Fact: DuckDB (MIT) provides
[`SUMMARIZE`](https://duckdb.org/docs/stable/guides/meta/summarize) for per-column min, max, approximate distinct,
average, standard deviation, quartiles and null percentage, and
[reservoir/system sampling](https://duckdb.org/docs/stable/sql/samples); these cover most of the table below without
another dependency.

| Area | Measures | Method |
|---|---|---|
| Schema | Name, declared type, nullability, defaults, constraints, comments, indexes; for indexes: mapping type, analyser, `nested`/`object`, multi-fields, `ignore_above`, dynamic templates | Catalogue views, mapping and field-capabilities APIs, OpenAPI/JSON Schema |
| Volume | Row/doc count, table/index size, partitions, growth per day | Catalogue statistics (`pg_class.reltuples`, index stats), partition metadata; bounded counts only as fallback |
| Completeness | Null rate, empty-string rate, sentinel values (`0`, `N/A`, `9999-12-31`, `1900-01-01`) | Sample statistics |
| Cardinality | Approximate distinct count, uniqueness ratio | HyperLogLog sketch on sample; search-store [cardinality aggregation](https://docs.opensearch.org/latest/aggregations/metric/cardinality/) |
| Distribution | Min/max/quantiles, top-k with frequencies, histogram, length distribution | Sample statistics; `terms`/`percentiles` aggregations with caps |
| Format | Character-class masks (`AAnn nnnn nnnn`), regex family, checksum validity (IBAN mod-97, LEI ISO 17442 check digits, BIC structure, ISIN and card Luhn), date/time patterns, decimal scale | Deterministic recognisers |
| Time fields | Candidate event, booking, value, created, updated timestamps; min/max date; timezone evidence (offset present, midnight clustering, hour-of-day histogram); epoch units | Heuristics over type, name tokens and distribution |
| Amount/currency | Numeric scale, sign convention (signed vs debit/credit flag), minor-unit storage, companion currency field (ISO 4217 membership), round-amount share | Co-occurrence and distribution tests |
| Identifiers | Customer, account, transaction, order, instrument (ISIN/CUSIP/SEDOL/FIGI patterns), alert, case identifiers | Uniqueness + format + name tokens |
| Keys and joins | Primary-key candidates; inclusion dependencies between columns (candidate foreign keys); join cardinality (1:1, 1:N, N:M); orphan rate | Section 7.2 |
| Freshness | Latest event time vs now; ingest lag (event vs load timestamp); update cadence; gaps by day | Max of time fields, daily count histogram |
| Nested structure | Paths, array lengths, object-array vs `nested`, sparsity per path | Sample document walk |

## 7. Entity-type, relationship and code-list inference

### 7.1 Entity-type inference

Two stages. **Stage 1 (deterministic scoring)**: each object is scored against a signature per canonical entity.

| Canonical entity | Signature evidence |
|---|---|
| Transaction/Payment | Amount + currency + event timestamp + two party/account references; high row count; near-unique id; debit/credit indicator |
| Order | Instrument id + side (buy/sell) + quantity + price/limit + order status + order timestamp; amendments/cancels |
| Execution/Trade | Order reference + executed quantity/price + venue + execution timestamp |
| Settlement | Trade reference + intended vs actual settlement date + status (settled/failed/pending) + delivery/payment type + place of settlement |
| Party/KYC | Name fields, date of birth or incorporation, addresses, nationality/country, risk rating, onboarding date; low row count relative to transactions |
| Account | Account identifier (IBAN-like), owner reference, product type, open/close dates, status |
| Alert | Scenario/rule reference, score, created timestamp, status/disposition, subject reference |
| Case (read reference) | Case id, linked alerts, status, assigned group, closure reason, narrative text |
| ScreeningHit | List name, matched name, match score, subject reference |

**Stage 2 (LLM, structured output)** sees the safe profile and the stage-1 scores and returns, per object, the
proposed entity (or "mixed/denormalised", "reference data", "unknown"), a rationale citing profile facts, and an
abstention when evidence is thin. Disagreement between stages is surfaced to the reviewer, never resolved silently.

### 7.2 Key and relationship inference

- **Primary-key candidates**: uniqueness ratio above 0.999 on the sample with zero nulls; declared keys take
  precedence. Sample uniqueness does not prove population uniqueness; the report says so.
- **Foreign-key candidates**: declared constraints first. Otherwise unary inclusion-dependency discovery restricted
  to compatible types and plausible pairs (identifier-class fields only, name-token similarity as a prior), computed
  with MinHash/Bloom sketches of distinct values so that no pairwise join runs on the source. Each candidate carries
  containment (share of child values found in the parent sample), cardinality and orphan rate.
- **Sampling caveat (Fact of statistics, Judgement on design)**: independent random samples of two tables rarely
  share keys, so containment computed on them is biased towards zero. The planner therefore uses *correlated
  sampling*: sample the child, then fetch the matching parents by key with a bounded `IN`-list (`get` verb), or
  hash-based sampling on the key (`hash(key) mod N = 0`) on both sides where the engine supports a cheap hash.
- **Denormalised stores**: for document stores the "relationship" is often embedding (party attributes inside the
  transaction document). The profiler detects repeated attribute groups keyed by an identifier and proposes that the
  embedded group maps to a second canonical entity derived from the same source object.
- **Alert-to-transaction lineage**: specific detectors look for alert objects containing transaction-id arrays, a
  link table, or a time window plus subject reference. This lineage is what later lets the assistant explain why an
  alert fired; where it is absent the coverage report says so (see tm-knowledge-onboarding.md).

### 7.3 Code-list (enumeration) discovery

Fields with low cardinality (default: fewer than 200 distinct values and under 1% of row count) are treated as code
lists. The profiler captures values with frequencies. Mapping order: (1) exact match to standard lists (ISO 3166
countries, ISO 4217 currencies, ISO 10383 MIC, ISO 20022 external code sets, FIX side/order-type values);
(2) reference tables in scope that look like code/description lookups (joined by containment);
(3) the firm's data dictionary or TM documentation via knowledge sources; (4) LLM proposal from the code strings
themselves. Code values are usually not personal data and may be shown to the LLM, **except** where a deterministic
detector flags the value set as potentially identifying (for example branch or relationship-manager codes), in which
case they are tokenised. Unmapped codes are listed as open items; an indicator that depends on an unmapped code is
marked degraded in the coverage report. Unknown values appearing later are drift events (section 12).

## 8. LLM-assisted mapping to the canonical model

### 8.1 Method

Following the pattern that performs best in the recent literature (retrieve candidates cheaply, then let an LLM
rerank and justify; section 17.3), with deterministic verification added on top:

1. **Candidate generation (deterministic)**: for each source field, shortlist up to five canonical attributes using
   type compatibility, field-class detectors, name-token similarity against the canonical attribute's name, synonyms
   and description, and, where bundled, embedding similarity computed by an in-perimeter embedding model.
2. **Proposal (LLM, structured output)**: per source object, the LLM receives the safe profile, the shortlist, the
   canonical entity definition and any imported metadata (comments, catalogue descriptions, documentation extracts
   with provenance). It returns for each field: target attribute or `UNMAPPED`/`CUSTOM_EXTENSION`, transform from the
   safe expression language (cast, unit scale, sign rule, timezone rule, code-list map, concatenation, path
   extraction), raw model confidence, and the evidence items it relied on (profile facts by ID). It may only choose
   from the shortlist or abstain; inventing a canonical attribute is a schema-validation failure.
3. **Verification (deterministic)**: the transform is executed on the in-perimeter sample. Tests: type and parse
   success rate, range plausibility (dates within the plausible window, amounts not all zero), ISO membership after
   mapping, uniqueness for identifiers, referential containment for references, cross-field consistency (currency
   present when amount present; settlement date not before trade date beyond tolerance).
4. **Second opinion (optional)**: a second pass with a different prompt or model; agreement feeds confidence.

### 8.2 Confidence

The displayed confidence is a calibrated score, kept separate from the model's self-reported figure. It comes from a small logistic model over:
candidate-generation rank and margin, detector agreement, verification pass rates, self-consistency across passes,
presence of imported documentation, and the raw model confidence. It is calibrated on the synthetic schema corpus
(section 16) and reported with its reliability diagram in the validation pack. Bands: **High** (>= 0.90),
**Medium** (0.60 to 0.90), **Low** (< 0.60). Bands change the UI treatment (section 14) but **never** remove the
need for human approval. Bulk acceptance is offered for High-band fields only, still as an explicit human action,
and never for fields in the critical set (amount, currency, event time, party and account identifiers, direction,
alert-to-transaction links, any field classified as personal data).

### 8.3 Evidence per mapping

Each proposal stores: the profile facts cited (IDs into the discovery evidence ledger), candidate shortlist with
scores, transform, verification results, model/prompt version, and rationale text. The reviewer sees all of it.
This follows the platform-wide rule that every claim cites evidence.

## 9. Privacy during discovery

Sampled values are client data. The control set:

| Control | Design |
|---|---|
| Where raw samples live | Only in the connector process and the in-perimeter DuckDB workspace (encrypted volume, per-run, TTL default 7 days, then crypto-shredded). Never in PostgreSQL application tables, logs, traces or prompts. |
| What the LLM receives | Field names and paths, declared types, statistics, format masks, checksum-validity rates, detector labels, top-k of *non-sensitive* code values, and (optionally) vault-tokenised sample shapes. |
| Classification order | (1) deterministic detectors: patterns, checksums, dictionaries, in-perimeter NER (Presidio-style; Fact: [Microsoft Presidio](https://github.com/microsoft/presidio) is MIT); (2) LLM on field names plus masked profiles; (3) human confirmation in review. A field is "unclassified, treat as sensitive" until step 3. |
| Masking | Character-class masks (`Aaaaa Aaaaaaa`, `AA99 AAAA 9999 9999 99`), length buckets, token types (`PERSON_014`). Rare-value suppression: top-k values are shown only for fields classed non-personal and only when frequency >= k (default 20). |
| Numeric and date statistics | Quantiles are rounded; min/max of fields classed as personal (for example date of birth) are bucketed. Exact extremes of a transaction amount can identify a client; the safe profile carries rounded quantiles and a round-amount share instead. |
| Field names | Normally safe, but some schemas embed client or product names in table or index names. A deterministic check against the firm's configured sensitive-terms list tokenises such names before the prompt. |
| Privacy gate | A single deterministic node builds the safe profile and runs an outbound leak scanner (pattern detectors plus exact-match lookup of every sampled raw value above a length threshold). Any hit blocks the call and raises an incident. Fails closed. |
| Model tier | Default for discovery is **T0 (local/in-perimeter model)**. T1/T2 models may be enabled by policy and still receive only the safe profile. Policy-as-code decides; the decision is logged. |
| Free text and documents | Narrative fields are profiled for length, language and detector hit rates only. No free-text samples go to any model outside T0. |
| Human reviewers | The reviewer sees raw sample values in the UI only with the "view source samples" permission, with access logged; otherwise masked samples. |

**Residual leakage (Judgement).** Schema and statistics leak something: that a firm monitors a given product, the
scale of its book, the existence of a field such as "sar_filed_flag". For most firms that is confidential business
information rather than personal data, and is a reason to prefer T0 for discovery. Mapping quality with a local model
must therefore be measured, not assumed (section 16); if a local model fails the gate, the fallback is deterministic
candidates plus fully manual review. The platform does not switch to a cloud model on its own.

## 10. Outputs

All outputs are draft until approved, stored as files in the configuration repository of the deployment (Git or the
platform's versioned config store) and referenced from PostgreSQL by content hash.

### 10.1 Connector configuration (illustrative)

```yaml
apiVersion: caveat/v1
kind: ConnectorConfig
metadata: {id: payments-index, version: 0.1.0-draft, discovery_run: DR-2027-0001}
spec:
  class: search-index
  endpoint_ref: config://sources/payments-index/endpoint
  credential_ref: openbao://kv/connectors/payments-index#api_key      # reference only
  read_only_verification: {outcome: INCONCLUSIVE, attestation: ATT-0007, verified_at: 2027-01-12T09:14:00Z}
  target_preference: cross-cluster-replica
  scope:
    index_patterns: ["payments-*"]
    time_field: booking_ts
    excluded_fields: ["internal_notes"]
  limits: {timeout_s: 20, max_page: 1000, max_rows_per_query: 10000, rate_per_s: 2, concurrency: 2}
  pagination: search_after
  pushdown: {filters: true, aggregations: [terms, date_histogram, sum, cardinality], scripts: false}
```

### 10.2 Mapping (illustrative; the authoritative format is in data-model-and-semantic-layer.md)

```yaml
apiVersion: caveat/v1
kind: Mapping
metadata: {id: payments-index.transaction, version: 0.1.0-draft, canonical_model: 1.0}
spec:
  source: {connector: payments-index, object: "payments-*"}
  entity: Transaction
  fields:
    - target: transaction.id
      source: txn_ref
      proposal: {confidence: 0.97, band: high, evidence: [PF-0012, PF-0013], status: accepted, by: reviewer-a}
    - target: transaction.amount
      source: amt_minor
      transform: "decimal(amt_minor) / pow(10, currency_minor_units(ccy))"
      proposal: {confidence: 0.81, band: medium, evidence: [PF-0020, VT-0031], status: edited, by: reviewer-a,
                 note: "Stored in minor units; confirmed with data owner"}
    - target: transaction.direction
      source: dc_ind
      code_list: {D: DEBIT, C: CREDIT, R: UNMAPPED}        # 'R' unresolved: open item OI-004
      proposal: {confidence: 0.58, band: low, status: pending}
    - target: transaction.booked_at
      source: booking_ts
      transform: "to_utc(booking_ts, assume_tz='Europe/London')"
      proposal: {confidence: 0.74, band: medium, evidence: [PF-0041], status: pending,
                 note: "No offset stored; hour histogram suggests local time"}
  classification_overrides:
    - {source: bene_name, class: PII.NAME, tipping_off_sensitive: false}
```

### 10.3 Data dictionary (extract)

| Source field | Type | Canonical target | Class | Null % | Distinct (approx.) | Format | Notes |
|---|---|---|---|---|---|---|---|
| txn_ref | keyword | transaction.id | Identifier | 0.0 | ~ all | `A{3}9{12}` | Unique in sample |
| amt_minor | long | transaction.amount | Financial | 0.0 | 412k | integer | Minor units |
| ccy | keyword | transaction.currency | Reference | 0.0 | 37 | ISO 4217 100% | - |
| bene_name | text | counterparty.name | PII.NAME | 2.1 | 1.9M | free text | Tokenised to LLM |
| dc_ind | keyword | transaction.direction | Reference | 0.0 | 3 | code | Code `R` unmapped |

### 10.4 Data-quality report

Scored per object on six dimensions, 0 to 100, with the measurements behind each score:
completeness (null and sentinel rates on mapped critical fields), validity (format/checksum/ISO membership),
uniqueness (identifier duplication), consistency (cross-field and referential tests, orphan rate), timeliness
(freshness lag, ingest cadence, gaps), and plausibility (distribution sanity: negative amounts where unsigned
expected, future dates, timestamp clustering at midnight). Each finding states its impact on named indicators.
The score is an aid to conversation with data owners; the firm sets thresholds. The platform reports, it does not
remediate.

### 10.5 Coverage report

Each indicator pack declares the canonical attributes it needs (required, optional, and minimum quality). The
coverage engine evaluates the approved (or draft) mapping against those declarations deterministically.

| Typology / indicator | Status | Why |
|---|---|---|
| Structuring below threshold | Supported | Amount, currency, time, account, channel all mapped, DQ above minimum |
| Rapid in-out (pass-through) | Supported | Direction mapped except code `R` (0.4% of rows): caveat recorded |
| Counterparty concentration | Degraded | Counterparty identifier 31% null; falls back to tokenised name matching |
| Cross-border to high-risk jurisdictions | Not supported | No counterparty country or bank country field in scope |
| Wash trade / self-match | Not supported | No order or execution data connected |
| Settlement fails pattern | Not supported | No settlement status source |
| Sanctions-evasion indicators | Degraded | Screening hits not connected; only payment-reference text heuristics |

The same matrix drives the UI's capability banner so analysts see what the assistant cannot assess, and it becomes a
documented limitation in the model card.

### 10.6 Readiness score

The readiness score is a gate. Ready for shadow mode requires: read-only verification passed or attested; all
critical-set mappings approved; no critical DQ failure; at least one indicator pack fully supported; freshness
within the configured tolerance; privacy classification confirmed for every mapped field; four-eyes approval recorded.

### 10.7 Discovery audit log

Hash-chained, append-only events in the platform's audit store: who started the run, scope and budget approvals,
privilege findings, **every statement or request sent to the source (text, template id, parameters hashed where they
contain values), duration, rows and bytes returned**, sampling plan, every LLM call (model, prompt version, safe-
profile hash, output hash, policy decision), every review action, approvals, publication. No raw values. Exportable
as an evidence bundle for the source-system owner, internal audit and model validation.

## 11. Human review, approval and activation

- **Roles**: connector administrator (runs discovery), mapping reviewer (data steward or senior analyst with domain
  knowledge), mapping approver (different person; typically data owner or model owner delegate), model validator
  (read access to everything, may block activation).
- **Lifecycle**: `draft -> in_review -> reviewed -> approved -> active -> superseded | rolled_back`. Only `active`
  versions are used by agent graphs. Shadow-mode runs may be pinned to an `approved` version.
- **Change control**: mappings are semver-versioned. Major = change to a critical-set field, entity type, or
  classification downgrade; minor = new optional fields or code values; patch = notes. A major change triggers the
  re-validation checks in section 15. Every recommendation records the mapping version it used, so any past
  recommendation can be replayed against the mapping that was live at the time.
- **Rollback**: move the active pointer to the previous version; logged; no source-system effect.

## 12. Re-discovery and schema drift

| Drift type | Detection | Default action |
|---|---|---|
| Structural: field added/removed/retyped, new index in a pattern, mapping conflict across indices | Scheduled lightweight introspection (metadata only, default daily) compared with the stored schema fingerprint | Alert; removed/retyped critical field suspends dependent indicators and flags affected recommendations |
| Code-list: new enumeration value | Daily top-k comparison on recent window | Alert; unmapped value counted; dependent indicators marked degraded above a threshold share |
| Statistical: null-rate, distribution or volume shift | Weekly bounded profile vs baseline (population stability index, null-rate delta, volume z-score) | Alert with DQ delta; no automatic change |
| Freshness: feed stalled | Max event time vs expected cadence | Alert; assistant shows "data as of" banner |
| Privilege: credential gains rights | Re-run verification on every scheduled drift check and at every connector start | `WRITE_CAPABLE` blocks the connector immediately unless an acknowledgement covers exactly that privilege set |
| Semantic: same field, changed meaning | Not reliably detectable; partially by distribution shift | Relies on change notification from data owners (firm's responsibility) |

Drift never changes the active mapping. It opens a re-discovery proposal that goes through the same review and
approval. Alerts go to the connector administrator and model owner inside the platform and, optionally, to the
firm's monitoring stack via OpenTelemetry metrics; the platform does not raise tickets in external systems.

## 13. Edge cases

1. **Huge indexes and tables.** Metadata-only volume estimates; time-bounded strata (most recent 7 days, a mid-
   period week, an old week) rather than global sampling; partition pruning mandatory; search stores sampled with a
   filtered query plus `terminate_after` per shard and a sampler aggregation, never deep pagination. `TABLESAMPLE
   SYSTEM` is preferred to `BERNOULLI` on very large tables because it reads fewer pages, at the cost of clustering
   bias, which the multi-strata design offsets
   ([PostgreSQL SELECT, TABLESAMPLE](https://www.postgresql.org/docs/current/sql-select.html)).
2. **Nested and denormalised documents.** Paths flattened to dotted names with array markers (`parties[].role`);
   `nested` vs plain object arrays recorded because it changes what can be queried correctly; role-discriminated
   arrays (originator/beneficiary in one array) mapped with a filter transform; embedded entities split into several
   canonical entities from one source object.
3. **Multi-index patterns.** Field capabilities across the pattern reveal type conflicts (keyword in one index, text
   or long in another); conflicts are reported and the mapping carries per-index-generation rules or a cast.
4. **Aliases and time-based rollover.** Aliases resolved to backing indices at discovery time; the config stores the
   alias or pattern, never concrete index names; data streams and rollover generations are profiled per era because
   mappings often change at rollover; filtered aliases recorded as an implicit scope restriction.
5. **Field-level security and masking.** A masked or hidden field looks like nulls, hashes or absence. Discovery
   records the security posture where visible, flags fields with implausible uniform hashes or 100% nulls as
   "possibly masked", and the coverage report distinguishes "absent in source" from "not visible to this credential".
6. **Missing permissions.** Partial visibility is a normal outcome. Unreadable objects are listed with
   the privilege needed and the indicators that depend on them. Catalogue views themselves may be restricted; the
   wizard then accepts an administrator-supplied DDL or mapping export (SD-22).
7. **Unknown enumerations.** Section 7.3. Unresolved codes stay explicit open items with row share.
8. **Multiple currencies.** Per-row currency detection; minor-unit handling by ISO 4217 exponent, with explicit
   checks for zero- and three-decimal currencies; base-currency-equivalent columns identified as derived and not
   confused with the transaction amount; FX conversion needs an approved rates source, otherwise cross-currency
   aggregates are marked degraded.
9. **Timezones.** Offset-less timestamps are the common case. Evidence: hour-of-day histogram, daylight-saving
   discontinuities, midnight clustering (date-only data stored as timestamps), comparison between event and load
   timestamps. The proposal always states its assumption; this is a critical-set field requiring explicit approval.
   Mixed-timezone sources (per-branch local time) need a companion location field or are marked degraded for
   velocity indicators.
10. **Multi-source entity linking.** The same customer or account appears in several sources under different keys.
    Discovery proposes cross-source link keys using identifier-format agreement and sketch-based containment across
    sources, with a strict order of preference: (a) keys from an entity-resolution platform if connected,
    (b) shared strong identifiers (account number, LEI, internal customer id), (c) nothing. Fuzzy name-based linking
    is **not** done during discovery; it is an investigation-time, evidence-cited operation. Link proposals are
    reviewed like mappings.
11. **Very wide tables** (hundreds of columns): profile all, send to the LLM in entity-scoped batches with the
    shortlists, to stay inside context limits and keep proposals independent.
12. **Views, synonyms and security-definer functions**: views are profiled as objects but flagged, since cost is
    unpredictable; the planner requires a lower sample and tighter timeout.
13. **Soft deletes and versions (slowly changing dimensions)**: validity-interval columns and "current" flags
    detected, so that party data is read as-of the event date where possible.
14. **APIs without bulk listing**: when a TM or case-manager API only supports get-by-id, profiling uses a bounded
    list of ids from another connected source or an export file; coverage is reported as partial.
15. **Empty or test environments**: detected by volume and synthetic-looking value patterns; the run completes but
    readiness is withheld with the reason stated.

## 14. UI

Design intent: a dense, keyboard-first wizard that always shows what the system is doing to the source and what the model has been allowed to see.

### 14.1 Demo flow: connect, scope, discover, review, activate, first shadow triage

```
 [1 Connect] ──> [2 Scope] ──> [3 Discover] ──> [4 Review] ──> [5 Activate] ──> [6 Shadow triage]
```

**Step 1 - Connect**

```
+--------------------------------------------------------------------------------------------+
| New data source                                                         Step 1 of 6        |
|--------------------------------------------------------------------------------------------|
| Class      [ Search-index store  v ]      Name [ payments-index            ]               |
| Endpoint   [ config://sources/payments-index/endpoint ]                                    |
| Credential [ openbao://kv/connectors/payments-index#api_key ]   (reference only; no secret |
|                                                                   is ever typed here)      |
| Target     (o) Replica / snapshot   ( ) Production primary (needs owner approval)          |
|--------------------------------------------------------------------------------------------|
| READ-ONLY VERIFICATION                                                    [ Run check ]    |
|  [x] Identity resolved: svc-discovery, roles: readall_payments                             |
|  [!] Role definitions not readable with this credential  ->  INCONCLUSIVE                  |
|      Upload role export for parsing, and record owner attestation:   [ Upload ] [ Attest ] |
|  [ ] No write, admin or scripting privileges (pending)                                     |
|                                                                                            |
|  If a write privilege is found this source is BLOCKED until an administrator acknowledges  |
|--------------------------------------------------------------------------------------------|
|                                                         [ Cancel ]   [ Next: Scope ] (off) |
+--------------------------------------------------------------------------------------------+
```

A `WRITE_CAPABLE` result replaces the panel with a full-width red block listing each offending privilege and a
copyable role script. Only an administrator sees an acknowledge button, which asks for a reason and an expiry; after
it is used the red block shrinks to a persistent strip, "account has write access, acknowledged by X on date".

**Step 2 - Scope**: tree of visible schemas/tables or index patterns with metadata-only row counts and sizes;
unreadable objects greyed with the missing privilege; time-window and sampling budget sliders showing predicted
queries, rows and duration; quiet-hours option; "confirm scope" records the approver.

**Step 3 - Discover** (live, streamed over SSE):

```
+--------------------------------------------------------------------------------------------+
| Discovering payments-index                                   Run DR-2027-0001   [ Pause ]  |
| Budget: queries 143/500 | rows 1.2M/5M | 11m/60m | source p95 180 ms (baseline 170)        |
|--------------------------------------------------------------------------------------------|
| verify  scope  introspect  volume  plan  PROFILE >  pii  keys  codes  gate  map  validate  |
|--------------------------------------------------------------------------------------------|
| Query log (every request sent to the source)                         | What the model sees |
| 09:21:04 _field_caps payments-*                      12 ms    -      | Schema, statistics, |
| 09:21:05 _search size=1000 terminate_after=5000 ...  140 ms   0.9 MB | masked shapes only. |
| 09:21:07 agg terms(ccy) cardinality(txn_ref)         96 ms    3 KB   | [ Preview payload ] |
+--------------------------------------------------------------------------------------------+
```

The "preview payload" button shows the exact safe profile that will be sent to the LLM, before it is sent when the
policy is set to "confirm".

**Step 4 - Mapping review** (the core screen)

```
+----------------------------------------------------------------------------------------------------------+
| Mapping review: payments-* -> Transaction        v0.1.0-draft   42 fields: 25 high | 11 medium | 6 low   |
| Filter [ needs review v ]  [ critical set ]  [ PII ]  [ unmapped ]              J/K move  A accept  E edit|
|----------------------------------------------------------------------------------------------------------|
| SOURCE FIELD          | PROFILE                         | PROPOSED CANONICAL        | CONF  | STATUS     |
|-----------------------+---------------------------------+---------------------------+-------+------------|
| txn_ref   keyword     | null 0%  distinct ~all  AAA9{12}| transaction.id            | 0.97  | accepted   |
|>amt_minor long  [CRIT]| null 0%  p50 12,300  int only   | transaction.amount        | 0.81  | PENDING    |
| ccy       keyword     | 37 values  ISO-4217 100%        | transaction.currency      | 0.99  | accepted   |
| dc_ind    keyword     | D 61%  C 38.6%  R 0.4%          | transaction.direction     | 0.58  | PENDING    |
| bene_name text   [PII]| null 2%  mask "Aaaaa Aaaaaaa"   | counterparty.name         | 0.93  | accepted   |
| booking_ts date [CRIT]| 2019-01-02..2027-01-11 no offset| transaction.booked_at     | 0.74  | PENDING    |
|----------------------------------------------------------------------------------------------------------|
| DETAIL: amt_minor -> transaction.amount                                                                   |
|  Transform  decimal(amt_minor) / pow(10, currency_minor_units(ccy))               [ Edit expression ]     |
|  Evidence   PF-0020 integer-only values | PF-0022 JPY rows have no /100 pattern | VT-0031 tests 5/5 pass  |
|  Alternatives  transaction.amount (as major units) 0.14 | transaction.fee 0.03                            |
|  Samples (masked)  12300 -> 123.00 GBP | 500000 -> 5,000.00 EUR | 9000 -> 9,000 JPY   [ View raw: locked ]|
|  Used by   12 indicators (structuring, rapid in-out, round amounts ...)                                   |
|  [ Accept ]  [ Edit ]  [ Reject ]  [ Mark unmapped ]  [ Ask data owner (note) ]                           |
+----------------------------------------------------------------------------------------------------------+
```

Behaviour: confidence is shown as number plus band plus icon (never colour alone); critical-set and PII fields are
badged and excluded from bulk accept; every edit re-runs verification tests inline; a diff view compares any two
mapping versions field by field; open items collect in a side list that travels with the version; "view raw"
requires the permission and is logged. Tabs on the same screen: Entities, Relationships, Code lists, Data quality,
Coverage, Audit.

**Step 5 - Activate**: summary of readiness gates (pass/fail with reasons), the coverage matrix, open items that
are being accepted as limitations, the diff from the previous version, and a second-person approval control. The
approver cannot be the reviewer.

**Step 6 - First shadow-mode triage**: the platform picks a small set of recent alerts (if an alert source is
connected) or runs one supported hunting indicator, in shadow mode: outputs are stored for evaluation and not shown
to analysts. The administrator sees an evidence-linked result and a "capability banner" stating what this
configuration cannot assess. This closes the loop from "connected" to "demonstrably working" in one sitting, on the
synthetic stack in under 15 minutes (target).

### 14.2 Accessibility and keyboard

Full keyboard operation of the review grid (roving focus, shortcuts listed in the header), screen-reader labels for
confidence and status, no information by colour alone, focus management across the wizard steps, live-region
announcements for long-running steps. Targets WCAG 2.2 AA as specified in ui-ux.md.

## 15. Governance

### 15.1 Why discovery is in the model boundary (Judgement)

Under supervisory model-risk guidance, input data and implementation are part of what must be validated. The US
guidance SR 11-7 treated data and assumptions as model components and expected rigorous assessment of data quality and
relevance ([SR 11-7](https://www.federalreserve.gov/supervisionreg/srletters/sr1107.htm)). SR 11-7 was superseded on
17 April 2026 by SR 26-2 / OCC Bulletin 2026-13, which places generative and agentic AI outside its scope; the
data-quality expectation is still the right standard to design to (see [regulatory-map.md](regulatory-map.md)). The PRA's SS1/23 sets
expectations for model development, implementation and use, including data quality and independent validation
([SS1/23](https://www.bankofengland.co.uk/prudential-regulation/publication/2023/may/model-risk-management-principles-for-banks-ss)).
Current status and any revisions of these texts are tracked in [regulatory-map.md](regulatory-map.md); mapping to
specific paragraphs needs professional review. A wrong mapping is an implementation error in exactly this sense. So
each approved mapping version, connector config, code list and the discovery run that produced it are **versioned
model inputs** recorded in the model inventory entry, and pinned in every recommendation.

### 15.2 Lineage and BCBS 239

BCBS 239 expects banks to be able to demonstrate accuracy, integrity, completeness, timeliness and adaptability of
risk data, supported by documented data architecture and lineage
([BCBS 239](https://www.bis.org/publ/bcbs239.pdf)). Whether a given firm treats financial-crime investigation data
as in scope of its BCBS 239 programme is the firm's determination; the product supplies the artefacts either way:

| Expectation | Artefact from discovery |
|---|---|
| Documented lineage from source to use | Field-level lineage: source object.field -> transform -> canonical attribute -> indicators -> evidence items -> recommendation. Emitted as OpenLineage-compatible facets (optional export). |
| Accuracy and integrity | Verification tests per mapping; DQ report; reconciliation counts (rows read vs source metadata) |
| Completeness | Coverage report; "not visible to this credential" vs "absent" distinction; open-items list |
| Timeliness | Freshness checks and "data as of" surfaced to users |
| Adaptability | Drift detection and governed re-discovery |
| Single data dictionary | Generated dictionary, versioned with the mapping |

### 15.3 Validation evidence pack (discovery section)

1. Discovery method description and limitations (this document, as adopted).
2. Read-only verification record and attestation for each source.
3. Discovery audit bundle (queries, budgets, timings).
4. Mapping with per-field evidence, reviewer and approver identity and timestamps.
5. Mapping-accuracy evaluation results for the pinned model/prompt (section 16).
6. DQ report and firm-agreed tolerances; coverage report and resulting documented limitations.
7. Privacy record: classification decisions, model tier used, leak-scanner results.
8. Independent re-performance: the validator re-runs verification tests on a fresh sample and, for the critical
   set, performs a manual trace of N records from source to canonical form (suggested N = 25 per entity).

### 15.4 Change control and segregation of duties

| Change | Proposer | Reviewer | Approver | Re-validation trigger |
|---|---|---|---|---|
| New source / new mapping | Connector admin | Data steward | Data owner or model owner delegate | Full discovery pack; shadow-mode period |
| Critical-set mapping change | Data steward | Second steward | Model owner; validator notified | Golden-set regression on affected indicators |
| Code-list addition | Data steward | - | Data steward (second person) | Indicator unit tests |
| Discovery prompt/model change | Engineering | Validator | Model owner | Mapping-accuracy suite gate |
| Limit/budget increase, production-primary target | Connector admin | Source owner | Source owner | None (operational), logged |
| Policy change allowing a non-T0 model for discovery | Security | DPO/privacy | CISO delegate | Leak-test suite |

No single person can both author and activate. The LLM is never an approver. All of this is the tool's own
configuration store; none of it is workflow in a source system.

### 15.5 KPIs and KRIs

Mapping proposal precision@1 on the evaluation suite; reviewer override rate by confidence band (rising override
rate in the High band is a KRI for calibration decay); share of fields unresolved at activation; time from connect
to approved mapping; drift alerts per source per month; time to resolve drift; number of blocked `WRITE_CAPABLE`
connections (expected > 0; zero for a long time suggests the check is not being exercised); source-load incidents
(target zero); privacy-gate blocks (each investigated).

### 15.6 Remaining with the deploying firm

Issuing genuinely read-only credentials and attesting where inspection is inconclusive; approving scope and load on
production systems; deciding DQ tolerances; notifying the platform owners of semantic changes in sources; deciding
whether schema/statistical metadata may go to a non-local model; lawful-basis and DPIA coverage for profiling
personal data during onboarding (needs professional review).

## 16. Evaluating mapping accuracy on synthetic datasets

**Corpus.** The synthetic data generator (see synthetic-data-and-evals.md) emits the canonical dataset, from which a
*schema perturbation engine* derives many physical variants with known ground-truth mappings:

- naming styles (snake, camel, abbreviated, legacy 8-character, non-English field names, prefixed column families);
- structural variants (normalised relational, wide denormalised, nested documents with role arrays, multi-index
  with rollover and type conflicts, API-shaped resources);
- semantic traps (amounts in minor units, signed vs flagged direction, local-time timestamps, date-only as
  timestamp, base-currency-equivalent next to transaction amount, value date vs booking date, two customer
  identifiers, free-text fields that contain identifiers);
- noise (nulls, sentinel values, unmapped codes, masked fields, dropped columns, distractor columns);
- code-list variants (numeric codes, mnemonic codes, mixed, undocumented).

Target: at least 200 variant schemas across the ten connector classes, split into development and a held-out set
that is never used for prompt development, plus public schema-matching benchmarks as an external sanity check where
their licences permit (section 17.3).

**Metrics.**

| Metric | Definition | MVP gate (proposed) | v1 gate (proposed) |
|---|---|---|---|
| Entity-type accuracy | Correct canonical entity per object | >= 0.95 | >= 0.98 |
| Mapping precision@1 (all fields) | Top proposal correct | >= 0.85 | >= 0.90 |
| Mapping recall | Share of ground-truth mappings proposed (any band) | >= 0.85 | >= 0.92 |
| Critical-set precision@1 | As above, critical fields only | >= 0.95 | >= 0.97 |
| Transform correctness | Proposed transform yields ground-truth values on test rows | >= 0.90 | >= 0.95 |
| **High-band error rate** | Wrong mappings among those shown as High confidence | <= 2% | <= 1% |
| Calibration (ECE) | Expected calibration error of displayed confidence | <= 0.08 | <= 0.05 |
| Abstention quality | Share of truly unmappable fields left unmapped | >= 0.90 | >= 0.95 |
| PII classification recall | Personal-data fields detected (deterministic + LLM) | >= 0.98 | >= 0.99 |
| Leak tests | Seeded canary values reaching any LLM payload | 0 | 0 |
| Read-only conformance | Write-capable fixtures correctly refused; statements outside allow-list sent | 100% / 0 | 100% / 0 |
| Human effort | Median reviewer minutes per 100 fields (usability study) | report | <= 30 |

The gates are the author's proposals to be confirmed after the Phase 0 spike; the two zero-tolerance rows are not
negotiable. The **High-band error rate** matters most for automation bias: reviewers will skim High-band rows, so
that band must be nearly always right, and seeded-error audits (deliberately wrong proposals inserted into review
sessions in test environments) measure whether reviewers actually catch errors.

**Per-model admission.** The suite runs for every model proposed for discovery, including local models. A model
that fails is not offered in the discovery model selector. Results are stored with the model pin and included in the
validation pack. Regression runs in CI on every change to discovery prompts, the canonical model or the candidate
generator.

## 17. Tools to lean on

### 17.1 Decision table (licences verified 2026-12-06 from repository LICENSE files and PyPI metadata)

| Tool | Licence (verified) | Status | Decision | Use |
|---|---|---|---|---|
| [sqlglot](https://github.com/tobymao/sqlglot) | MIT (PyPI 30.38.0) | Very active | **Adopt, bundle** | SQL parsing, dialect transpile, read-only validation, scope resolution |
| [DuckDB](https://github.com/duckdb/duckdb) incl. `SUMMARIZE` | MIT (LICENSE file; PyPI 2.0.1) | Very active | **Adopt, bundle** | Profiling engine over samples |
| [Microsoft Presidio](https://github.com/microsoft/presidio) | MIT (PyPI presidio-analyzer 2.2.366) | Active | **Adopt, bundle** | Deterministic + NER PII detection on samples, in-perimeter |
| [Valentine](https://github.com/delftdata/valentine) | Apache-2.0 (PyPI 1.1.1, released 2026-11) | Maintained, academic | **Adopt as optional library / learn from** | Classical matchers (Coma, Cupid, distribution-based, Jaccard) as non-LLM baseline and candidate generator. Check transitive dependencies before bundling `[UNVERIFIED]`. |
| [OpenLineage](https://github.com/OpenLineage/OpenLineage) (spec + Python client) | Apache-2.0 (PyPI 1.55.0) | Active, LF AI & Data | **Adopt the spec; client optional** | Lineage export format; import of existing lineage |
| [Marquez](https://github.com/MarquezProject/marquez) | Apache-2.0 | Active reference implementation | Optional external | Only if the firm wants a lineage UI; not bundled |
| [Great Expectations (GX Core)](https://github.com/great-expectations/great_expectations) | Apache-2.0 (PyPI 1.25.0) | Active | **Do not bundle; interoperate** | Heavy dependency tree for what we need. Offer export of approved checks as GX suites for firms that use it. |
| [Soda Core](https://github.com/sodadata/soda-core) | **Elastic License 2.0** (LICENSE file; PyPI 4.33.0 metadata "Proprietary"); vendor confirms the move from Apache-2.0 ([Soda blog](https://soda.io/blog/soda-core-license-update-moving-to-elastic-license)) | Active | **Avoid bundling** | ELv2 is outside the permissive-only rule. Firms may run it themselves. |
| [ydata-profiling](https://github.com/ydataai/ydata-profiling) | MIT (PyPI 4.18.4, last release 2026-04) | Maintained, slower | **Learn from; do not bundle** | Pandas-centric, heavy, HTML reports embed sample values (privacy risk). Our profile set is narrower and DuckDB-native. |
| [whylogs](https://github.com/whylabs/whylogs) | Apache-2.0 (PyPI 1.6.4) | **Stale: last release 2024-12**; vendor ceased commercial operations and open-sourced its platform in 2025 ([whylabs.ai](https://whylabs.ai)) | **Avoid as dependency; borrow the idea** | Mergeable sketch profiles for drift are the right concept; implement with DuckDB/Apache DataSketches-style sketches |
| [Capital One DataProfiler](https://github.com/capitalone/DataProfiler) | Apache-2.0 | `[UNVERIFIED]` current activity | Learn from | Sensitive-data labelling approach |
| [OpenMetadata](https://github.com/open-metadata/OpenMetadata) | **Split**: repository root Apache-2.0, but the PyPI `openmetadata-ingestion` package (2.x, released 2026-12) declares the **Collate Community License 1.0**, which excludes offering competing hosted services | Very active | **Integrate via connector only; never bundle or import** | Knowledge/metadata source: read existing descriptions, glossary, lineage through its API |
| [DataHub](https://github.com/datahub-project/datahub) | Apache-2.0 (PyPI `acryl-datahub` 1.9.0.3) | Very active | **Integrate via connector; client optional** | Same as above. Heavy platform; not embedded. |
| [Amundsen](https://github.com/amundsen-io/amundsen) | Apache-2.0 | **Effectively dormant** (last `amundsen-databuilder` release 2024-08) | Avoid | Import of exports only if a firm still runs it |
| [dbt Core](https://github.com/dbt-labs/dbt-core) | Apache-2.0 (PyPI 1.12.8); the vendor states the open-source distribution in the dbt-core repository remains Apache-2.0 while the full "dbt v2" product is under a proprietary agreement ([dbt licensing FAQ](https://www.getdbt.com/licenses-faq)) | Active, licensing in flux | **Do not depend on; import its artefacts** | Read `manifest.json`/`catalog.json` as metadata (column descriptions, tests, lineage). Artefact formats are just JSON. |

Licence detail and the wider audit are in [licence-analysis.md](licence-analysis.md). GitHub API metadata was
rate-limited during verification, so star counts and archive flags are not quoted; licence statements above rest on
LICENSE file contents and PyPI metadata fetched today.

### 17.2 Build decisions (Judgement)

Build in-house, small and focused: the profiler set (on DuckDB), read-only verification per source type, the query
gate, sketch-based key/relationship inference, the schema perturbation engine, the coverage engine and the review
UI. None of the catalogue platforms solve the canonical-model mapping problem for this domain, and embedding a
catalogue would add a second system of record. They are valuable as *inputs*: if a firm already curates field
descriptions, glossary terms or lineage, importing them (SD-22) raises mapping accuracy more than any model change.

### 17.3 Schema-matching research: what it tells us

Facts (all from preprints or papers; numbers are self-reported, use different benchmarks and metrics, and cannot be
ranked against each other):

- **Valentine** (ICDE 2021) established an open experiment suite and showed that classical matchers are brittle
  across scenario types ([paper](https://arxiv.org/abs/2010.07386)).
- **Matchmaker** frames matching as candidate generation, refinement and confidence scoring with self-improving LLM
  programs, evaluated by accuracy@k on healthcare schemas ([arXiv 2410.24105](https://arxiv.org/pdf/2410.24105)).
- **Magneto** combines a small language model for cheap candidate retrieval with an LLM reranker and reports better
  accuracy at lower cost on a hard biomedical benchmark ([arXiv 2412.08194](https://arxiv.org/html/2412.08194.pdf)).
- **Schemora** reports HitRate@3 of about 73% and HitRate@5 of about 80% on its benchmark, ahead of the baselines it
  compares ([arXiv 2507.14376](https://www.alphaxiv.org/abs/2507.14376)). Even the best systems are far from
  perfect at top-1.
- **ConStruM** reports large gains when structured context about the schema is supplied
  ([arXiv 2601.20482](https://arxiv.org/pdf/2601.20482)); a 2026 preprint on constraint-guided enterprise mapping
  points the same way ([arXiv 2608.24218](https://arxiv.org/pdf/2608.24218)).

What we take from it (Judgement): (1) retrieve-then-rerank is the right architecture and keeps token cost and data
exposure low; (2) context (descriptions, constraints, profiles) matters more than model size, which supports the
metadata-import feature and makes a local model plausible; (3) top-1 accuracy is not good enough to skip review;
(4) most benchmarks are healthcare or open-data schemas, so our own financial-crime schema corpus is necessary;
(5) none of this literature addresses transforms (units, signs, timezones), which is where the costly errors are, so
deterministic verification is our addition.

## 18. Roadmap slice and acceptance criteria

| Phase | Delivers | Acceptance criteria |
|---|---|---|
| **Phase 0 (spike, weeks 1-6)** | Schema perturbation engine v0 (30 variants, 2 connector classes); PostgreSQL and search-index read-only verification prototypes; profiler on DuckDB; mapping proposal experiment with one cloud and one local model; SD-21 harness | Baseline numbers for all section 16 metrics; decision record on local-model viability; verification correctly refuses 100% of write-capable fixtures; gates in section 16 confirmed or revised |
| **MVP** | SD-01..07, SD-08 (single source), SD-10..18, SD-24 for SQL (PostgreSQL first), search-index and file-drop classes; wizard steps 1-5; audit bundle | A user with no engineering help takes the synthetic stack from connect to approved mapping in <= 60 minutes; MVP gates met on held-out set; zero leak-test failures; zero statements outside allow-list in conformance suite; source-load test shows p95 latency impact < 5% on the reference instance; four-eyes enforced |
| **Beta** | SD-09, SD-08 cross-source, SD-15 full coverage engine, SD-19 drift, SD-20 readiness gate and step 6 shadow triage, SD-22 metadata import (DDL, JSON Schema, OpenAPI, dbt artefacts, catalogue exports, OpenLineage); TM-alert-feed, case-manager and warehouse classes; attestation flow | Drift detection catches 100% of seeded structural drifts and >= 90% of seeded code-list drifts within one cycle; privilege re-check suspends a connector whose fixture role gains write rights; two design-partner environments onboarded with reviewer override rate reported by band; validator sign-off on the discovery section of the pack |
| **v1** | SD-23 multi-source linking proposals; remaining connector classes; v1 gates; calibration monitoring in governance dashboards; OpenLineage export; accessibility audit passed | v1 gates met for at least one local and one cloud model; usability study median <= 30 reviewer minutes per 100 fields with seeded-error catch rate >= 90%; independent penetration test of discovery path with no high findings open |

Team needed for this slice (part of the overall team): one backend engineer (connectors/profilers), one
ML/evaluation engineer, half a front-end engineer, part-time data-governance SME and security reviewer.

## 19. Risks, open questions and challenges to the baseline

| # | Risk | Mitigation |
|---|---|---|
| R1 | Reviewers rubber-stamp proposals (automation bias) | No bulk accept on critical/PII fields; High-band error gate; seeded-error audits; override-rate KRI; four-eyes |
| R2 | Verification is inconclusive on many real sources, so attestation becomes the norm | Role-export parsers for common formats; conformance tests; egress allow-list as compensating control; make the generated least-privilege role the path of least resistance |
| R3 | Discovery load affects a production system | Replica preference, budgets, circuit breaker, quiet hours, owner approval for primaries, audit of every query |
| R4 | A local model is not good enough for mapping | Measure in Phase 0; deterministic candidates + manual review as fallback; metadata import to lift accuracy |
| R5 | Sample-based inference is wrong for rare cases (rare codes, old eras) | Multi-strata sampling; state sample basis on every statistic; drift monitoring; validator re-performance |
| R6 | Statistics or field names leak confidential information | T0 default; rounding and suppression; sensitive-terms tokenisation; payload preview; leak scanner |
| R7 | Side-effecting read endpoints in third-party APIs | Per-connector documentation and tests; named POST allow-list; vendor confirmation (kept in private notes) |
| R8 | Semantic drift goes unnoticed | Distribution monitoring catches some; firm's change-notification duty stated explicitly |

Open questions for the product owner: (1) `WRITE_CAPABLE` override: decided, an admin acknowledgement with reason and expiry (ADR 0006);
(2) confirm T0-only as the shipped default for discovery, with firms opting in to other tiers by policy
(recommended: yes); (3) whether temp-table privilege should block or only warn (recommended: block);
(4) who may hold the mapping-approver role in small firms where four-eyes is hard (recommended: keep four-eyes,
allow the MLRO delegate).

**Challenge to baseline decision.** None against the shared brief. One refinement worth reconciling: the brief lists
`traverse` among the read verbs; discovery does not use it, and this document recommends that discovery credentials
be distinct from, and narrower than, run-time credentials.

## 20. Sources

- PostgreSQL documentation: [access privilege inquiry functions](https://www.postgresql.org/docs/current/functions-info.html), [predefined roles](https://www.postgresql.org/docs/current/predefined-roles.html), [client connection defaults](https://www.postgresql.org/docs/current/runtime-config-client.html), [SET TRANSACTION](https://www.postgresql.org/docs/current/sql-set-transaction.html), [SELECT/TABLESAMPLE](https://www.postgresql.org/docs/current/sql-select.html), [hot standby](https://www.postgresql.org/docs/current/hot-standby.html)
- [SQL Server sys.fn_my_permissions](https://learn.microsoft.com/en-us/sql/relational-databases/system-functions/sys-fn-my-permissions-transact-sql); [Oracle SESSION_PRIVS](https://docs.oracle.com/en/database/oracle/oracle-database/19/refrn/SESSION_PRIVS.html); [MySQL SHOW GRANTS](https://dev.mysql.com/doc/refman/8.4/en/show-grants.html); [Snowflake SHOW GRANTS](https://docs.snowflake.com/en/sql-reference/sql/show-grants); [BigQuery tables.testIamPermissions](https://cloud.google.com/bigquery/docs/reference/rest/v2/tables/testIamPermissions)
- [OpenSearch security permissions](https://docs.opensearch.org/latest/security/access-control/permissions/); [OpenSearch security API](https://docs.opensearch.org/latest/security/access-control/api/); [OpenSearch cardinality aggregation](https://docs.opensearch.org/latest/aggregations/metric/cardinality/); [Elasticsearch has-privileges API](https://www.elastic.co/docs/api/doc/elasticsearch/operation/operation-security-has-privileges)
- [RFC 7662 OAuth 2.0 Token Introspection](https://www.rfc-editor.org/rfc/rfc7662); [OpenAPI Specification](https://spec.openapis.org/oas/latest.html)
- [DuckDB SUMMARIZE](https://duckdb.org/docs/stable/guides/meta/summarize); [DuckDB samples](https://duckdb.org/docs/stable/sql/samples); [sqlglot](https://github.com/tobymao/sqlglot); [Microsoft Presidio](https://github.com/microsoft/presidio)
- Tool licences and status: repositories linked in section 17.1; [Soda Core licence update](https://soda.io/blog/soda-core-license-update-moving-to-elastic-license); [dbt licensing FAQ](https://www.getdbt.com/licenses-faq); [dbt Fusion licence post](https://www.getdbt.com/blog/new-code-new-license-understanding-the-new-license-for-the-dbt-fusion-engine); [WhyLabs](https://whylabs.ai); PyPI metadata for each package (fetched 2026-12-06)
- Schema matching: [Valentine](https://arxiv.org/abs/2010.07386); [Matchmaker](https://arxiv.org/pdf/2410.24105); [Magneto](https://arxiv.org/html/2412.08194.pdf); [Schemora](https://www.alphaxiv.org/abs/2507.14376); [ConStruM](https://arxiv.org/pdf/2601.20482); [Constraint-guided enterprise data mapping](https://arxiv.org/pdf/2608.24218)
- Governance: [BCBS 239](https://www.bis.org/publ/bcbs239.pdf); [PRA SS1/23](https://www.bankofengland.co.uk/prudential-regulation/publication/2023/may/model-risk-management-principles-for-banks-ss); [SR 11-7](https://www.federalreserve.gov/supervisionreg/srletters/sr1107.htm)

Not verified today and marked in the text: an OpenSearch equivalent of the has-privileges API; exact behaviour of
each privilege-inspection query per engine version; Valentine's transitive dependency licences; current activity of
Capital One DataProfiler; the Valentine arXiv identifier and vendor documentation deep links were cited from prior
knowledge and should be link-checked before publication.
