# 0009. MCP bridge: default-deny allow-list keyed by server, tool and schema hash

Status: accepted, 2026-12-06

## Context

A firm's MCP servers publish tool names, descriptions, annotations and results. All of it is
text written by someone else, and tool descriptions are a known injection route. Annotations
such as `readOnlyHint` are self-reported by the server.

## Decision

- A tool is callable only if an operator-approved entry matches its server, its exact name and
  the SHA-256 of the canonical JSON of its input schema (sorted keys, compact separators).
  Everything else is invisible; the audit log records a count of hidden tools, not their names.
- A listed tool whose hash differs is quarantined and logged as `mcp.schema_changed` (approved
  and current hashes only). It stays unusable until the operator approves the new hash.
- The model sees the operator's `description`. Server descriptions, titles and annotations are
  never passed on. Free-text keys are stripped from schemas before they are shown.
- `reads_only` is the operator's attestation and the operator takes responsibility for it.
  `readOnlyHint` is advisory and never sufficient on its own; a server saying `destructiveHint`
  or `readOnlyHint: false`, a write-like tool name, or a missing attestation is a privilege
  finding that needs an administrator's acknowledgement (ADR 0006).
- Arguments come from typed `eq` filters and are validated with jsonschema against the pinned
  schema, with `additionalProperties` false unless the schema says otherwise.
- Checks run inside the connector right before the session call: allow-list lookup, hash,
  arguments, and `check_outgoing` for the JSON-RPC method. Two more layers repeat the name
  checks: a guarded session wrapper, and a filter on the SDK's write stream that refuses any
  method other than initialize, ping, tools/list, tools/call (approved names) and
  resources/read (approved URIs). The session interface has no prompt, sampling or
  subscription call at all.
- Server-initiated sampling, elicitation and roots requests are answered with an error and
  logged. Resources and prompts are ignored except exact, allow-listed resource reads.
- stdio: the command is operator configuration, absolute or resolved only in operator-given
  directories, started without a shell with a fixed argument list. The child environment is
  rebuilt: the MCP SDK's default variables are overwritten with fixed values and only named
  pass-throughs, fixed values and secret references are added.
- HTTP: host allow-list, SSRF policy, egress rule per endpoint (POST justified in the
  manifest), TLS verification cannot be disabled, redirects not followed, credentials by
  secret reference.
- Results are rows with `kind`, `source` and `untrusted_content`, capped per entry.
- `McpMetadataProvider` lists approved tools and stripped schemas for TM knowledge onboarding
  and cannot call anything.

## Consequences

- A wrong attestation is the operator's risk: a tool approved as read-only that writes will
  write. The bridge cannot detect that.
- The hash catches schema changes, not changed server behaviour behind the same schema.
- Result text can still contain instructions. It is data for the evidence ledger and goes
  through the same leak and citation checks as other source rows.
- The HTTP response size is capped only after the SDK has buffered a message; a hostile server
  can make the client hold one large message before the cap applies.
- The DNS rebinding gap documented in the SDK's `netguard` applies to HTTP servers.
