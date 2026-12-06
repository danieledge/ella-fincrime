# 0092. SQL Server catalogue, synonyms, column grants and write grants

Status: accepted, 2026-12-06

## Context

Real SQL Server catalogues differ from INFORMATION_SCHEMA as a fake presents it.

## Decision

- Synonyms are not in INFORMATION_SCHEMA. The connector resolves a synonym through `sys.synonyms`, then reads columns, key, foreign keys and row estimate from the target.
- INFORMATION_SCHEMA.COLUMNS lists columns the login may not select. Each column is checked with `HAS_PERMS_BY_NAME`; unselectable columns are left out of the snapshot and named in its gaps, and are never requested.
- A login with no selectable column on an object is refused for that object with the reason.
- The write-capability check also reads `sys.database_permissions` for INSERT, UPDATE, DELETE, ALTER and CONTROL on objects outside the configured scope, including grants that arrive through a role. A write grant on a table behind a view counts.
- `search` and `aggregate` accept a predicate. It is compiled to T-SQL with bracketed names checked against the real columns, bound values, and `Related` as an `IN` sub-select restricted to configured datasets. Aggregate still refuses `order_by`.
- Decimal results become floats only when no precision is lost, otherwise strings. A `decimal(38,10)` value otherwise loses digits.

## Consequences

Seven logins were tried: read-only, db_datawriter, INSERT on a table behind the view, a custom role with INSERT on a schema, column-level deny, no visible columns, and sysadmin. All write-capable ones block until acknowledged and then proceed with the warning visible.
