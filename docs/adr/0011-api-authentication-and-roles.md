# 0011. API authentication, roles and run ownership

Status: accepted, 2026-12-06

## Context

The first API had no authentication, returned raw alert rows, and let anyone read or replay any
run. The automated review of that commit flagged it.

## Decision

- Every route except `/healthz` depends on `current_principal`. `/healthz` is a liveness probe
  that returns nothing sensitive. The schema pages (`/docs`, `/openapi.json`) are off unless
  `ELLA_INSECURE_DEV=1`.
- The service refuses to start with no authentication configured. `ELLA_INSECURE_DEV=1` (exact
  value) lets it start with auth off and every caller an administrator, and logs a critical
  warning and prints one to stderr.
- `Authenticator` is the seam. Shipped: static bearer tokens held as SHA-256 digests in
  `ELLA_API_TOKENS` (`subject:role:sha256hex,...`), compared in constant time against every
  entry; and JWT validation with PyJWT (MIT) against a JWKS, asymmetric algorithms only, `exp`,
  `iss`, `aud` and `sub` required, roles read from a configurable claim and mapped to ELLA roles.
  `UrlJwks` accepts https URLs only.
- Roles are ordered: viewer, investigator, admin. Viewer reads minimised alerts and connector
  health. Investigator also raw alert fields, triage, and its own runs. Admin also anyone's runs
  and connector acknowledgements.
- `/alerts` returns a minimised view by default: identifiers replaced by pseudonyms (valid within
  one response only) and the narrative dropped. `?view=raw` needs investigator; each raw read is
  audited with who and how many rows (`alerts.raw_read`), and refusals as `alerts.raw_denied`.
- Runs record their creator. Reading or replaying a run needs being its creator or an admin;
  anyone else gets 404, the same as a missing run, so run ids cannot be probed. Runs from before
  this change have no owner and are admin-only.
- Replay catches `TriageError` and returns 422 with an audit event, instead of a 500.

## Consequences

Static tokens are for a single-team or evaluation deployment. Rotating one means changing the
env var and restarting. There is no per-token expiry. Token digests are not salted; tokens are
expected to be long random strings, not passwords.

JWKS is fetched without a pinned address, so a DNS answer that changes between lookups is not
caught.
