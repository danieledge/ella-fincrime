# Security, Secrets, Access Control and Confidentiality

Status: plan / design baseline, 2026-12-06. Nothing described here is built yet.
Audience: CISO and security architecture, head of financial crime / MLRO, data protection officer, model-risk validator, senior engineers.

Conventions used in this document:

- **Fact** = a statement backed by the linked source, checked on 2026-12-06.
- **Judgement** = the lead architect's recommendation or opinion.
- `[UNVERIFIED]` = could not be confirmed against a primary source in this research pass.
- **Needs professional review** = a legal or regulatory point that the deploying firm's counsel, MLRO and DPO must confirm. Nothing here is legal advice.

Related documents (referenced, not duplicated): PII tokenisation, model tiers and prompt-injection defences are in [privacy-llm-boundary.md](privacy-llm-boundary.md); architectural enforcement of read-only access is in [plugin-framework.md](plugin-framework.md); the regulation-by-regulation mapping is in [regulatory-map.md](regulatory-map.md); supply-chain and CI detail is in [architecture.md](architecture.md).

## Table of contents

1. [Security objectives and principles](#1-security-objectives-and-principles)
2. [Trust zones and where secrets can exist](#2-trust-zones-and-where-secrets-can-exist)
3. [Secrets architecture](#3-secrets-architecture)
4. [Identity for connectors: service accounts versus delegated user access](#4-identity-for-connectors-service-accounts-versus-delegated-user-access)
5. [Service-to-service identity, mTLS and network controls](#5-service-to-service-identity-mtls-and-network-controls)
6. [Keeping credentials away from the LLM, prompts, traces, logs and the database](#6-keeping-credentials-away-from-the-llm-prompts-traces-logs-and-the-database)
7. [Encryption and key management](#7-encryption-and-key-management)
8. [Secret scanning and break-glass](#8-secret-scanning-and-break-glass)
9. [Authentication](#9-authentication)
10. [Authorisation: roles, attributes, need-to-know and ethical walls](#10-authorisation-roles-attributes-need-to-know-and-ethical-walls)
11. [Tipping-off and SAR-confidentiality safeguards](#11-tipping-off-and-sar-confidentiality-safeguards)
12. [Data residency and multi-tenancy](#12-data-residency-and-multi-tenancy)
13. [Tamper-evident audit log](#13-tamper-evident-audit-log)
14. [Retention, deletion and legal hold](#14-retention-deletion-and-legal-hold)
15. [Data subject rights and SAR confidentiality](#15-data-subject-rights-and-sar-confidentiality)
16. [Threat model](#16-threat-model)
17. [Control mapping: ISO/IEC 27001:2022, SOC 2, NIST CSF 2.0](#17-control-mapping-isoiec-270012022-soc-2-nist-csf-20)
18. [Secure SDLC, vulnerability management and penetration testing](#18-secure-sdlc-vulnerability-management-and-penetration-testing)
19. [Hardening baseline: containers and Kubernetes](#19-hardening-baseline-containers-and-kubernetes)
20. [Browser-side security](#20-browser-side-security)
21. [Incident response](#21-incident-response)
22. [What remains the deploying firm's responsibility](#22-what-remains-the-deploying-firms-responsibility)
23. [Open questions and items needing professional review](#23-open-questions-and-items-needing-professional-review)

---

## 1. Security objectives and principles

The platform concentrates read access to a firm's most sensitive data: transactions, KYC files, screening hits, alerts and, potentially, the existence of suspicious activity reports. It also places a language model, which can be manipulated by the content it reads, in the middle of that data. The security design therefore optimises for five objectives, in priority order:

1. **Never become a path to change anything in a source system.** (Owned by [plugin-framework.md](plugin-framework.md); this document supplies the credential and network half of that guarantee.)
2. **Never widen access.** A user must not see through the assistant anything they could not see in the source systems, and information barriers must hold.
3. **Never leak confidential material**: no credential reaches a model, a log or a browser; no SAR-related fact reaches a subject; no client-identifying data reaches a model tier that policy forbids.
4. **Always be able to prove what happened.** Every access, every model call and every recommendation is attributable to a person and a version set, in a log that an attacker with database access cannot quietly rewrite.
5. **Fail closed.** If the policy engine, the secret backend, the tokenisation gateway or the audit writer is unavailable, the affected operation stops; it does not proceed unguarded.

Design principles that follow:

- **References, not values.** Configuration and the database hold pointers to secrets; only the process that opens the connection ever holds the value, in memory, briefly.
- **The reasoning plane is not the access plane.** The agent runtime (LangGraph workers and the LLM adapters) has no network route and no credential to any source system. It can only ask the connector gateway to run a declared read verb.
- **Identity everywhere.** Every user, service, connector instance and model call has a verifiable identity; there are no shared static service passwords inside the platform.
- **Policy as code, separately owned.** Authorisation and data-egress decisions are made by a policy engine from versioned policies that security and compliance own. Application code does not hard-code them and the model never makes them.
- **Permissive, self-hostable building blocks only.** Every bundled security component is under a permissive licence (section 3.2 and section 10.6 record the checks).

---

## 2. Trust zones and where secrets can exist

```mermaid
flowchart LR
  subgraph Z0["Zone 0: Browser (untrusted device, authenticated user)"]
    UI[Investigation workbench SPA]
  end
  subgraph Z1["Zone 1: Edge"]
    GW[API gateway / BFF<br/>OIDC session, CSRF, rate limits]
  end
  subgraph Z2["Zone 2: Application plane"]
    API[Core API]
    PDP[Policy decision point]
    AUD[Audit writer]
    VAULTPII[PII vault / tokenisation gateway]
  end
  subgraph Z3["Zone 3: Reasoning plane (no source credentials, no source network route)"]
    AG[LangGraph workers]
    LLMA[LLM provider adapters]
  end
  subgraph Z4["Zone 4: Access plane"]
    CG[Connector gateway]
    C1[Connector A<br/>own pod, own identity]
    C2[Connector B]
    SB[Secret broker sidecar]
  end
  subgraph Z5["Zone 5: Platform state"]
    PG[(PostgreSQL)]
    OBJ[(Object store, WORM bucket for audit anchors)]
  end
  subgraph EXT["External to the platform"]
    IDP[Firm IdP]
    SM[Secret manager<br/>OpenBao / cloud SM]
    SRC[Source systems<br/>read-only accounts]
    LLM[Model endpoints<br/>local or cloud]
  end
  UI --> GW --> API
  API --> PDP
  API --> AUD
  API --> AG
  AG --> VAULTPII --> LLMA --> LLM
  AG --> CG --> C1 & C2
  C1 --> SB --> SM
  C1 --> SRC
  API --> PG
  AUD --> PG
  AUD --> OBJ
  GW --> IDP
```

Where a secret value is permitted to exist:

| Zone | May hold | Must never hold |
|---|---|---|
| 0 Browser | An opaque, HttpOnly session cookie. Rehydrated personal data the user is authorised to see. | Any source-system credential, any IdP token usable outside the BFF, any LLM API key. |
| 1 Edge | User session, IdP tokens (server side, encrypted). | Source credentials, LLM keys. |
| 2 Application plane | Secret **references**; short-lived internal tokens; data keys for the PII vault (unwrapped in memory). | Source-system passwords or API keys. |
| 3 Reasoning plane | The LLM provider credential for its configured tier, injected into the adapter process only (not into graph state). | Source-system credentials; token-to-identity mappings of the PII vault. |
| 4 Access plane | Source credentials, in memory, for the lifetime of a lease. | LLM keys; other connectors' credentials. |
| 5 Platform state | Ciphertext and references only. | Any plaintext secret. |

**Judgement:** separating zone 3 from zone 4 is the single most valuable structural control in this document. A fully compromised or fully prompt-injected agent can still only issue read verbs through the connector gateway under the invoking user's policy, and has nothing to exfiltrate credentials with or to.

---

## 3. Secrets architecture

### 3.1 Requirements

- No secret in source code, container images, Helm values, mapping files, connector manifests, the database, LangGraph checkpoints, traces or logs.
- Per-connector, per-tenant, read-only scoped credentials; short-lived or dynamic wherever the source system supports it.
- Rotation without redeploying and without an outage.
- The organisation chooses the secret backend; the platform does not ship or mandate one for production.
- Every secret fetch is attributable to a workload identity and audited on both sides (secret manager and platform).

### 3.2 Backends: current status and licences (verified 2026-12-06)

| Component | Role | Licence | Status / notes | Bundled? |
|---|---|---|---|---|
| OpenBao | Secret manager, dynamic credentials, transit encryption, PKI | **Fact:** MPL-2.0; latest release v2.7.3 (2026-11-19) per the [GitHub repository](https://github.com/openbao/openbao). Community fork of Vault [managed by the Linux Foundation](https://endoflife.date/openbao); releases are announced via the [OpenSSF blog](https://openssf.org/blog/2026/08/06/announcing-openbao-v2-6/). | The 2.7 line added horizontal read scalability on PostgreSQL storage, external HSM/KMS-backed keys and post-quantum cryptography support ([InfoQ, Nov 2026](https://infoq.com/news/2026/11/vault-fork-openbao-27)). | Optional compose profile for evaluation only; reached over the network, never linked. MPL-2.0 is acceptable as a separate service under baseline decision 14. |
| HashiCorp Vault | Same role | **Fact:** Business Source License 1.1 since [August 2023](https://infoq.com/news/2026/04/vault-2-0-ibm-identity/); the [current LICENSE file](https://github.com/hashicorp/vault/blob/main/LICENSE) names IBM as licensor. IBM [completed the HashiCorp acquisition on 27 February 2025](https://newsroom.ibm.com/2025-02-27-ibm-completes-acquisition-of-hashicorp,-creates-comprehensive,-end-to-end-hybrid-cloud-platform). Latest release v2.2.2 (2026-11-12). | The Additional Use Grant permits production use that is not a competing hosted or embedded offering. A firm using its own Vault as the backend is the firm's licensing matter. | **Never bundled or redistributed.** Supported as an external backend via its API (OpenBao and Vault remain largely API-compatible for KV, database and transit engines; treat divergence as a tested compatibility matrix, not an assumption). |
| AWS Secrets Manager / Azure Key Vault / Google Secret Manager | Managed secret stores | Commercial services | Use with cloud workload identity (no static cloud keys). | External. |
| External Secrets Operator (ESO) | Syncs external secrets into Kubernetes Secrets | **Fact:** Apache-2.0; Helm chart 2.15.0 (2026-11-10) per [GitHub](https://github.com/external-secrets/external-secrets). | The project paused releases in 2025 because of maintainer burnout and has since resumed with new maintainers ([The Stack](https://www.thestack.technology/crisis-wracked-eso-finds-cncf-home-lots-of-volunteers/), [Infisical note updated June 2026](https://infisical.com/blog/external-secrets-operator-paused.md)). The [CNCF page](https://www.cncf.io/projects/external-secrets/) lists Sandbox maturity; reports of a move to Incubation are `[UNVERIFIED]`. | Optional Helm dependency. |
| Secrets Store CSI Driver | Mounts secrets from external stores as in-memory volumes | **Fact:** Apache-2.0; v1.6.2 (2026-11-05) per [GitHub](https://github.com/kubernetes-sigs/secrets-store-csi-driver). | Kubernetes SIG project. Avoids creating a Kubernetes Secret object at all if sync is disabled. | Optional. |

**Judgement on ESO risk.** The 2025 pause is a governance warning for a component on the credential path. The platform must not depend on it: the native secret-broker path (3.4) is primary; ESO and the CSI driver are supported conveniences for firms that have already standardised on them.

**Recommendation.** Reference backend for documentation, tests and the Helm chart: **OpenBao** (permissive, self-hostable, air-gap friendly, dynamic database credentials). First-class adapters for the three cloud secret managers and for Vault's API. Plain environment-variable injection is allowed **only** in the Docker Compose evaluation stack with synthetic data, and the application refuses to start with an `env:` secret reference when `deployment.mode=production`.

### 3.3 The secret-reference model

Everything that needs a credential stores a **reference URI**, never a value. Illustrative forms (schema, not code):

```yaml
# connector instance configuration (stored in PostgreSQL, exportable as YAML)
connector: search-index-store
instance: txn-archive-eu
tenant: emea-retail
auth:
  mode: service_account            # or: delegated_user
  credential_ref: "bao://kv/fincrime/emea-retail/txn-archive-eu#api_key"
  # alternatives:
  #   "bao-db://database/creds/txn-archive-readonly"            (dynamic, leased)
  #   "awssm://eu-west-2/fincrime/emea-retail/txn-archive#password"
  #   "azkv://kv-fincrime-prod/txn-archive-ro"
  #   "gcpsm://projects/123/secrets/txn-archive-ro/versions/latest"
  #   "k8s://fincrime/txn-archive-ro#password"                    (ESO- or CSI-provisioned)
  #   "file:///var/run/secrets/fincrime/txn-archive/password"     (CSI mount)
  #   "env://TXN_ARCHIVE_PASSWORD"                                (evaluation mode only)
  tls:
    client_cert_ref: "bao-pki://pki_int/issue/connector-txn-archive"
    ca_bundle_ref: "k8s://fincrime/source-ca#ca.crt"
  max_lease_ttl: 1h
```

Rules enforced by schema validation and admission tests:

1. A field whose name or declared type is `secret` accepts only a reference URI matching an allow-listed scheme. A literal value fails validation; the configuration API returns an error that does not echo the submitted value.
2. References are scoped: the path must sit under the tenant and connector-instance prefix (`fincrime/<tenant>/<instance>/…`). The secret manager policy grants each connector workload identity read access to exactly its own prefix. A connector cannot name, and cannot read, another connector's secret.
3. References are not secrets, but they are treated as **internal-confidential** (they reveal system topology) and are visible only to the connector-admin and platform-admin roles.
4. A reference may pin a version; unpinned references follow the backend's current version to allow rotation.

### 3.4 Resolution: the secret broker

```mermaid
sequenceDiagram
  participant CA as Connector admin (UI)
  participant API as Core API
  participant PG as PostgreSQL
  participant CG as Connector gateway
  participant C as Connector process
  participant SB as Secret broker (sidecar, same pod)
  participant SM as Secret manager
  participant SRC as Source system
  CA->>API: Save instance config with credential_ref (no value)
  API->>PG: Store reference only
  CG->>C: gRPC read verb (mTLS, user context, policy decision id)
  C->>SB: resolve(ref) over Unix socket
  SB->>SM: Authenticate with workload identity (SPIFFE JWT-SVID / K8s SA token / cloud identity)
  SM-->>SB: Leased credential (TTL) + lease id
  SB-->>C: Credential in memory, never on disk
  C->>SRC: Read-only query over TLS/mTLS
  SRC-->>C: Rows
  C-->>CG: Result (data only, no credential material)
  Note over SB,SM: Broker renews or re-fetches before expiry and revokes the lease on shutdown
```

Properties:

- The **core API, the agent runtime and the database never see the value**. Only the connector pod does.
- The broker is a small, audited component shipped by the project (not written by connector authors). The connector SDK exposes credentials to connector code as an opaque handle that can be passed to the SDK's HTTP/SQL client factories; the raw string is not available through the public SDK surface. **Judgement:** this does not stop a malicious connector (it runs in the same pod), but it prevents accidental logging by well-meaning authors, and malicious connectors are handled by signing, review and egress control ([plugin-framework.md](plugin-framework.md)).
- Authentication to the secret manager uses the pod's workload identity (section 5). There is no "secret zero" in configuration.
- The broker caches in memory only, honours TTLs, zeroes buffers on release where the runtime allows, and exposes metrics (lease age, renewals, failures) without values.
- If the secret manager is unreachable and no valid lease is held, the connector reports `UNAVAILABLE`; the agent records the gap in the evidence ledger and the recommendation must surface "source unavailable" rather than silently reasoning without it.

### 3.5 Scoped, read-only, short-lived credentials

The read-only guarantee has to hold **at the source** as well as in the SDK. Onboarding a connector instance should start from a read-only grant; if the account turns out to be write-capable the connector shows a warning and stays blocked until an administrator acknowledges it with a reason and an expiry (ADR 0006), and the request layer (validators and egress guard) is then the primary control; the testing kit includes a "write probe" that attempts a harmless write in a pre-production environment and must be refused by the source.

| Source class | Preferred credential | Read-only scoping at source | Lifetime target |
|---|---|---|---|
| SQL / warehouse | Dynamic database credentials from the secret manager's database engine (role created on demand, dropped at lease end) | `SELECT`-only role on named schemas/views; `default_transaction_read_only` where supported; read replica where available | 1 hour lease, renewable to 8 hours |
| Search-index / document store | OAuth2 client-credentials or JWT on behalf of the user; otherwise a scoped API key | Role with read-only index privileges on named index patterns; field- and document-level security where available | Token 15 to 60 minutes; API key rotated every 30 days or less |
| TM alert feed, case manager (read), entity-resolution / graph platform | OAuth2 with a read scope, ideally delegated (section 4); otherwise a named read-only service account | Vendor "viewer"/"auditor" role; no workflow permissions; confirm API scopes exclude any mutating endpoint | Token lifetime per IdP; password rotated every 30 days if static |
| Screening / watchlist, adverse media | API key or OAuth2 | Query-only entitlement | Rotated every 90 days or less |
| Object/file drop | Cloud workload identity or pre-signed, prefix-scoped, read-only access | Bucket policy `GetObject`/`ListBucket` only on a prefix | Session credentials, 1 hour or less |

Where a source system can only issue a long-lived static secret, that fact is recorded as a **risk exception** on the connector instance (visible on the security dashboard), compensated by network allow-listing of the connector's egress identity and a shorter rotation interval.

### 3.6 Rotation

- **Dynamic credentials** need no rotation; they expire.
- **Static credentials** rotate in the secret manager (automated where the backend supports rotation functions). The broker observes version changes (watch or poll, default 60 seconds), fetches the new value, opens new connections with it and drains old ones. Dual-validity overlap is assumed (old and new both valid for a grace window) and documented as a requirement on the source-system owner.
- **Rotation health** is a monitored KRI: age of every static credential, last successful rotation, connectors holding leases older than policy.
- **Emergency revocation**: revoking at the secret manager (lease revoke or version disable) plus a platform "connector kill" that stops the pod and denies the instance at the gateway. Tested quarterly.
- LLM provider keys, the OIDC client secret (prefer `private_key_jwt` or workload identity federation so there is none), database passwords for the platform's own PostgreSQL (dynamic credentials or cloud IAM auth) and object-store credentials follow the same reference model.

---

## 4. Identity for connectors: service accounts versus delegated user access

This choice determines whether source-system entitlements and audit trails survive contact with the assistant.

| | Service account per connector instance | Delegated user access (on-behalf-of) |
|---|---|---|
| Source-side audit attribution | All reads appear as one technical user. Attribution exists only in the platform's audit log. | Reads appear under the analyst's own identity in the source system's audit trail. |
| Need-to-know / ethical walls | The service account typically sees more than any one analyst. The platform must re-implement entitlements (risk of widening access). | Enforced by the source system itself; the platform cannot exceed the user's rights. |
| Background and batch work (shadow mode, hunting, scheduled triage) | Works without a logged-in user. | Needs an offline grant or does not work; long-lived refresh tokens are themselves a risk. |
| Vendor support | Universal. | Varies widely; many TM and case platforms offer only API keys or basic auth. `[UNVERIFIED]` per product; see the private integration notes kept outside this repository. |
| Caching / evidence reuse | Simple. | Cached results are user-scoped; sharing evidence across users requires a policy check. |
| Blast radius of a stolen credential | Whole connector scope. | One user's scope, short-lived. |
| Operational complexity | Low. | Higher (token exchange, audience configuration, consent). |

**Recommendation (Judgement): delegated by default where the source supports it, with a constrained service-account fallback, and an explicit per-instance declaration of which is in use.**

1. **Interactive use, source supports OAuth2/OIDC:** the BFF holds the user's token; the connector gateway performs an **OAuth 2.0 Token Exchange** ([RFC 8693](https://www.rfc-editor.org/rfc/rfc8693)) to obtain a short-lived token whose audience is the specific source system and whose scope is read-only, with the user as `sub` and the connector workload as the `act` (actor) claim. The source system and its audit log see the real user and the fact that the assistant acted for them. **Fact:** standard token exchange became officially supported in Keycloak 26.2 ([Keycloak announcement](https://www.keycloak.org/2025/05/standard-token-exchange-kc-26-2)); note that the standard (V2) feature has scope limits compared with the deprecated legacy implementation ([Keycloak token-exchange docs](https://www.keycloak.org/26.7/securing-apps/token-exchange)), so each IdP and exchange topology must be tested. Microsoft Entra's on-behalf-of flow and equivalent features in other enterprise IdPs serve the same purpose.
2. **Interactive use, source supports only a technical account:** service account **plus entitlement mirroring**. Before any read, the gateway asks the policy engine whether this user may see this record class, using entitlements synchronised from the source system (groups, business unit, book, jurisdiction, case assignment) through a read verb. Default is deny when the entitlement cannot be resolved. The platform's audit log is then the only per-user attribution, which is one reason it must be tamper-evident (section 13). The connector passes the end-user identifier to the source as a correlation header or session tag wherever the source can record it.
3. **Background jobs (shadow-mode scoring, hunting, evaluation runs):** a dedicated service account, separate from the interactive one, scoped to the minimum population (for example, alerts in the shadow cohort). Outputs of background jobs inherit the classification of their inputs and are released to a user only after the per-user policy check in (2). **No long-lived user refresh tokens are stored for background work.**

Rules that apply in every mode:

- **Mirror, never widen.** Effective access is the intersection of (a) what the source system grants the identity used, (b) the user's mirrored source entitlements, (c) the platform's role and case-level policy. The platform can only narrow.
- Evidence items record `access_mode` (`delegated` or `service_account`), the principal used at the source, and the policy decision ID, so a reviewer can tell exactly on whose authority a record was read.
- Evidence cached in the per-investigation workspace is re-authorised on every read by a different user; delegated-mode evidence is not shared with another user unless that user independently passes the policy check.

---

## 5. Service-to-service identity, mTLS and network controls

### 5.1 Workload identity

Every platform workload gets a cryptographic identity at start, not a configured password.

- **Kubernetes (production):** SPIFFE identities issued by **SPIRE** (**Fact:** Apache-2.0, v1.16.0 released 2026-11-05, [GitHub](https://github.com/spiffe/spire)) or by a service mesh that issues SPIFFE-compatible certificates. Identity format: `spiffe://<trust-domain>/tenant/<tenant>/connector/<instance>`. Workloads authenticate to OpenBao/Vault via JWT-SVID or Kubernetes auth, and to cloud secret managers via cloud workload identity federation (IRSA / EKS Pod Identity, Azure Workload Identity, GKE Workload Identity).
- **Firms without SPIRE:** projected, audience-bound Kubernetes service-account tokens are an acceptable baseline; certificates for mTLS then come from **cert-manager** (**Fact:** Apache-2.0, v1.21.3, [GitHub](https://github.com/cert-manager/cert-manager)) with a private issuer or the secret manager's PKI engine.
- **Docker Compose (evaluation):** a bundled development CA and static service certificates generated at first start; clearly labelled as not for production.

**Judgement:** do not make SPIRE mandatory. It is the right answer for a large bank that already runs it; requiring it would be an adoption barrier for everyone else. The requirement is "per-workload X.509 identity with automated rotation at 24 hours or less", with SPIRE as the reference implementation.

### 5.2 mTLS

- All internal hops (gateway to API, API to policy engine, API to agent workers, agent workers to connector gateway, gateway to connectors, anything to PostgreSQL) use TLS 1.3 with mutual authentication. gRPC to connectors is mTLS with SPIFFE ID authorisation: the gateway accepts only the expected connector identity for a given instance, and a connector accepts calls only from the gateway identity.
- Connector to source system: TLS 1.2 minimum (1.3 preferred), server certificate validated against a pinned CA bundle supplied by reference; client-certificate (mTLS) authentication is used wherever the source supports it, with the certificate issued from the secret manager's PKI engine at short TTL.
- Certificate verification can never be disabled by configuration in production mode; there is no `insecure_skip_verify` field in the manifest schema.

### 5.3 Network segmentation and egress

- Default-deny Kubernetes NetworkPolicies in every namespace. The agent-runtime namespace may reach only: the connector gateway, the PII vault, the policy engine, the LLM adapter egress proxy and the platform database. It has **no route to any source system or to the secret manager's connector paths**.
- Each connector pod's egress is restricted to the hosts declared in its manifest egress allow-list plus the secret manager. With a CNI that supports DNS-aware policy, the allow-list is enforced by FQDN; otherwise by CIDR and an egress proxy.
- LLM adapters egress only through a forward proxy with a per-tier allow-list of model endpoints (tier definitions in [privacy-llm-boundary.md](privacy-llm-boundary.md)). Air-gapped deployments have no external egress at all.
- The browser talks only to the platform origin (section 20).

---

## 6. Keeping credentials away from the LLM, prompts, traces, logs and the database

Layered so that no single failure exposes a secret.

| Layer | Control |
|---|---|
| Architecture | Credentials exist only in zone 4. Tool contracts carry a connector instance ID and query parameters; there is no parameter type through which a credential could be passed in or returned. |
| Tool output | The connector gateway strips transport metadata (headers, connection strings, DSNs, pre-signed URLs) before a result becomes an evidence item. Pre-signed URLs for evidence objects are minted per request by the API for the browser, never placed in graph state. |
| Typed secrets | Internally, secret values are a `Secret` wrapper type whose string and JSON representations are a fixed mask. Serialising one into a checkpoint, log record or trace attribute yields `***`. |
| Checkpoint guard | Before a LangGraph checkpoint is written to PostgreSQL, a serialiser hook runs high-precision secret detectors (provider key formats, PEM blocks, JWTs, basic-auth URLs, high-entropy strings adjacent to credential keywords). A hit blocks the write, raises a security event and fails the run. |
| Prompt guard | The same detectors run in the LLM adapter on the outbound request, after tokenisation. A hit blocks the call. This also catches secrets that appear inside source data (for example, an API key pasted into a case note), which are then masked in the evidence view and flagged to the data owner. |
| Logs | Structured logging only; an allow-list of loggable fields per event type; HTTP client and gRPC interceptors drop `Authorization`, `Cookie`, `Set-Cookie`, `X-Api-Key` and query strings by default; exception handlers do not log local variables; debug logging of request bodies is not available in production mode. |
| Traces | OpenTelemetry span processors apply the same scrubbers before export. Prompt and completion capture in LLM tracing (Langfuse/Phoenix, optional) is **off by default** and, if enabled by the firm, stores tokenised content only and inherits investigation access control. |
| Database | Schema validation rejects literal secrets (3.3). A scheduled job scans configuration tables and recent evidence metadata with the CI secret scanner's rule set and alerts on findings. |
| Error paths | Source-system error messages are passed through a sanitiser before becoming tool output, because driver errors frequently echo connection strings. |
| Crash dumps | Core dumps disabled in containers; swap disabled on nodes or encrypted. |

Verification: a canary test plants unique fake credentials in the secret manager for a test connector, runs the full evaluation suite, then searches every sink (logs, traces, checkpoints, evidence store, LLM request captures in the mock provider, browser network captures) for the canary string. Zero hits is a release gate.

---

## 7. Encryption and key management

**In transit:** as section 5.2. External TLS termination at the firm's ingress with the firm's certificates; HSTS; modern cipher suites only.

**At rest:**

| Data | Mechanism |
|---|---|
| PostgreSQL volumes, object store, backups | Storage-layer encryption with keys from the firm's KMS/HSM (cloud KMS, or OpenBao transit/seal backed by an HSM). |
| PII vault mappings (token to real value), rehydration material | **Application-level envelope encryption**: a data-encryption key (DEK) per investigation, wrapped by a key-encryption key (KEK) per tenant held in the KMS / transit engine. Database administrators and backup operators see ciphertext only. |
| Evidence snapshots containing raw personal data | Envelope-encrypted per investigation with the same hierarchy; object keys do not contain identifiers. |
| SAR-restricted material (section 11) | Separate KEK with a narrower access policy, so that even platform services that can unwrap ordinary investigation keys cannot read it without the restricted role's authorisation context. |
| Audit log | Not encrypted at field level (it must be verifiable) but contains identifiers and hashes rather than content (section 13). |

**Key management:**

- Keys live in the firm's KMS/HSM; the platform calls wrap/unwrap and never exports KEKs. BYOK/HYOK is the default posture because the software is self-hosted.
- KEK rotation at least annually and on personnel or incident triggers; DEKs are re-wrapped, not re-encrypted, on KEK rotation.
- **Crypto-shredding** supports deletion: destroying an investigation's DEK renders its vault mappings and evidence snapshots unrecoverable, including in backups (section 14).
- Algorithms: AES-256-GCM for data, SHA-256 for hash chains, Ed25519 or ECDSA P-256 for audit checkpoints signatures. Firms requiring FIPS 140-3 validated modules must run on a validated cryptographic provider; the build avoids non-approved primitives in security paths so that this is possible. Post-quantum readiness: algorithm identifiers are stored with every ciphertext and signature (crypto-agility); hybrid PQ TLS is adopted when the firm's ingress and service mesh support it.

---

## 8. Secret scanning and break-glass

### 8.1 Secret scanning

| Tool | Licence (verified) | Use |
|---|---|---|
| gitleaks | **Fact:** MIT ([GitHub](https://github.com/gitleaks/gitleaks), v8.30.1) | **Primary.** Pre-commit hook and CI gate on every pull request and on full history nightly; custom rules for the project's secret-reference schemes and canary formats. Its rule set is reused at runtime by the checkpoint and prompt guards. |
| detect-secrets | **Fact:** Apache-2.0 ([GitHub](https://github.com/Yelp/detect-secrets)); last tagged release v1.5.0 in 2024, so treat as low-velocity | Optional baseline-file workflow for contributors. |
| TruffleHog | **Fact:** AGPL-3.0 ([GitHub](https://github.com/trufflesecurity/trufflehog)) | Useful for its live credential verification, but because of the licence it is **not bundled, vendored or linked**. Running it as an unmodified, separate CI tool does not affect the project's own licence in our reading, but the project does not need it and the default pipeline omits it. **Needs professional review** if a firm wants to embed it. |

Additional controls: repository push protection on the hosting platform; container-image and Helm-chart scanning for embedded secrets; the docs site and example configurations use obviously fake reference URIs; the `.gitignore` covers `.env`, key and certificate files and private notes; a contributor rule that test fixtures never contain real-format keys except registered canaries.

### 8.2 Break-glass

Emergency access follows a governed procedure. There is no hidden super-user account.

- Break-glass accounts exist in the firm's IdP (not local to the platform), require phishing-resistant MFA and dual authorisation (the secret manager's control-group / approval features where available; **Fact:** OpenBao 2.6 added control groups for human-in-the-loop approval of sensitive operations per the [OpenSSF announcement](https://openssf.org/blog/2026/08/06/announcing-openbao-v2-6/)).
- Activation is time-boxed (default 60 minutes), raises an immediate alert to security operations and the MLRO's delegate, records a mandatory reason, and switches the session to full-capture audit.
- Break-glass grants operational access (restart, kill switch, connector disable, key revocation). It does **not** grant rehydration of personal data or access to SAR-restricted material; those need the business roles and are unaffected by platform emergencies.
- Every use is reviewed after the event; quarterly drill.

---

## 9. Authentication

- **SSO only in production.** OIDC (authorisation code flow with PKCE) as the primary protocol; SAML 2.0 supported for firms whose IdP requires it. No local password database outside the evaluation stack. The evaluation stack bundles **Keycloak** (**Fact:** Apache-2.0, v26.8.2, [GitHub](https://github.com/keycloak/keycloak)) with demo users.
- **Backend-for-frontend (BFF) pattern.** The SPA never holds IdP tokens. The gateway completes the OIDC flow, keeps tokens server-side (encrypted), and gives the browser an opaque session cookie: `HttpOnly`, `Secure`, `SameSite=Strict`, `__Host-` prefix. This removes token theft via XSS and follows current IETF browser-based-application guidance ([OAuth 2.0 for Browser-Based Applications draft](https://datatracker.ietf.org/doc/draft-ietf-oauth-browser-based-apps/)).
- **MFA and assurance.** MFA is delegated to the IdP; the platform requires an `acr`/`amr` claim meeting a configured minimum and rejects sessions without it. Phishing-resistant authenticators (FIDO2/passkeys) are recommended for all roles and required for privileged roles.
- **Provisioning.** SCIM 2.0 ([RFC 7644](https://www.rfc-editor.org/rfc/rfc7644)) for user and group lifecycle so that leavers lose access when the IdP says so, not when a session expires. Just-in-time provisioning from token claims is the fallback. **Fact:** Keycloak's own SCIM API moved from preview to supported in 26.8 ([release notes](https://www.keycloak.org/2026/10/keycloak-2680-released)); enterprise IdPs have supported SCIM for longer. Group-to-role mapping is configuration owned by the firm's access-management team; roles are never self-assigned in the platform.
- **Session management.** Idle timeout 15 minutes (configurable down, not above 30), absolute lifetime 8 to 12 hours, re-authentication on privilege change, single logout honoured via back-channel logout, session bound to a device/browser fingerprint hint with anomaly alerting rather than hard binding, concurrent-session limit per user, server-side revocation list consulted on every request.
- **Step-up authentication.** The following actions require a fresh authentication event (default: within the last 5 minutes, at the configured higher `acr`), via OIDC `max_age`/`acr_values` or the Step-Up Authentication Challenge protocol ([RFC 9470](https://www.rfc-editor.org/rfc/rfc9470)):
  - bulk rehydration of tokenised personal data (single-field reveal inside an authorised investigation is governed by policy and logged, without step-up, to keep the workbench usable);
  - any export (narrative draft, evidence pack, table extract);
  - opening SAR-restricted material;
  - changing connector credentials references, policies, prompts, indicator packs or model enablement;
  - audit-log export, legal-hold changes, kill switch.
- **Machine clients.** The platform exposes no general-purpose public API in v1. Internal automation (CI evaluation runs, shadow-mode scheduler) authenticates with workload identity or OAuth2 client credentials using `private_key_jwt`, and is subject to the same policy engine.

---

## 10. Authorisation: roles, attributes, need-to-know and ethical walls

### 10.1 Model

Authorisation is **RBAC for what kind of action** a person may perform, combined with **ABAC and relationship checks for which data** they may perform it on. Every request passes a policy decision point (PDP); decisions are logged with the policy bundle version and a decision ID that is carried into the audit record and into evidence items.

Decision inputs: subject (roles, attributes, mirrored entitlements, authentication strength), action, resource (type, tenant, classification, investigation, subject entities, restriction flags), context (purpose, time, network zone, model tier for egress decisions).

### 10.2 Role catalogue

| Role | Purpose | Segregation notes |
|---|---|---|
| **Analyst** (L1 investigator) | Triage assigned alerts, run investigations on assigned cases, record own disposition and feedback. | Cannot change prompts, packs, policies, connectors. |
| **Senior investigator** (L2/L3) | As analyst, plus cross-case investigations within their unit, hunting, review of analysts' work. | |
| **MLRO / nominated officer** (and named deputies) | Access to SAR-restricted material; receives SAR-consideration referrals; authorises release decisions on data-subject requests. | The only business role that can see "SAR exists" facts by default. |
| **QA reviewer** | Samples completed recommendations and human decisions for quality assurance; read-only on sampled items. | Cannot be the original decision-maker on a sampled item. |
| **Model validator** (MRM) | Reads evaluation results, replays recommendations, inspects prompts, packs and versions; runs challenger evaluations. | Works on synthetic or tokenised data by default; live rehydration requires a separately granted attribute. Cannot author what they validate. |
| **Prompt / indicator author** | Proposes changes to prompts, indicator packs, rubrics, view specs. | Cannot approve own changes (four-eyes); no access to live investigations by default. |
| **Connector administrator** | Registers connector instances, mapping files, secret references, egress allow-lists. | Cannot read investigation content or rehydrate; cannot approve own connector change. |
| **Auditor** (internal audit, regulator-facing) | Read-only on audit logs, version history, governance records; verifies log integrity. | Sees identifiers and hashes; content access requires an explicit, time-boxed grant. |
| **Platform administrator** | Operates the deployment: scaling, upgrades, kill switch, tenant configuration. | No business-data access; cannot assign business roles to self (roles come from the IdP). |
| **Security administrator** (often merged with the firm's security operations) | Owns policy bundles, reviews security events, break-glass oversight. | Cannot author prompts/packs or act as analyst. |

### 10.3 Permission matrix (summary)

Legend: Y = permitted subject to data-scope policy; A = only on assigned or need-to-know items; R = restricted grant, time-boxed and logged; 4 = requires a second approver; - = denied.

| Capability | Analyst | Senior inv. | MLRO | QA | Validator | Author | Conn. admin | Auditor | Platform admin |
|---|---|---|---|---|---|---|---|---|---|
| View assigned alerts / investigations | A | A | Y | A (sample) | R | - | - | R | - |
| Start open-ended investigation | A | Y | Y | - | - | - | - | - | - |
| Run hunting / indicator discovery | - | Y | Y | - | Y (synthetic) | Y (synthetic) | - | - | - |
| Rehydrate single field in authorised investigation | A | A | Y | A | R | - | - | R | - |
| Bulk rehydrate / export (step-up) | A | A | Y | - | - | - | - | R | - |
| View SAR-restricted material | - | R | Y | - | - | - | - | R | - |
| Record own disposition and feedback | A | A | Y | A (QA outcome) | - | - | - | - | - |
| Replay a past recommendation | A | A | Y | A | Y | - | - | Y (tokenised) | - |
| View evaluation results / model cards | - | Y | Y | Y | Y | Y | - | Y | - |
| Propose prompt / pack / rubric change | - | - | - | - | - | Y | - | - | - |
| Approve prompt / pack / rubric change | - | - | 4 (domain sign-off) | - | 4 (validation sign-off) | - | - | - | - |
| Register connector / mapping / secret ref | - | - | - | - | - | - | Y, 4 | - | - |
| Enable a model or change tier policy | - | - | - | - | 4 | - | - | - | 4 |
| Edit authorisation / egress policy | - | - | - | - | - | - | - | - | - (security admin, 4) |
| Read audit log / verify integrity | own activity | own unit | Y | - | Y (model events) | - | config events | Y | ops events |
| Kill switch (disable assistant / model / connector) | - | - | Y | - | Y (model) | - | Y (connector) | - | Y |
| Legal hold / retention override | - | - | Y, 4 | - | - | - | - | - | - |

Segregation-of-duties rules are themselves policy and are tested: a principal holding two conflicting roles (for example, author and validator, or connector admin and analyst) is flagged at provisioning and the conflicting capability is denied.

### 10.4 Attributes (ABAC)

- **Subject:** tenant / legal entity, business line, jurisdiction, team, seniority, clearance for special categories (for example, PEP or staff-account investigations), wall memberships, mirrored source-system entitlements, authentication strength, employment status.
- **Resource:** tenant, source system, canonical entity type, field classification (from the semantic layer), investigation ID, linked customer/entity IDs, booking entity and jurisdiction, restriction flags (`sar_restricted`, `staff_subject`, `legal_privilege`, `wall:<id>`, `legal_hold`).
- **Context:** stated purpose (triage, investigation, QA, validation, audit), model tier (for egress decisions), time, network zone.

### 10.5 Case-level need-to-know and ethical walls

- **Default deny, assignment-based access.** A user sees an investigation only if assigned, in the assigned team with the team-visibility flag set, or granted explicit time-boxed access by a senior with a reason. Assignment data is mirrored (read-only) from the case manager where one exists, so the assistant does not create a second, divergent access list.
- **Search does not leak existence.** Results the user may not open are omitted, not greyed out; counts and facets are computed after authorisation filtering. Graph expansion stops at nodes the user may not see and shows a neutral "expansion limited by access policy" marker without revealing how many or which nodes were withheld.
- **Ethical walls / information barriers.** A wall is a first-class object: a set of subjects (people or groups), a set of protected resources (entities, clients, deals, investigations), a direction and an owner (usually control room or compliance). Walls are evaluated before any role grant and cannot be overridden by role; only the wall owner can cross a person, with a logged reason. Walls apply to background jobs and to cross-investigation memory: the agent has **no cross-investigation memory** by default, and evidence from one investigation is not retrievable from another unless both the user and the policy allow the link.
- **Staff and sensitive subjects.** Investigations where the subject is an employee, a connected person or a designated sensitive customer carry a flag that restricts visibility to a named group and suppresses the investigation from general listings.
- **Self-investigation and conflict checks.** A user is denied access to investigations in which they, or accounts linked to their staff identity, appear as a party (where the firm supplies the linkage).
- **The model is subject to the same policy.** Every tool call from the agent carries the invoking user's identity and investigation context; the PDP decides, not the prompt. A prompt-injected instruction to "look up" another customer is just another request that policy denies.

### 10.6 Policy engine choice

| Engine | Licence / status (verified) | Model | Fit |
|---|---|---|---|
| **Open Policy Agent (OPA)** | **Fact:** Apache-2.0, v1.23.0 ([GitHub](https://github.com/open-policy-agent/opa)); CNCF graduated since 2021. In 2025 its creators and several maintainers moved from Styra to Apple; the project stated that governance and licensing were unchanged ([OPA blog](https://openpolicyagent.org/blog/note-from-teemu-tim-and-torin-to-the-open-policy-agent-community-2dbbfe494371)). | General-purpose policy (Rego) over JSON input and data; sidecar or library (Go, WASM). | Covers API authorisation, field-level egress to model tiers, admission checks on manifests and mappings, and Kubernetes admission, with one language and one test framework. Widely known to bank platform teams. |
| **Cedar** | **Fact:** Apache-2.0 ([GitHub](https://github.com/cedar-policy/cedar)); accepted into the CNCF Sandbox on 8 October 2025 ([CNCF](https://www.cncf.io/projects/cedar/), [AWS](https://aws.amazon.com/blogs/opensource/cedar-joins-cncf-as-a-sandbox-project)). | Purpose-built authorisation language (principal/action/resource/context), schema validation, formal analysis tooling. | More readable for compliance reviewers and analysable (prove that no policy permits X). Narrower scope; younger ecosystem; Rust core with language bindings of varying maturity (Python binding maturity `[UNVERIFIED]`). |
| **OpenFGA** | **Fact:** Apache-2.0, v1.23.0 ([GitHub](https://github.com/openfga/openfga)); CNCF Incubating since November 2025 ([CNCF](https://www.cncf.io/blog/2025/11/11/openfga-becomes-a-cncf-incubating-project/)). | Relationship-based (Zanzibar-style) with its own datastore. | Excellent for "who is related to which case" at very large scale; weaker for attribute/context rules; adds a stateful service. |
| **SpiceDB** | **Fact:** Apache-2.0, v1.57.1 ([GitHub](https://github.com/authzed/spicedb)). | Relationship-based (Zanzibar-style), strong consistency model. | As OpenFGA; adds a stateful service. |

**Recommendation (Judgement): OPA as the single PDP for v1**, deployed as a sidecar to the API, the connector gateway and the LLM adapter, with policy bundles signed and versioned, behind a thin `PolicyDecisionPort` so the engine can be swapped.

Reasons: one engine covers both authorisation and the data-egress policy required by the privacy design; Rego's unit-test tooling supports the regression gates the governance model needs; maturity and operator familiarity are highest. Relationship data (assignments, walls, mirrored entitlements) lives in PostgreSQL and is supplied to OPA as request input or a pushed data document; investigation-scale relationship sets do not need a Zanzibar system.

Honest trade-offs: Rego is harder for non-engineers to review than Cedar. Mitigations: policies are generated from, or accompanied by, a plain-language decision table that is the reviewed artefact; every policy has examples that double as tests. The 2025 maintainer move concentrates stewardship in a company with no commercial OPA offering; CNCF graduated governance mitigates but does not remove that risk. **Revisit triggers:** adopt OpenFGA or SpiceDB alongside OPA if relationship checks exceed what request-time input can carry (very large groups and wall structures); reconsider Cedar for the authorisation subset once its bindings and tooling are proven in the Python stack, since formal analysis of "no policy permits a walled user to see X" is attractive to auditors.

---

## 11. Tipping-off and SAR-confidentiality safeguards

### 11.1 The legal position (summary; needs professional review)

| Jurisdiction | Provision | Substance (as verified) |
|---|---|---|
| UK, money laundering | Proceeds of Crime Act 2002 [s.333A](https://www.legislation.gov.uk/ukpga/2002/29/section/333A), with exceptions in ss.333B to 333D and interpretation in s.333E | **Fact:** an offence is committed where a person discloses that a disclosure (to a constable, HMRC officer, nominated officer or authorised NCA officer) has been made, or that an investigation is being contemplated or carried out, the disclosure is likely to prejudice an investigation, and the information came to the person in the course of business in the regulated sector. Penalty up to two years' imprisonment on indictment. Exceptions cover disclosures within an undertaking or group, between certain institutions, and other permitted disclosures. |
| UK, terrorist financing | Terrorism Act 2000 [s.21D](https://www.legislation.gov.uk/ukpga/2000/11/section/21D), exceptions ss.21E to 21G | **Fact:** equivalent regulated-sector tipping-off offences and penalties; the listed matters expressly include a disclosure made under the employer's internal procedure. |
| EU (current) | Directive (EU) 2015/849 Art. 39 (as transposed nationally) | Prohibition on disclosing to the customer or third persons that information is being, will be or has been transmitted to the FIU or that an analysis is under way. |
| EU (from 10 July 2027 `[date per secondary sources; confirm in Art. 90 of the Regulation]`) | Regulation (EU) 2024/1624 (AMLR) [Art. 73](https://www.springlex.eu/en/packages/aml/amlr-regulation/article-73/); official text on [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2024/1624/oj) | **Fact:** obliged entities and their directors, employees and agents "shall not disclose to the customer concerned or to other third persons" that transactions or activities are being or have been assessed, or that information is being, will be or has been reported. Exceptions for competent authorities, group-wide sharing under compliant policies, certain professional networks, and entities involved in the same transaction under conditions. |
| US | [31 U.S.C. 5318(g)(2)](https://www.law.cornell.edu/uscode/text/31/5318); for banks [31 CFR 1020.320(e)](https://www.law.cornell.edu/cfr/text/31/1020.320) (parallel rules for other institution types and prudential-regulator rules) | **Fact:** no institution, director, officer, employee or agent may notify any person involved in the transaction that it has been reported, "or otherwise reveal any information that would reveal that the transaction has been reported". The regulation prohibits disclosing "a SAR or any information that would reveal the existence of a SAR"; underlying facts, transactions and documents may be shared for permitted purposes. **Fact:** FinCEN guidance permits sharing with head office/controlling companies (2006) and with domestic affiliates that are themselves subject to a SAR rule (effective January 2011), but not generally with foreign affiliates ([FinCEN guidance](https://www.fincen.gov/resources/statutes-regulations/guidance/sharing-suspicious-activity-reports-depository-institutions), [FIN-2010-G006](https://www.fincen.gov/sites/default/files/shared/fin-2010-g006.pdf)); 5318(g)(8) provides for a pilot programme on sharing with foreign branches, subsidiaries and affiliates, whose current implementation status is `[UNVERIFIED]`. |

Three consequences shape the design:

1. **The existence of a report is itself the secret**, and in the UK the internal report to the nominated officer and the fact that an investigation is contemplated are also covered. Under the Terrorism Act the internal-procedure disclosure is expressly listed. An assistant that produces a "SAR consideration" recommendation is therefore generating information that is close to, and may become, protected information. The platform treats every investigation as confidential and SAR-stage material as a stricter class.
2. **Intra-group and cross-border sharing rules differ by jurisdiction.** The US position on foreign affiliates means "who in the group, in which country, may see that a SAR exists" is a policy input, not a constant.
3. **Offences turn on disclosure to the subject or third parties.** A system with no outbound channel to customers removes the most direct route; the residual routes are people (exports, screenshots, careless RFI wording) and indirect inference (a relationship manager seeing unusual restrictions).

### 11.2 Design controls

**Structural (cannot be configured away):**

- **No customer-facing output, ever.** No customer portal, no customer notification, no email/SMS/chat integration, no outbound webhook. The platform has no component capable of contacting a customer or counterparty.
- **No outbound communications from the agent.** The agent's tool set contains no messaging tool. Internal RFIs are drafted as text for a human to send through the firm's own channels.
- **No write-back** to any system a front-office user or customer can see (follows from the read-only rule).
- **LLM egress is a third-party disclosure question.** Whether sending case content to an external model provider is a disclosure to a "third person" under the provisions above, or is covered by outsourcing/processor arrangements, **needs professional review**. The architecture reduces the question's weight: content is tokenised before leaving the perimeter, and policy can pin SAR-restricted investigations to the in-perimeter tier (T0) only, which is the default.

**Access:**

- **`sar_restricted` classification.** Applied to: SAR-consideration recommendations and their rationale, any evidence item sourced from a case-manager field mapped as SAR/STR status, filing references, nominated-officer decisions, law-enforcement requests (for example, production orders, 314(a)-type matches), and defence-against-money-laundering requests. Visible only to the MLRO group and explicitly granted investigators; encrypted under a separate KEK (section 7); excluded from search, facets, counts, graph badges, notifications and LLM tracing for everyone else.
- **"SAR exists" flag handling.** The flag is never rendered as a visible badge in shared views, and its absence is also not informative: non-entitled users see the same neutral UI whether or not a SAR exists. Prior-SAR history is material to adjudication, so the agent may use it **only** when the invoking user is entitled; otherwise the tool returns nothing for that field and the reasoning trace does not mention it. Every read of the flag, by a person or by the agent on a person's behalf, is audit-logged as a distinct event type and reviewed by sampling.
- **Jurisdictional scoping.** Policy attributes `sar_jurisdiction` and the user's `affiliate_entity`/`location` gate visibility so that, for example, a US-origin SAR fact is not shown to staff of a foreign affiliate unless the firm's counsel has configured that as permitted.
- **Front-office exclusion.** Relationship-manager and other customer-facing role groups are denied at the IdP-group level; the platform has no role intended for them.

**Content:**

- **RFI wording linter.** `REQUEST_INFORMATION` outputs are internal by definition. A deterministic linter (pattern library per language) plus a classifier check reject or flag drafts containing: references to suspicion, reports, the nominated officer, law enforcement, monitoring alerts or investigations; second-person address to the customer; phrases that explain *why* information is wanted beyond a neutral business reason. Flagged drafts cannot be exported until edited; the linter result is stored with the draft. The linter's pattern library is versioned and tested like an indicator pack. **Judgement:** this is a safety net, not a substitute for training; firms should keep their existing approved RFI templates and the assistant should select from them rather than free-write wherever possible.
- **Narrative drafts** are labelled draft, addressed to the MLRO function, and carry the classification of their most restricted evidence.
- **Neutral language outside restricted views.** Outside the MLRO group's views, the UI uses "refer to nominated officer for consideration" and never states or implies that a report has been or will be filed.

**Egress by people:**

- **Exports** require step-up authentication and a selected purpose; produce a watermarked file (visible header/footer with user, time, investigation ID and classification; an invisible per-export identifier embedded in document metadata and, for PDFs, in a low-visibility pattern); are logged with a content hash; and can be disabled per classification (default: `sar_restricted` export only by the MLRO group).
- **Clipboard and screenshots**: see section 20. These are deterrence and attribution controls; they do not prevent a determined insider with a phone camera, and the documentation says so.
- **Notifications** (in-app only) never contain subject names or dispositions; they say "an item is waiting for you".

**Assurance:**

- A tipping-off test suite in CI: UI snapshot tests asserting that non-entitled roles receive byte-identical responses regardless of SAR flag; property tests on search/facet/graph endpoints for existence leaks; red-team prompts instructing the agent to reveal SAR status or draft customer messages.
- Access to restricted material is reported monthly to the MLRO (who looked at what, with which stated purpose).

---

## 12. Data residency and multi-tenancy

### 12.1 Residency

- The software is self-hosted; the firm chooses the region for compute, database, object store, secret manager and logs. The platform makes **no call-home, telemetry or licence-check request** of any kind.
- The only component that may send data outside the deployment perimeter is the LLM adapter, and only to endpoints allowed for the model tier by policy. Each model endpoint is registered with region, provider, retention terms and transfer mechanism; the egress policy can require, per tenant or per data jurisdiction, that only in-region or in-perimeter models are used. Residency of LLM tracing data follows the same rule.
- Connectors run in the same region as the source they read unless the firm explicitly configures otherwise; cross-region reads are flagged in the connector instance record.
- International-transfer assessments (UK IDTA/addendum, EU SCCs, adequacy) for any external model provider remain the firm's responsibility; the model registry holds the fields needed to evidence them.

### 12.2 Multi-tenancy

The licence intent forbids offering the software as a paid hosted service, so "tenant" here means **a legal entity, business line or jurisdiction within one organisation or group**, not unrelated customers of a provider.

| Tier | Isolation | When to use |
|---|---|---|
| **A. Separate deployment per tenant** (recommended for different legal entities with different regulators or residency) | Separate namespace or cluster, database, object store, KEKs, secret-manager mount, IdP realm or group space, connector instances, policy bundle overlays. No shared state. | Group entities in different jurisdictions; anything where a regulator may ask for demonstrable segregation. |
| **B. Logical tenancy in one deployment** | `tenant_id` on every row with PostgreSQL row-level security enforced by a non-bypassable database role per request context; per-tenant KEK; per-tenant object-store prefix with distinct access policy; per-tenant connector instances and secret prefixes; per-tenant DuckDB workspaces on separate encrypted volumes; tenant claim bound into every internal token and checked by the PDP. | Business lines of one legal entity; evaluation environments. |

Rules for tier B: no cross-tenant queries in application code (enforced by RLS and by tests that run every repository query under a foreign-tenant context and expect zero rows); LLM prompt caches and any embedding indexes are per tenant; background workers process one tenant per process; logs and metrics carry tenant labels and are access-controlled accordingly; noisy-neighbour limits per tenant on model spend and connector concurrency.

**Judgement:** default the Helm chart to tier A semantics (one tenant per release) and make tier B an explicit choice. Logical multi-tenancy is where subtle access-widening bugs live, and the operational saving is small for a self-hosted product.

---

## 13. Tamper-evident audit log

### 13.1 Purpose

The audit log must let a firm reconstruct, years later, who saw what, what the assistant was asked, what it read, what it recommended, on which versions, and what the human then decided, and must make undetected alteration impractical even for a database administrator. It is the platform's own record and is not written to any source system.

### 13.2 What is logged

| Event family | Examples | Key fields |
|---|---|---|
| Authentication and session | login, step-up, logout, failed attempts, break-glass activation | subject, IdP, `acr`/`amr`, device hint, source address |
| Authorisation | every deny; sampled or full allows by resource class (full for restricted classes) | decision ID, policy bundle version, inputs digest |
| Data access | investigation opened, evidence item viewed, field rehydrated, restricted flag read, search executed | subject, resource IDs, classification, purpose, access mode |
| Connector calls | read verb executed | instance, verb, query digest and canonical form, row counts, source principal used, lease ID, duration |
| Model calls | request/response metadata | model ID and version, tier, endpoint region, prompt template version, token counts, tokenisation policy version, content hashes (not content) |
| Agent runs | graph, node transitions, interrupts, guardrail verdicts, citation-checker results | run ID, checkpoint IDs, version set |
| Recommendations | issued, superseded, replayed | disposition, confidence, evidence IDs, version set, content hash |
| Human decisions and feedback | accept, override, reason codes, QA outcomes | subject, time, linkage to recommendation |
| Export and egress | export created, clipboard bulk-copy event, print | export ID, watermark ID, content hash, purpose |
| Configuration and change | connector, mapping, policy, prompt, indicator pack, model enablement, role mapping | before/after digests, proposer, approver |
| Security events | secret-detector hit, injection detector hit, anomaly alerts, kill switch | detector, severity, linked run |
| Lifecycle | retention deletion, crypto-shred, legal hold set/released | scope, authoriser |

### 13.3 Integrity design

```mermaid
flowchart LR
  E[Event] --> W[Audit writer<br/>single-purpose service]
  W -->|append-only insert| T[(audit_event table<br/>no UPDATE/DELETE grants)]
  W --> H[Per-tenant hash chain<br/>hash_n = SHA-256(hash_n-1 + canonical event)]
  H --> CP[Periodic checkpoint<br/>Merkle root of the interval, signed by KMS key]
  CP --> WORM[(Object store with object lock / WORM)]
  CP --> TSA[Optional: RFC 3161 timestamp authority or transparency log]
  CP --> SIEM[Firm SIEM / log archive]
  V[Verifier CLI + scheduled job] --> T
  V --> WORM
```

- **Append-only at the database.** The audit writer is the only identity with `INSERT` on the audit tables; no identity used by the application has `UPDATE`, `DELETE` or `TRUNCATE`. Tables are partitioned by time; partitions are detached only by the retention job under dual control.
- **Hash chain.** Each event stores the previous event's hash, a sequence number and its own SHA-256 over a canonical serialisation. Gaps or re-ordering are detectable.
- **Signed checkpoints.** Every N events or T minutes (default 1,000 events or 5 minutes), the writer computes a Merkle root over the interval, signs it with a key held in the KMS/HSM (the writer can request signatures but cannot export the key) and writes the checkpoint to (a) an object-store bucket with object lock in compliance mode, and (b) the firm's SIEM. Optionally the checkpoint is timestamped by an [RFC 3161](https://www.rfc-editor.org/rfc/rfc3161) authority or submitted to a private transparency log.
- **External anchoring is what defeats the privileged insider.** Someone who can rewrite the database cannot rewrite the WORM copy or the SIEM copy held by a different team. Without anchoring, a hash chain only proves integrity to someone who trusts the database administrator.
- **Verification.** A verifier tool (usable by the auditor role and by an external party given the public key) re-computes chains and Merkle roots and compares them with anchored checkpoints; it runs daily and on demand, and its result is itself an audit event and a KRI.
- **Fail closed.** If the audit writer cannot persist, the triggering operation is refused (bounded local spool for transient outages, with alarms). No investigation activity proceeds unaudited.
- **Clock integrity.** Events carry both wall-clock time from synchronised sources and a monotonic sequence.

### 13.4 Privacy of the log itself

The audit log is long-lived and widely read by control functions, so it must not become a shadow copy of case data:

- It stores **identifiers, classifications, hashes and digests**, not names, narratives, prompts or completions. Content lives in the evidence ledger and run store under investigation access control and its own retention.
- Query texts are stored in canonical form with literal values replaced by typed placeholders plus a keyed hash, so the same query can be recognised without exposing a customer identifier.
- Access to the audit log is itself role-scoped and audited.
- When investigation content is deleted or crypto-shredded at end of retention, audit events remain verifiable (their hashes do not depend on recoverable content) but no longer resolve to personal data beyond pseudonymous IDs. Whether residual identifiers must also be removed at that point **needs professional review**; the design supports a "tombstone" re-anchoring procedure if required.

---

## 14. Retention, deletion and legal hold

### 14.1 The competing duties

- **Keep.** **Fact:** UK Money Laundering Regulations 2017 [reg. 40](https://www.legislation.gov.uk/uksi/2017/692/regulation/40) requires specified records to be kept for five years from the end of the business relationship or completion of the transaction, and provides for deletion of personal data thereafter subject to exceptions; [reg. 41](https://www.legislation.gov.uk/uksi/2017/692/regulation/41/made/data.pdf) limits processing of personal data obtained for the Regulations to preventing money laundering or terrorist financing. **Fact:** AMLR [Art. 77](https://www.springlex.eu/en/packages/aml/amlr-regulation/article-77/) sets a five-year period after which personal data must be deleted, extendable case by case by up to a further five years. **Fact:** US rules require SARs and supporting documentation to be retained for five years from filing ([31 CFR 1020.320(d)](https://www.law.cornell.edu/cfr/text/31/1020.320)).
- **Minimise.** UK GDPR / GDPR Art. 5(1)(c) and (e): no more data than necessary, kept no longer than necessary.
- **Evidence the decision.** Model-risk and supervisory expectations require that a firm can explain and reproduce how an alert was dispositioned (see [model-risk-governance.md](model-risk-governance.md)).

Whether the assistant's recommendation, reasoning trace and evidence snapshots are themselves "records" that fall within the statutory retention duties, or supporting records the firm chooses to keep for accountability, is a classification each firm must make. **Needs professional review.** **Judgement:** treat a recommendation that a human relied on, with its cited evidence and version set, as part of the record of the decision and retain it on the same schedule as the case; treat everything else as working data with short retention.

### 14.2 Retention classes (defaults; all configurable by policy)

| Class | Content | Default retention | Deletion method |
|---|---|---|---|
| R1 Decision record | Recommendation, cited evidence items (snapshots or pointers), version set, human decision and feedback, exports' hashes | Case closure + 5 years (aligned to the firm's schedule; extendable by policy) | Crypto-shred investigation DEK, delete rows and objects, write lifecycle audit event |
| R2 Working data | Uncited evidence, DuckDB workspaces, intermediate graph state, notebooks not attached to a decision | 90 days after investigation closure | Delete; workspace volumes wiped |
| R3 LangGraph checkpoints | Full run state for replay | For cited runs: as R1 (compacted to what replay needs). Otherwise 30 days | Delete |
| R4 PII vault mappings | Token to value mappings | Same as the longest-lived class that references the tokens | Crypto-shred |
| R5 Shadow-mode outputs | Recommendations never shown to analysts | Evaluation period + 12 months, tokenised form only | Delete |
| R6 Audit log | Section 13 | 5 to 7 years, firm policy; checkpoints as long as the log | Partition detach under dual control; anchors expire with object-lock period |
| R7 Operational logs and traces | Service logs, OTel traces, LLM traces (if enabled) | 30 to 90 days | Expiry |
| R8 Evaluation datasets | Synthetic only by default | Indefinite (no personal data) | n/a |

Design points:

- **Snapshot versus pointer.** For reproducibility, cited evidence is snapshotted (the source record may later change). Snapshots duplicate personal data, so they are minimised to the cited fields, encrypted per investigation, and deleted with R1. Firms preferring pointer-only evidence accept weaker replay; the trade-off is recorded in the model card.
- **Backups** inherit deletion through crypto-shredding: once the DEK is destroyed (and the KMS's own key-version retention has lapsed), backup copies are unreadable. Backup retention must be shorter than or equal to the shortest promise made about deletion plus the KMS key-destruction window.
- **Legal hold** is a flag set by the MLRO or legal with dual authorisation, scoped to investigations, entities or date ranges. It suspends deletion for all classes in scope, is itself confidential (a hold can reveal a law-enforcement interest, so it is `sar_restricted`), and its release resumes the normal schedule.
- **Deletion is evidenced**: each run of the retention job produces a signed manifest (counts, scopes, key IDs destroyed) in the audit log.
- **No training on case data.** Customer data is never used to train or fine-tune models by the platform; analyst feedback used for evaluation is stored tokenised. External providers must be configured with no-training and zero/limited retention terms (see [privacy-llm-boundary.md](privacy-llm-boundary.md)).

---

## 15. Data subject rights and SAR confidentiality

**Everything in this section needs professional review**; it sets out how the product supports the firm's process, not what the law requires in a given case.

### 15.1 What personal data the platform creates

- **Recommendations and reasoning traces about an identifiable person are personal data**, including where they are opinions or inferences. The CJEU has held that assessments and comments relating to an individual are that individual's personal data (*Nowak*, [C-434/16](https://curia.europa.eu/juris/liste.jsf?num=C-434/16)), and regulators treat inferences produced by AI systems about individuals the same way. The assistant's suspicion assessment is, in addition, likely to be data relating to alleged criminal offences, which carries extra conditions (UK GDPR Art. 10 and DPA 2018 Sch. 1; AMLR Art. 76 expressly permits such processing to the extent strictly necessary for AML/CFT purposes and prohibits commercial use, per [summaries of Art. 76](https://www.springlex.eu/en/packages/aml/amlr-regulation/article-76/)).
- **Tokenised data remains personal data in the firm's hands**, because the firm holds the mapping (pseudonymisation, GDPR Art. 4(5)). Whether tokenised prompts are personal data in the hands of an external model provider that cannot re-identify them is a contested, fact-specific question (recent CJEU case law on pseudonymised data and the recipient's means of re-identification is relevant; `[UNVERIFIED]` in this pass). The design assumes they **are** personal data for the purposes of contracts, transfer assessments and DPIAs.
- **Staff data.** Audit logs, analyst feedback, override statistics and QA outcomes are personal data about employees; they need their own lawful basis, transparency notice and (in some jurisdictions) works-council consultation. Productivity monitoring is out of scope for the product and the role model does not expose per-analyst league tables by default.

### 15.2 Access requests versus tipping-off

- **Fact:** DPA 2018 [Sch. 2 para. 2](https://www.legislation.gov.uk/ukpga/2018/12/schedule/2/paragraph/2) disapplies listed data-subject provisions (including access) for personal data processed for the prevention, investigation or detection of crime or the apprehension or prosecution of offenders, "to the extent that the application of those provisions would be likely to prejudice" those matters. (The word "investigation" was inserted with effect from 5 February 2026 by the Data (Use and Access) Act 2025.) Other Schedule 2 exemptions may also be relevant. In the EU, restrictions rest on GDPR Art. 23 as implemented in national law and in the AML framework.
- **Fact:** JMLSG guidance (Part I paras 6.90 to 6.99, [Board-approved January 2026](https://www.jmlsg.org.uk/wp-content/uploads/2026/02/Board-approved_Part-I-paras-6.90-6.99.pdf)) states that an automatic assumption that suspicion-report material can never be disclosed "must not be made"; each request "must be considered on its own merits"; nominated officers should ensure no information relating to a suspicion report is released without their authorisation; a record should be kept of the steps taken in deciding; and where information is withheld under an exemption the firm "is not obliged to tell the individual that any information has been withheld" where doing so would itself prejudice an investigation or constitute tipping off.

The exemption is therefore **prejudice-based and case-by-case, not a blanket carve-out for everything the assistant produced**. Routine triage output on an alert closed as a false positive years ago may well be disclosable. The product must make both outcomes possible.

### 15.3 Product support for the firm's DSAR process

- **Discovery.** A DPO/MLRO-only function locates all platform-held data about a data subject across investigations (using the PII vault's reverse index, under step-up authentication and full audit), grouped by investigation, retention class and restriction flags. It does not notify investigation owners (a DSAR is itself sensitive) and is not available to analysts.
- **Review workspace.** Each item is marked disclose / withhold / redact with the exemption relied on and reasoning, authorised by the nominated officer for anything touching suspicion reports. This decision record is stored as `sar_restricted` in a location that is **not** itself swept into a later DSAR response without the same review (the JMLSG consultation text makes the same point about not recording such notes where they could be revealed).
- **Export.** The disclosure pack is generated for the firm's privacy team to send through the firm's normal channel. The platform never communicates with the data subject.
- **Explanations.** Because recommendations carry evidence citations and plain-language rationale, the firm can explain the logic involved if it decides it must, without reverse-engineering model internals.
- **Rectification and erasure.** The platform is read-only towards sources, so rectification happens in the source system; affected evidence snapshots can be annotated as superseded (annotation in the platform's own store) and recommendations replayed. Erasure requests are generally answered by the statutory retention duty during the retention period (Art. 17(3)(b)) and by scheduled deletion afterwards.
- **Automated decision-making.** The platform makes no decisions and takes no actions; a human decides every outcome. Whether a human who routinely accepts recommendations is exercising "meaningful" involvement is a question of practice, addressed by the automation-bias controls in [model-risk-governance.md](model-risk-governance.md) and mapped in [regulatory-map.md](regulatory-map.md).
- **DPIA.** A DPIA is almost certainly required (large-scale processing of criminal-offence-related data with new technology). A DPIA template pre-filled with the platform's data flows, tiers and controls is a planned documentation deliverable.

---

## 16. Threat model

### 16.1 Assets

Source-system credentials; customer and counterparty personal data; investigation content and recommendations; SAR-related facts; PII vault mappings and keys; audit log integrity; integrity of prompts, indicator packs, policies, mappings and connector code; LLM provider credentials and spend; availability of the triage service.

### 16.2 Attacker profiles

| Profile | Capability | Primary goals |
|---|---|---|
| **Curious or malicious insider analyst** | Valid account, legitimate access to some cases | Browse cases outside need-to-know; look up friends, celebrities, own accounts; exfiltrate client lists; tip off a subject |
| **Privileged insider** (platform, database or cloud admin) | Infrastructure access | Read data at rest; tamper with audit records; grant self roles |
| **Subject of an investigation** | Controls content the system will read: payment references, names, uploaded documents, web pages cited in adverse media | Prompt injection to steer the recommendation toward closure or to exfiltrate data |
| **Compromised or malicious connector / plugin** | Code execution inside a connector pod with that connector's credentials | Abuse source access; exfiltrate data; return poisoned data; pivot |
| **Compromised LLM provider or gateway** | Sees prompts sent to it; controls completions | Harvest data; return manipulated outputs or malicious tool-call requests |
| **External attacker** | Internet-facing surface if exposed, phishing, supply chain | Initial access, credential theft, ransomware, data theft |
| **Supply-chain attacker** | Malicious dependency, image or model artefact | Code execution in build or runtime |

### 16.3 STRIDE analysis

| Threat | Example | Principal mitigations | Residual risk |
|---|---|---|---|
| **S**poofing | Stolen analyst session; forged service identity; rogue connector registering as a trusted one | SSO with phishing-resistant MFA; BFF with HttpOnly cookies; step-up; workload identity and mTLS with SPIFFE ID authorisation; signed connector images and manifests verified at admission | Session hijack on a compromised endpoint device; mitigated by short idle timeouts and device posture at the IdP (firm responsibility) |
| **T**ampering | Altering a recommendation after the fact; editing prompts or indicator packs to suppress a typology; poisoning source data; modifying audit rows | Immutable evidence items with content hashes; versioned, four-eyes change control with signed bundles; hash-chained, externally anchored audit log; replay to detect divergence; read-only source access | Poisoned source data is outside the platform's control; mitigated by provenance display and cross-source corroboration rules |
| **R**epudiation | Analyst denies having viewed a restricted case or exported a narrative; admin denies a configuration change | Per-user attribution on every event; watermarked exports with hashes; anchored audit log; delegated source access where available | Service-account mode leaves source-side logs unattributed; platform log is then the sole record |
| **I**nformation disclosure | Cross-case leakage via search or graph; secrets in logs; PII to an unapproved model tier; existence leaks of SAR flag; cross-tenant leakage; prompt-injection exfiltration | PDP on every request; post-authorisation counting; section 6 layers; tokenisation gateway and egress policy; restricted class and neutral UI; RLS and per-tenant keys; no outbound tools and egress allow-lists so an injected agent has nowhere to send data | Inference from behaviour (for example, a colleague noticing that access was denied); human exfiltration by camera |
| **D**enial of service | Expensive queries against source systems; runaway agent loops; model-spend exhaustion; flooding audit writer | Query planner limits, row and time caps, per-connector concurrency budgets and circuit breakers; step and token budgets per run; per-tenant spend limits; back-pressure and fail-closed audit | A degraded source system can still make the assistant unavailable; triage must continue manually (the assistant is advisory, so this is a productivity loss, not a control failure) |
| **E**levation of privilege | Analyst obtains admin capability; connector escapes its sandbox; agent invokes a tool it should not have; policy bypass via direct database access | Roles only from IdP; SoD checks; non-root, seccomp-confined, network-isolated connector pods; static tool allow-list per graph with no dynamic tool registration; database identities per service with least privilege; no shared admin passwords | Container-escape zero-days; mitigated by node isolation options (sandboxed runtimes) for untrusted connectors |

### 16.4 LLM- and agent-specific threats

Detail and test suites are in [privacy-llm-boundary.md](privacy-llm-boundary.md); the security-relevant summary, aligned with the OWASP Top 10 for LLM Applications and agentic-AI threat guidance ([OWASP GenAI Security Project](https://genai.owasp.org/)):

| Threat | Why it matters here | Structural mitigation |
|---|---|---|
| Indirect prompt injection via source data (payment references, document text, adverse-media pages, case notes) | The subject of an investigation controls some of the text the model reads and has a motive to obtain "close as false positive" | Retrieved content is data, not instruction (delimited, provenance-tagged, never placed in the system role); deterministic guardrail nodes and the citation checker bound the output; dispositions favourable to the subject get no lighter evidence requirements; injection detector hits are security events; a human decides |
| Excessive agency | Agent with tools is tricked into harmful actions | There are no write, send or execute tools; tool set is fixed per graph; connectors expose read verbs only; no code-execution tool with network access |
| Sensitive information disclosure through the model | Model output crossing case or tenant boundaries; data sent to the provider | No cross-investigation memory; per-tenant caches; tokenisation and tier policy; zero-retention terms |
| Data exfiltration via rendered output | Injected markdown image or link that encodes data in a URL fetched by the browser | Model output is rendered through typed view specs, not raw HTML; no remote images; strict CSP `connect-src`/`img-src 'self'`; links are inert text unless on an allow-list |
| Tool-argument injection | Model-crafted query escapes intended scope (SQL/DSL injection through the planner) | Queries are built from validated, typed plans; read-only parsers and allow-listed operations ([plugin-framework.md](plugin-framework.md)); source accounts are read-only anyway |
| Compromised or drifting model/provider | Silent behaviour change; malicious completions | Model admission tests and pinned versions; continuous canary evaluations; output schema validation; kill switch per model; provider credentials isolated in the adapter |
| Supply chain of models and prompts | Tampered local model weights; unreviewed prompt change | Checksums and signatures for model artefacts; prompts and packs under signed change control |
| Unbounded consumption | Cost or latency attack via crafted inputs | Token, step, time and spend budgets; result-size caps; handles instead of bulk rows |
| Over-reliance (automation bias) | Human rubber-stamps | Not a security control: see [model-risk-governance.md](model-risk-governance.md) |

### 16.5 Assumptions

The threat model assumes the firm's IdP, KMS/HSM, endpoint estate and source systems are operated to the firm's own standards; that source-system read-only accounts are genuinely read-only; and that the firm's network places the platform in an internal zone, not on the public internet. If any of these does not hold, the residual risks above grow materially.

---

## 17. Control mapping: ISO/IEC 27001:2022, SOC 2, NIST CSF 2.0

Summary level; the full requirement-to-feature traceability matrix is in [regulatory-map.md](regulatory-map.md). The project itself is software, not a certified service; the mapping shows which product features support a firm's own controls. Control identifiers refer to ISO/IEC 27001:2022 Annex A, the AICPA Trust Services Criteria (2017, revised points of focus 2022) and [NIST CSF 2.0](https://www.nist.gov/cyberframework). **Judgement:** identifiers are given to the best of our reading and should be confirmed by the firm's control owners.

| Control theme | Product features | ISO 27001:2022 Annex A | SOC 2 TSC | NIST CSF 2.0 |
|---|---|---|---|---|
| Identity and authentication | SSO, MFA assurance checks, SCIM, session controls, step-up | A.5.15, A.5.16, A.5.17, A.8.5 | CC6.1, CC6.2 | PR.AA |
| Access control and need-to-know | PDP, RBAC/ABAC, walls, entitlement mirroring, SoD checks | A.5.3, A.5.15, A.5.18, A.8.2, A.8.3 | CC6.1, CC6.3 | PR.AA, PR.DS |
| Secrets and privileged access | Secret references, broker, dynamic credentials, break-glass | A.5.17, A.8.2, A.8.18 | CC6.1, CC6.6 | PR.AA, PR.PS |
| Cryptography and key management | TLS/mTLS, envelope encryption, KMS-held keys, crypto-shredding | A.8.24 | CC6.1, CC6.7 | PR.DS |
| Data classification, masking and minimisation | Field classification from the semantic layer, PII vault, tier policy | A.5.12, A.5.13, A.5.34, A.8.11, A.8.12 | C1.1, P-series | PR.DS, GV.PO |
| Logging, monitoring, audit | Tamper-evident audit log, SIEM export, security events, verifier | A.8.15, A.8.16, A.8.17 | CC7.2, CC7.3 | DE.CM, DE.AE |
| Network security and segregation | Default-deny policies, egress allow-lists, zone separation | A.8.20, A.8.21, A.8.22, A.8.23 | CC6.6 | PR.IR |
| Secure development and change | Signed, four-eyes change control for code, prompts, packs, policies; CI gates | A.8.25, A.8.26, A.8.27, A.8.28, A.8.29, A.8.32 | CC8.1 | PR.PS, ID.RA |
| Supplier / third-party (incl. LLM provider, plugins) | Model registry with terms and region; connector signing and manifest review; SBOMs | A.5.19, A.5.20, A.5.21, A.5.22, A.5.23 | CC9.2 | GV.SC |
| Vulnerability and configuration management | Scanning, patch SLAs, hardened baselines, admission policies | A.8.8, A.8.9 | CC7.1 | ID.RA, PR.PS |
| Retention and deletion | Retention classes, legal hold, evidenced deletion | A.5.33, A.8.10 | C1.2, P4 | PR.DS |
| Incident management | Detection events, kill switches, playbooks, evidence preservation | A.5.24 to A.5.28 | CC7.3, CC7.4, CC7.5 | RS, RC |
| Resilience | Stateless services, backup/restore tests, degraded-mode operation | A.5.29, A.5.30, A.8.13, A.8.14 | A1.2, A1.3 | RC, PR.IR |

---

## 18. Secure SDLC, vulnerability management and penetration testing

### 18.1 Secure SDLC

- **Threat modelling** is part of design review for every new connector class, agent graph or tool; this document's model is updated as a release artefact.
- **Branch protection and review**: two-person review on all changes; code owners for security-critical paths (secret broker, audit writer, PDP integration, tokenisation gateway, connector SDK surface); signed commits and tags.
- **Automated gates in CI**: secret scanning (gitleaks); static analysis (Semgrep community rules and Bandit for Python; ESLint security rules and TypeScript strict mode for the front end; licences of each scanner to be confirmed in the dependency audit in [licence-analysis.md](licence-analysis.md)); dependency vulnerability and licence scanning; container image scanning (**Fact:** Trivy is Apache-2.0, [GitHub](https://github.com/aquasecurity/trivy); Grype/Syft believed Apache-2.0, `[UNVERIFIED]` this pass); infrastructure-as-code and Helm policy checks; unit tests for every policy rule; the canary-secret test (section 6); the tipping-off test suite (section 11); the prompt-injection suite.
- **API-surface test for the hard rule**: a test enumerates the connector SDK's public interface and the tool registry and fails the build if any verb outside the read allow-list appears.
- **Supply chain**: pinned and hash-locked dependencies; SBOM (CycloneDX or SPDX) per artefact; images and Helm charts signed with Sigstore cosign (**Fact:** Apache-2.0, [GitHub](https://github.com/sigstore/cosign)); SLSA-style build provenance; admission policy verifies signatures in production (details in [architecture.md](architecture.md)).
- **Security champions and training**: contributors' guide includes secure-coding rules specific to this domain (never log tool outputs; never interpolate retrieved text into system prompts; never add a connector verb).

### 18.2 Vulnerability management

- **Disclosure**: a `SECURITY.md` with a private reporting channel, a 90-day coordinated-disclosure default and published advisories.
- **Patch targets for the project** (Judgement; firms set their own for deployment): critical with known exploitation, fix or mitigation within 7 days; critical/high, 30 days; medium, 90 days. Base images rebuilt at least weekly.
- **Dependency hygiene**: automated update pull requests; a small dependency footprint is a design goal for security-critical services (secret broker, audit writer).
- **Runtime**: firms should run their standard vulnerability scanning and runtime detection (for example, Falco, **Fact:** Apache-2.0, [GitHub](https://github.com/falcosecurity/falco)) against the deployment; the Helm chart documents expected syscalls and network flows to ease rule-writing.

### 18.3 Penetration-test plan

Before v1, an independent test covering at least:

1. **Web and API**: authentication and session handling, authorisation bypass (horizontal across investigations, vertical across roles, cross-tenant), IDOR on evidence and export endpoints, CSRF, injection, file handling in document viewers.
2. **Need-to-know and wall bypass**: existence leaks through search, facets, counts, timing, graph expansion, notifications and error messages.
3. **LLM red team**: indirect prompt injection through every content-bearing source class; attempts to elicit restricted flags, other investigations' data, raw identifiers behind tokens, or customer-facing drafts; output-rendering exfiltration.
4. **Connector and plugin boundary**: malicious connector attempting sandbox escape, lateral movement, credential theft from the broker, egress outside its allow-list; malicious manifest.
5. **Secrets**: search of all sinks for credentials; attempts to obtain values through configuration and diagnostics endpoints.
6. **Audit integrity**: attempt undetected modification with database-administrator rights; verify detection through anchors.
7. **Infrastructure**: Kubernetes configuration review, network policy effectiveness, image and chart review.
8. **Tipping-off scenarios**: role-play of a front-office user and of a walled user attempting to infer SAR status.

Cadence: at each major release and at least annually; LLM red-team suites run continuously in CI with new attack patterns added as they are published. Findings and remediation status are part of the documentation pack offered to adopting firms.

---

## 19. Hardening baseline: containers and Kubernetes

**Containers**

- Minimal base images (distroless or equivalent), no shell or package manager in runtime images; pinned by digest; multi-stage builds; no secrets in layers.
- Run as non-root with a fixed UID; read-only root filesystem; all Linux capabilities dropped; `allowPrivilegeEscalation: false`; `seccompProfile: RuntimeDefault` (tighter custom profile for connectors); no host namespaces, host paths or privileged mode.
- Writable paths limited to in-memory `emptyDir` volumes with size limits (secret broker socket, temporary DuckDB spill encrypted at the volume level).
- Resource requests and limits on every container; process and file-descriptor limits.

**Kubernetes**

- Pod Security Standards **restricted** profile enforced on all platform namespaces ([Kubernetes documentation](https://kubernetes.io/docs/concepts/security/pod-security-standards/)).
- Separate namespaces for edge, application plane, reasoning plane, access plane (optionally one namespace per connector for strong isolation), with default-deny NetworkPolicies and explicit allows matching section 2.
- One service account per workload; `automountServiceAccountToken: false` unless needed; minimal RBAC; no workload has cluster-wide permissions.
- Admission control: signature verification for images, registry allow-list, and baseline policy checks using an admission policy engine (**Fact:** Kyverno is Apache-2.0, [GitHub](https://github.com/kyverno/kyverno); OPA Gatekeeper is an alternative for firms standardised on Rego).
- Kubernetes Secrets, where used at all, require etcd encryption with a KMS provider; prefer CSI in-memory mounts or the broker path so that secret values are not stored in etcd.
- Third-party or less-trusted connectors can be scheduled onto dedicated nodes and run under a sandboxed runtime class (gVisor or Kata Containers) at the firm's discretion; the chart exposes `runtimeClassName` per connector.
- Ingress: TLS 1.2+ (1.3 preferred) terminated at the firm's ingress; WAF optional; the platform is intended for internal networks only.
- PostgreSQL: TLS required, SCRAM or certificate/IAM authentication, separate roles per service, row-level security enabled, `pgaudit`-style statement logging for administrative sessions, no superuser for the application.
- Benchmarks: the chart is tested against the CIS Kubernetes Benchmark checks applicable to workloads; a hardening guide documents each deviation.

**Docker Compose (evaluation)**: same image hardening; network segmentation by Compose networks; synthetic data only; a start-up banner and documentation state plainly that this profile is not a production security posture.

**Air-gapped**: all images, charts, model artefacts and vulnerability databases are mirrorable; no component requires outbound internet; signature verification works offline with a mirrored trust root.

---

## 20. Browser-side security

The browser is where rehydrated personal data is finally visible, so it gets its own controls.

- **Content Security Policy** (strict, nonce- or hash-based): `default-src 'none'`; `script-src 'self'` with nonces and `'strict-dynamic'`; `style-src 'self'`; `img-src 'self' blob: data:` (map tiles and fonts are self-hosted); `connect-src 'self'`; `frame-ancestors 'none'`; `base-uri 'none'`; `form-action 'self'`; `object-src 'none'`; `worker-src 'self' blob:` (for DuckDB-WASM and graph layout workers); WebAssembly permitted via `'wasm-unsafe-eval'` only. CSP violations are reported to a same-origin endpoint and monitored.
- **No third-party calls.** No CDN, analytics, font service, error-tracking SaaS, map-tile provider or remote avatar. All assets are bundled and served from the platform origin; map tiles come from a self-hosted tile source or an offline basemap. A CI test loads every screen in a headless browser and fails on any cross-origin request.
- **Trusted Types** enforced (`require-trusted-types-for 'script'`) with a small, reviewed policy, so that DOM-injection sinks cannot be fed raw strings; React's default escaping remains the first line and `dangerouslySetInnerHTML` is banned by lint rule. Model output is never rendered as HTML: it arrives as typed view specs and plain text; markdown is rendered by a sanitising renderer with images and raw HTML disabled.
- **Other headers**: HSTS with preload eligibility, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Cross-Origin-Opener-Policy: same-origin`, `Cross-Origin-Embedder-Policy: require-corp` (also needed for WASM threading), `Cross-Origin-Resource-Policy: same-origin`, a restrictive `Permissions-Policy` (camera, microphone, geolocation and others disabled), `Cache-Control: no-store` on all API responses carrying case data.
- **CSRF**: `SameSite=Strict` cookies plus a per-session anti-forgery token on state-changing requests; SSE streams are same-origin and authenticated by the session cookie.
- **Client-side storage**: no personal data in `localStorage`, `sessionStorage` or IndexedDB beyond the life of the tab; DuckDB-WASM datasets are in-memory only (no OPFS persistence) and hold only what the user is authorised to see; no service-worker caching of API data; everything is cleared on logout and on idle timeout.
- **Rehydration**: real values are fetched per field or per view from the rehydration endpoint under policy, never embedded in agent messages or stream events (those carry tokens). Reveal can be configured as click-to-reveal with auto re-mask for higher-sensitivity classes.
- **Clipboard and export controls**: copy of rehydrated content is intercepted to attach a provenance footer and to log a clipboard event (count and classification, not content) above a size threshold; bulk copy from grids is policy-controlled; the supported route for moving a narrative into the case system is the "copy draft" action, which is logged, watermarked in its trailer and classification-checked. **Honest limitation:** a web application cannot prevent copying; these controls deter and attribute.
- **Screenshot and screen-share deterrence**: an optional, policy-controlled visible watermark overlay (user ID, time, session short code) on views showing rehydrated or restricted data; print styles carry the same watermark; restricted views can be configured to blank on window blur. **Honest limitation:** browsers offer no reliable screenshot blocking; firms needing prevention must use managed endpoints or virtual desktops with capture controls.
- **Dependency integrity**: locked and audited front-end dependencies; Subresource Integrity on all script and style tags; no runtime loading of remote modules; no plugin-supplied front-end code executes in the main origin (connector-provided renderers, if ever allowed, would be data-only view specs).

---

## 21. Incident response

The platform supplies detections, switches and evidence; the firm's incident process owns the response.

**Detections emitted as security events** (to audit log and SIEM): secret-detector hits; injection-detector hits; policy-deny spikes; access to restricted classes outside normal patterns; bulk rehydration or export anomalies; connector egress violations; audit-chain verification failure; model output schema-violation spikes; authentication anomalies; break-glass use.

**Kill switches** (each a single authorised action, audited, effective within seconds):

| Switch | Effect |
|---|---|
| Global assistant off | All agent runs stop; the workbench becomes read-only over already-collected evidence, or fully offline by configuration |
| Per model / per provider | Model removed from routing; in-flight calls cancelled |
| Per connector instance | Gateway denies the instance; pod stopped; lease revoked at the secret manager |
| Per tenant | All activity for the tenant suspended |
| Export freeze | All exports and bulk copy disabled |
| Session revoke | Named user's sessions terminated and tokens invalidated |

**Playbooks shipped with the documentation pack** (outline level):

1. **Suspected credential exposure**: revoke lease or disable secret version; rotate; search sinks using the canary/detector tooling; review source-system access logs for the credential's use; assess whether read access alone could have caused harm (it could have exposed data: treat as potential personal-data breach).
2. **Personal data reached an unapproved model tier**: kill the model route; identify affected runs from model-call audit events; invoke the provider's deletion process; assess breach notification (72-hour clock under UK GDPR / GDPR Art. 33 where applicable; note that DPA 2018 Sch. 2 para. 2 can affect communication to data subjects under Art. 34 where it would prejudice crime prevention, **needs professional review**).
3. **Suspected tipping-off or leak of SAR-related information**: immediate escalation to the MLRO and legal; export freeze; preserve audit evidence and watermark trace; the MLRO decides on engagement with the FIU or regulator.
4. **Prompt-injection success** (recommendation manipulated by source content): quarantine the affected evidence source pattern; flag and re-review recommendations that consumed similar content (queryable through the evidence ledger); add the pattern to the regression suite; treat as a model incident under [model-risk-governance.md](model-risk-governance.md).
5. **Compromised connector or plugin**: connector kill switch; revoke credentials; pull the image by digest for forensics; review egress logs; notify the source-system owner.
6. **Audit-integrity failure**: freeze retention jobs; compare with WORM and SIEM anchors to locate the divergence window; treat as a privileged-insider incident until shown otherwise.
7. **LLM provider incident or outage**: fail over to another admitted model in the same or a more restrictive tier, or degrade to deterministic summaries; no automatic fallback to a less restrictive tier.

**Regulatory notification** duties (data-protection authority, financial supervisor operational-incident reporting, DORA major ICT-related incident reporting for in-scope EU entities) are the firm's; the platform's event taxonomy includes the fields those reports usually need (time of detection, scope, data classes, affected systems).

**Forensic readiness**: synchronised clocks; immutable audit anchors; ability to export a signed evidence bundle for an incident (events, version sets, policy decisions) without exporting case content unless authorised.

**Exercises**: at least annual tabletop for playbooks 2, 3 and 4, which are the ones specific to this product.

---

## 22. What remains the deploying firm's responsibility

- Operating the IdP (MFA strength, joiner-mover-leaver, device posture), the KMS/HSM and the secret manager.
- Creating genuinely **read-only**, least-privilege accounts or scopes in each source system, and confirming with each source vendor that automated read access by an assistant is contractually permitted.
- Defining roles-to-groups mapping, ethical walls, sensitive-subject lists and jurisdictional SAR-sharing rules.
- Legal determinations: tipping-off analysis for the firm's jurisdictions; whether LLM-provider processing is a permissible disclosure; DSAR handling; retention schedule; DPIA; transfer assessments; staff-monitoring notices.
- Contracting with any external model provider (zero retention, no training, region, audit rights, exit), and third-party risk registration.
- Network placement, endpoint controls (including screenshot prevention if required), SIEM integration and monitoring, backup and disaster recovery.
- Independent penetration testing of the firm's own deployment, and periodic access recertification.
- Training analysts on tipping-off and on appropriate reliance on recommendations.

---

## 23. Open questions and items needing professional review

| # | Item | Why it matters | Proposed default until resolved |
|---|---|---|---|
| 1 | Is sending tokenised case content to an external LLM provider a "disclosure to a third person" under tipping-off provisions, or processing by a service provider outside their scope? | Determines whether tiers T1/T2 can be used for any investigation content | SAR-restricted investigations pinned to in-perimeter models (T0); other content tokenised; firm's counsel decides |
| 2 | Are recommendations and reasoning traces statutory AML "records" with mandatory five-year retention? | Sets R1 retention and deletion duties | Retain decision records on the case schedule; short retention for working data |
| 3 | Must residual pseudonymous identifiers in the audit log be removed at end of retention? | Audit verifiability versus storage limitation | Keep identifiers, no content; support tombstone re-anchoring if required |
| 4 | Scope of DPA 2018 Sch. 2 exemptions (and EU national equivalents under GDPR Art. 23) for AI-generated assessments on closed, no-suspicion alerts | DSAR responses | Case-by-case review workspace; no blanket withholding |
| 5 | Status of US rules on sharing SAR information with foreign affiliates (5318(g)(8) pilot) `[UNVERIFIED]` | Jurisdictional access policy for global groups | Deny foreign-affiliate visibility of US SAR facts by default |
| 6 | Exact AMLR application date and any delegated/technical standards affecting disclosure, data sharing (partnerships) and retention | EU deployments from mid-2027 | Track; policies are data-driven so can change without code |
| 7 | Whether tokenised prompts are personal data in the provider's hands | Contracts, transfer tools, breach assessment | Assume they are |
| 8 | Delegated-access support in each target source system | Determines how often the weaker service-account mode is needed | Per-connector assessment during onboarding; record as a risk attribute |
| 9 | Works-council / employee-monitoring constraints on analyst-level audit and override analytics | Lawfulness of QA and automation-bias monitoring | Aggregate by default; individual-level views restricted to QA with a documented purpose |
| 10 | External Secrets Operator governance trajectory; Cedar and the other policy engines | Dependency risk on the credential and policy paths | Native broker path primary; OPA behind a port; review annually |
| 11 | FIPS 140-3 and post-quantum requirements of specific regulators | Crypto provider and TLS configuration | Crypto-agile metadata now; validated provider as a deployment option |

---

*Sources are linked inline. Version and licence facts were read from the projects' public repositories and announcements on 2026-12-06 and will age; the dependency audit in [licence-analysis.md](licence-analysis.md) is the maintained record.*
