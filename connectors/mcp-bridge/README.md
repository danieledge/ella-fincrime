# mcp-bridge

Lets ELLA read from MCP servers a firm already runs. Default deny: nothing a server offers is
visible or callable until an operator approves it by name and schema hash.

## Allow-list example

```yaml
servers:
  - id: case-notes
    transport: stdio
    command: /opt/mcp/case-notes-server      # absolute, or a bare name plus search_dirs
    args: ["--read-only"]
    env_passthrough: []                       # names only; everything else is scrubbed
    env_refs:
      API_TOKEN: env://CASE_NOTES_TOKEN       # references, never values
  - id: kyc
    transport: streamable_http
    url: https://mcp.internal.example/mcp
    auth: { mode: bearer, token_ref: env://KYC_MCP_TOKEN }
tools:
  - server: case-notes
    tool: lookup_entity
    schema_sha256: "<sha256 of the canonical input schema, see below>"
    description: "Look up one entity by id. Returns the stored profile."   # shown to the model
    reads_only: true                          # your attestation, and your responsibility
    attested_by: "J. Doe, MLRO office"
    attested_at: "2026-12-01"
    max_result_bytes: 64000
resources:
  - server: case-notes
    name: policies
    uris: ["file:///docs/policy.txt"]         # exact URIs only
    description: "Policy text."
    reads_only: true
    attested_by: "J. Doe"
    attested_at: "2026-12-01"
```

Get the hash with `ella_connector_mcp_bridge.schema_sha256(tool.inputSchema)` after you have
read the schema yourself. A changed schema quarantines the tool until you approve the new hash.

## What the model sees

Only your `description`. Server descriptions, titles and annotations are never shown.
Results come back as rows with `kind: mcp_tool_result` and `untrusted_content`; they are data
for the evidence ledger, never instructions.

## Notes

- Unlisted tools are invisible. The audit log records only a count.
- A tool name that looks like a write, a missing read-only attestation, or a server annotation
  of `destructiveHint` or `readOnlyHint: false` is a privilege finding: an administrator must
  acknowledge it before the tool is usable (see ADR 0006).
- Prompts, sampling, elicitation and roots are never sent or answered. Resource reads work only
  for URIs listed above.
- `McpMetadataProvider(connector).list_approved_tools()` returns approved tools and their
  schemas for TM knowledge onboarding, and cannot call anything.
- Tests: `pytest connectors/mcp-bridge`. The streamable HTTP test against a loopback server is
  marked `integration`: `pytest connectors/mcp-bridge -m integration`.
