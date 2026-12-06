# 0005. How the three read-only layers apply to SQLite and typed queries

Status: accepted, 2026-12-06

## Context

The design assumes a database role whose grants can be inspected ("verified by inspecting
grants without attempting a write"). SQLite has no roles. PLAN.md section 4, row 7, says the
model gets no free-form SQL, only a typed query specification compiled by code.

## Decision

- Layer (a), driver: open with `mode=ro` in the URI, set `PRAGMA query_only`, and install an
  authorizer that allows only SELECT-class actions and a short list of describe pragmas. The
  privilege check, run before use and without attempting a write, looks for write permission
  bits on the data file and for `query_only` being off. Either one makes the connector refuse to
  start and logs `connector.refused`. Permission bits are used rather than `os.access` so the
  check gives the same answer when run as root in a container.
- Layer (b), validator: sqlglot (MIT) parses with the SQLite dialect and the validator allows
  one SELECT or set operation, rejects every DML, DDL, PRAGMA, ATTACH, `INTO` and lock node
  anywhere in the tree, checks tables against the approved datasets, checks every function against
  an allow-list, requires an integer-literal LIMIT or injects one, and returns SQL regenerated
  from the tree. Row cap is the LIMIT plus a fetch cap. Time cap is a progress handler.
- The typed request compiler sits in front of the validator and does not replace it. Compiled SQL
  uses bound parameters, quoted identifiers taken from the dataset's own column list, and a fixed
  alias pattern. The validator still runs on every compiled statement.
- Layer (c), protocol: see ADR 0001.
- File-drop has no SQL. Its read-only property is the interface plus read-only file opens and a
  check that every resolved path stays inside the drop directory.
- The egress guard is a separate helper for HTTP connectors. No HTTP connector exists yet, so it
  is tested with a recording transport and has no default transport.

## Consequences

sqlglot did not parse some statements (`VACUUM`, `REPLACE`, some `ALTER`) and returned a
generic command node; the validator rejects those, which is the intended direction.
`strftime` maps to a different function name inside sqlglot and is left off the allow-list.
