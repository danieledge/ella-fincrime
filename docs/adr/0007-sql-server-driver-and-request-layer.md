# 0007. SQL Server connector: driver, session settings and what the validator covers

Status: accepted, 2026-12-06

## Context

The SQL Server connector needs a driver, a way to keep statements read-only, and a stated
position on READ UNCOMMITTED. ADR 0006 sets the privilege policy: a write-capable account
starts only with an administrator's acknowledgement, and the request layer is the main
control.

## Decision

**Driver.** python-tds (MIT, pure Python, no system library) is the default. pyodbc (MIT)
is an optional extra, imported only when `driver: odbc` is configured. pymssql is LGPL and
is not used. The Microsoft ODBC driver that pyodbc needs is proprietary and is not bundled
or installed by us; the operator installs it. Reasons for python-tds first: no operator
install step, and it runs in a plain container. What it lacks: Kerberos and Entra ID
sign-in, and it does TLS only through pyOpenSSL (Apache-2.0), which is not yet a declared
dependency. Until it is, the tds driver needs `allow_plaintext: true`, which is meant for
local test servers only. Firms that need directory sign-in or TLS today use the odbc driver.

**Two checks before the driver, one behind it.**
1. The sqlglot validator (tsql dialect) allows one SELECT or set operation, only
   schema-qualified approved tables, only allow-listed functions, and an integer TOP or
   FETCH, which it caps. It rejects DML and DDL, EXEC, variables, SELECT INTO, temp tables,
   three and four part names, table-valued functions (OPENROWSET, OPENQUERY, OPENDATASOURCE,
   STRING_SPLIT), table hints, OPTION, FOR XML/JSON, NEXT VALUE FOR, TOP PERCENT and GO. A
   set operation is wrapped in `SELECT TOP n * FROM (...)` so the cap applies.
2. The driver gate in the session is a lexical check on the final text that does not use
   sqlglot: starts with SELECT or WITH, no `;`, no comment, ASCII only outside quoted names,
   no banned keyword, no three part name. It is blunt on purpose. It cannot be switched off.
3. Behind both: ApplicationIntent=ReadOnly (python-tds `readonly=True`), `SET LOCK_TIMEOUT`,
   `SET DEADLOCK_PRIORITY LOW`, and a rollback after every statement so nothing is committed.
   ApplicationIntent only routes to a readable secondary in an availability group. It is a
   hint, not a permission, and the docs say so.

The privilege check uses fixed catalogue templates chosen by name (IS_SRVROLEMEMBER,
IS_MEMBER, sys.fn_my_permissions, HAS_PERMS_BY_NAME). It never runs a write. If the
catalogue cannot be read the connector does not start. Introspection uses
INFORMATION_SCHEMA and sys.foreign_keys, sys.partitions (row estimates, no COUNT).

**READ UNCOMMITTED.** Off by default, `read_uncommitted: true` to enable. On: readers do not
block behind writers and do not take shared locks, which matters on a busy transaction
system. Cost: dirty reads, so a row that is later rolled back can appear in evidence, and
rows can be missed or read twice during page splits. Evidence is stored as a snapshot, so a
phantom value would be preserved in the ledger. Use a readable secondary or snapshot
isolation on the source where possible, and turn this on only when a lock wait is the worse
problem. Table hints such as NOLOCK are rejected, so this setting is the only way in.

## Consequences

- sqlglot parses `WAITFOR` and `BULK INSERT` as errors; both are refused as unparseable. A
  dialect gap in sqlglot can only make the validator refuse more, never less, for the
  forms tested, but the corpus is finite. The gate and the account's own grants are there for
  the rest.
- Four part names are refused by both layers. A synonym that points at a linked server is not
  visible to either; that is a source configuration matter.
- A query function that is allow-listed but slow can still hold a connection until the
  timeout. The timeout is the python-tds socket timeout, applied per connection.
- Wire protocol is TDS, not HTTP, so the egress proxy cannot filter by method. The manifest
  declares no egress rules; network policy covers the host and port.
