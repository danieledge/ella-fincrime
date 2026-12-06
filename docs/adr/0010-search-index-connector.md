# 0010. Search-index connector: own client, no cursor close, scope by pattern

Status: accepted, 2026-12-06

## Context

One connector has to serve Elasticsearch and OpenSearch. The official Python clients check the
server product and refuse the other one, so a single connector cannot use both.

## Decision

- A thin client of our own on httpx, built on the SDK's `ReadOnlyHttpClient`. httpx is
  BSD-3-Clause. The product is detected from `GET /` (`version.distribution`), or from the
  security plugin's account endpoint when a read-only role cannot read `/`.
- Egress rules live in the connector manifest, per method and path pattern. GET and HEAD for
  metadata. POST only for `_search`, `_count`, `_msearch`, and `_security/user/_has_privileges`,
  each with a written reason. Index segments in paths cannot contain `%`, so no encoded slash
  survives.
- Every request body goes through an allow-list validator (`dsl.py`) that rejects scripts,
  runtime mappings, templates, term lookups, regular expressions, leading wildcards and any
  query or aggregation type it does not know. It runs in the connector, right before the wire.
  The tightened copy it returns is what is sent.
- Index scope is a list of lowercase patterns. A requested pattern is allowed only if every name
  it could expand to is covered (`alerts-2026-*` inside `alerts-*`, `alerts*` not). Hits are also
  checked against scope, including backing indices of data streams, because an alias can point
  outside it.
- Paging uses `search_after` by default. It needs a unique sort key: `_id` on OpenSearch; on
  Elasticsearch 8 sorting on `_id` is off by default, so the config names a unique keyword field
  (`tiebreaker_field`) or point in time is enabled.
- Point in time is a declared side effect, off by default, enabled per instance. Keep-alive is
  capped at one minute. **No DELETE is ever sent**, so a point in time is released by its
  keep-alive expiring, not by an explicit close. This departs from the usual advice to close
  cursors; the alternative was a DELETE exception in the egress guard, which the guard
  deliberately does not have. Scroll is not implemented for the same reason.
- Privilege check. Elasticsearch: `_has_privileges` with a fixed body listing write-type cluster
  and index privileges on the scope. OpenSearch has no equivalent for index privileges, so the
  account's role names are read; known read-only built-ins pass; for other roles the definition
  is read if the account may, or taken from `role_definitions` supplied by an administrator, and
  every action must be on a read allow-list. Anything unreadable becomes a finding ("cannot
  verify"). An unsecured cluster is the same. `attest_read_only` turns that finding off.
- The real OpenSearch run showed that the built-in `readall` role cannot read the root document
  or mappings, so discovery needs a role that also grants the metadata reads. The README and the
  integration test use one.
- Credentials are secret references only (`env://`, `file://`). Plain http needs an explicit
  flag, meant for a local container.

## Consequences

The connector has a fake cluster (`testing.py`) for default tests, so the demo can run triage
over the index with no network. Loading data needs a separate writer; the repo has one, in the
optional integration test only.
