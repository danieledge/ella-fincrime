# 0008. The rest-json connector

Status: accepted, 2026-12-06

## Context

TM alert feeds and case managers are reached over HTTP and JSON. There is no query language to
parse, so the control is a per-endpoint method and path allow-list plus a check on what comes
back. Some products also implement side effects behind GET ("mark as viewed", lock on open).

## Decision

- Declarative YAML, strict schema. Unknown keys are errors, so a config cannot carry an HTTP
  method or an endpoint kind the connector does not implement. Credentials are secret
  references (`env://`, `file://`) and validation errors do not echo submitted values.
- Egress rules are generated from the config at start: GET and HEAD for each declared list,
  get and permissions endpoint, POST only for a `search` endpoint that has a written reason, and
  POST for the OAuth2 token (and optional introspection) URL. Rules are re-validated through the
  manifest, so a POST without a reason does not load. The request layer is the primary control.
  The connector runs the egress policy, the SSRF check and the body-key check right before the
  transport, and the transport repeats the SSRF check.
- Field extraction uses JMESPath (MIT). It is a specified language with a compliance suite and no
  side effects. JSONPath has no single standard before RFC 9535 and Python implementations
  differ on filters and slices. `jsonpath-ng` (Apache-2.0) was the alternative; one expression
  language is enough.
- OAuth2 client credentials: the token POST is a declared side effect (`oauth2_token_fetch`,
  `oauth2_introspection` when configured), off unless the auth mode asks for it, audited on every
  call, and its egress rule carries a reason. The privilege inspection reads the granted scope
  (token response, or RFC 6749 section 5.1 default to requested scopes) and optionally the
  RFC 7662 response and a configured "who am I" endpoint. Any write, manage, admin, delete,
  update, create, edit or wildcard scope or role is a finding for the privilege gate (ADR 0006),
  not a config error. With nothing to inspect the connector logs and audits
  `privileges unverified`.
- Redirects are never followed. A redirect is refused and audited. Next-page URLs (Link header,
  cursors that carry a URL) are untrusted: they must keep scheme, host and port, stay under the
  base path, and still match an egress rule, or the call is denied and audited.
- SSRF: the host allow-list is in the config, and base_url and token_url hosts must be on it.
  Link-local and cloud metadata addresses are blocked unless `allow_link_local` is set, loopback
  unless `allow_loopback`. TLS verification is on; turning it off is audited as a warning.
- Keys put in a path must start with a letter or digit and contain no `%`, so dot segments,
  encoded slashes and encoded dots cannot be built from a key.
- Every endpoint needs `side_effect_reviewed: true`. A person has checked that the GET does not
  record state. Without it the connector refuses to start and logs `connector.refused`.
- OpenAPI import emits only GET operations. POSTs that look like searches are listed as
  candidates for review and are not enabled. Other write operations go to
  `skipped_write_operations` (the egress deny list). GET operations whose names suggest a side
  effect are held back in `suspect_get_operations`.

## Consequences

- Filters with no declared mapping are applied client-side over at most `max_pages` pages, so a
  search can miss rows beyond that; the result is flagged truncated. Aggregates are computed
  client-side and have the same limit.
- The DNS answer is checked before the call and the HTTP client resolves again at connect, so a
  rebinding answer is not caught. Pin the host in the egress proxy where that matters.
- `side_effect_reviewed` is an attestation, not a proof. A GET that records state defeats the
  read-only claim and only a shadow test against the real system finds it.
- Token POST bodies carry the client secret as a form field. They are not logged by this code,
  but any component that records request bodies would see it.
