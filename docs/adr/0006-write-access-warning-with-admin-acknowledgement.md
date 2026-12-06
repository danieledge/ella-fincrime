# 0006. Write access on a source account is a warning an administrator can acknowledge

Status: accepted, 2026-12-06. Replaces the earlier rule, in PLAN.md section 6 and in
docs/self-discovery.md, that a connector refuses to proceed when its account can write.

## Context

The first design refused to start on any detected write privilege and offered no override. The
owner changed that. Real accounts are often over-privileged and cannot always be fixed quickly,
and a hard refusal pushes people toward workarounds nobody can see. The defence that matters
is the request layer: every statement, query body, HTTP call or tool call that an agent can
cause to be sent is checked in the connector, right before the wire, and refused if it is not a
read.

## Decision

- The privilege check still runs at connect and never mutates anything. Its result is a
  structured finding (`PrivilegeFinding`: severity `warn`, the privileges found, per object
  where the source reports them).
- A connector proceeds only if there is no finding, or an administrator has acknowledged
  exactly this finding for this connector instance and the acknowledgement has not expired.
  Otherwise it raises `WriteCapabilityDetected`, carrying the finding, and every verb fails
  closed.
- An acknowledgement is admin-only (role check), per connector instance, and records who, when,
  the exact privileges, a mandatory reason and an expiry (default 90 days, configurable). It is
  written to the audit log (`connector.privilege_acknowledged`). It is bound to a fingerprint of
  the privilege set, so a new write privilege voids it and the warning returns.
- The check re-runs on a schedule (API default 15 minutes) and on every reconnect. A failing
  recheck blocks the connector.
- Acknowledging does not hide the warning. `PrivilegeStatus` (state, banner "account has write
  access, acknowledged by X on date", expiry, reason) is exposed by every connector as `status`,
  returned by `GET /connectors` for the status strip, and logged at warn level on each connect.
- Where the engine allows it a read-only intent is requested regardless of privileges
  (`ApplicationIntent=ReadOnly`, read-only open modes, no cursor or refresh options).
- The connector protocol gains two lifecycle members, `status` and `recheck`. They are not
  verbs and carry no payload for a source.
- Tests: `check_privilege_contract` in the SDK test kit runs scenarios (a) to (f) (blocked until
  acknowledged, proceeds after and the warning stays visible, a changed privilege set voids it,
  non-admins cannot acknowledge, expiry) and every connector calls it. Each connector also runs
  an evasion battery (DML, DDL, EXEC, script DSL, writes to write endpoints, unlisted tools,
  comment, encoding, stacked-statement and Unicode tricks) against an acknowledged write-capable
  account and asserts, with a recording fake of the wire, that nothing reached it and each
  attempt was logged.

## Consequences

An acknowledged connector is only as safe as its validators. That is why they are tested hard
and why a second layer sits behind each one (driver mode, egress allow-list, the missing write
verbs). Residual risk is unchanged: reads that change state in the source, and a validator gap.

Constructing a blocked connector must not take the service down, or nobody could acknowledge
anything through the API. The API wraps each connector so a blocked one reports its finding and
retries on `recheck`.

Where a source offers no way to inspect an account (a bare API key, an MCP server) the status
says `verified: false` instead of implying read-only. A source that cannot be inspected raises a
finding only if its own configuration shows write capability.

The Phase 0 file and SQLite connectors treat write permission bits on their data files as the
finding, so the synthetic files are now written read-only.
