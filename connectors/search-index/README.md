# search-index

Read-only connector for Elasticsearch and OpenSearch. One connector; the product is detected.
No official client is used (each refuses the other product). See docs/adr/0010 and 0006.

## Config

```yaml
base_url: https://search.internal.example:9200
indices: [alerts-*, transactions-*]      # scope; lowercase, * only, never "*" alone
auth:
  mode: basic                            # none | basic | bearer | api_key | es_api_key
  username: ella_reader
  password_ref: env://ELLA_SEARCH_PASSWORD   # references only; a literal is refused
verify_tls: true
ca_bundle: null
side_effects_enabled: []                 # ["pit"] turns on point in time (declared side effect)
tiebreaker_field: _id                    # Elasticsearch 8: a unique keyword field instead
attest_read_only: false                  # see below
role_definitions: {}                     # OpenSearch: exported role definitions
```

## What the account needs

Read on the scope plus the metadata calls discovery uses. On OpenSearch the built-in `readall`
role is not enough (it cannot read the root document or mappings). A working role:

```json
{ "cluster_permissions": ["cluster_composite_ops_ro", "cluster:monitor/main"],
  "index_permissions": [{ "index_patterns": ["alerts-*", "transactions-*"],
    "allowed_actions": ["read", "indices:admin/mappings/get", "indices:admin/get",
                        "indices:admin/aliases/get", "indices:monitor/stats"] }] }
```

A non-admin cannot read its own role definition on OpenSearch, so give the same JSON in
`role_definitions` (keyed by role name) or the privilege check reports "cannot verify", which
an administrator has to acknowledge. On Elasticsearch the check uses `_has_privileges`.

## What it sends

GET and HEAD for metadata. POST only to `_search`, `_count`, `_msearch`, `_has_privileges`, and
(if enabled) point-in-time open. Never PUT, PATCH or DELETE. Request bodies are built from typed
requests and validated before they are sent; scripts and anything unknown are refused.

## Tests

`uv run pytest connectors/search-index` runs against an in-process fake cluster. The optional
integration test starts a real OpenSearch container: `uv run pytest -m integration connectors/search-index`.
It needs docker, about 1.5 GB of memory and the `opensearchproject/opensearch:2.19.0` image.

`introspect(connector)` returns the schema picture for the self-discovery profiler.
`ella_connector_search_index.demo` shapes the synthetic world as indices for the demo.
