# 0023. Maximum age for cached signing keys

Status: accepted, 2026-12-06

## Context

`UrlJwks` kept the last good key set when a fetch failed, with no upper bound. A key revoked at the
identity provider would still be trusted for as long as the provider stayed unreachable.

## Decision

The cached key set has a hard maximum age, `max_stale_s`, counted from the last successful fetch.
The default is three times `ttl_s`. `ELLA_JWT_JWKS_MAX_STALE_S` sets it, and a value below `ttl_s`
is a configuration error. Past the limit, `key_for` raises `AuthError("signing keys unavailable")`
and the caller gets 401. A successful fetch makes keys usable again.

The per-window rate limit on refetching for unknown key ids, and the backoff after a failed fetch,
are unchanged. A burst of 1000 unknown ids still causes at most one fetch.

## Consequences

- A long outage at the identity provider now locks users out after the limit, where before it
  never did. The limit is a setting so an operator can choose.
