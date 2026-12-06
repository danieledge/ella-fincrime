# 0012. Tool call budget per invocation; shared SDK additions for network connectors

Status: accepted, 2026-12-06

## Context

`ToolRuntime` counted tool calls in a dict keyed by run id, per process. A replay or a retry of
the same run id reused the counter, so it could be starved by earlier calls, and the dict only
grew.

## Decision

- The budget is held by an invocation. `ToolRuntime.invocation(run_id)` opens a fresh counter in
  a context variable and drops it on exit, including on error. `run_triage` wraps the graph in
  it, so each triage and each replay starts at zero and two invocations never share a counter.
  Calls made outside any invocation still use a per-run-id counter, for direct use of the
  runtime.
- The SDK gains what the network connectors share: secret references (`env://`, `file://`) and a
  masked `Secret` type; `HttpAuth` (basic, bearer, API key, Elasticsearch API key) with
  validation errors that do not echo input; `SsrfPolicy` (host allow-list, link-local, metadata,
  loopback and multicast blocked); `HttpxTransport` (TLS verify on, timeout, response size cap,
  no redirects, errors without URLs); manifest `reason` on POST rules and `default_enabled`
  false on side effects; `check_connector`; the privilege gate (ADR 0006).

## Consequences

`HttpRequest.body` and headers are excluded from `repr`, so a logged request cannot leak a token.
The SSRF check resolves the host before the request and the client resolves it again at connect;
a DNS answer that changes in between is not caught.
