# rest-json connector

Read-only connector for JSON-over-HTTP systems such as a TM alert feed or a case manager.
Verbs: describe, search, get, aggregate. Configuration is YAML; see ADR 0008.

```yaml
instance: tm-alerts
base_url: https://tm.example.test/api
allowed_hosts: [tm.example.test, auth.test]   # base_url and token_url hosts must be listed
auth:
  mode: oauth2_client_credentials             # or none, basic, bearer, api_key, es_api_key
  token_url: https://auth.test/oauth/token
  client_id: ella-reader
  client_secret_ref: env://TM_CLIENT_SECRET   # references only, never values
  scopes: [alerts.read]
rate_limit: {requests_per_second: 5, burst: 5}
retry: {max_attempts: 3, base_delay_s: 0.5, max_delay_s: 10}
permissions:                                  # optional "who am I" read, checked for write roles
  path: /whoami
  roles_path: user.roles
  side_effect_reviewed: true
datasets:
  alerts:
    key: alert_id
    fields:
      alert_id: id                            # name: JMESPath relative to a row
      customer_id: customer
      amount: {path: amount, type: number}
    list:
      path: /alerts
      rows_path: items
      query: {customer_id: customer}          # equality filters pushed to the source
      pagination: {style: link_header, page_size: 100, max_pages: 10}
      side_effect_reviewed: true              # required: a GET can mark a record as viewed
    get: {path: "/alerts/{key}", side_effect_reviewed: true}
    search:                                   # optional named search, the only POST allowed
      path: /alerts/search
      reason: "body is a filter; the server returns rows and records nothing"
      body: {customer_id: customer}
      side_effect_reviewed: true
```

Filters with no mapping are applied in the connector over the pages fetched. Every filter is
applied again after fetch, so a source that ignores a parameter cannot widen the result.
Aggregates are computed in the connector over at most `max_rows` rows and flagged truncated
when more existed.

Draft a config from an OpenAPI 3 document (GET operations only):

    python -m ella_connector_rest_json.openapi spec.json > draft.yaml

Tests: `uv run pytest connectors/rest-json`. The local-server test runs with
`uv run pytest connectors/rest-json -m integration`.
