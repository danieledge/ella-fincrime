# sql-server connector

Read-only access to Microsoft SQL Server through the four connector verbs. Synthetic data
only in this repository.

## Drivers

- `tds` (default): python-tds, MIT, pure Python. TLS needs pyOpenSSL, which is not a declared
  dependency yet; until it is, set `allow_plaintext: true` for local test servers only.
- `odbc`: pyodbc, MIT, installed with the `odbc` extra. It also needs an ODBC driver on the
  host (for example "ODBC Driver 18 for SQL Server"). The operator installs that driver; we
  do not bundle it, and it has its own licence terms.

See docs/adr/0007.

## Config

Credentials are secret references only. A literal in `password_ref` is refused and not echoed.

```yaml
host: sql.internal.example
port: 1433
database: investigations
username: ella_ro
password_ref: env://ELLA_SQL_PASSWORD      # or file:///run/secrets/ella_sql
tls_cafile: /etc/ssl/ella/sql-ca.pem
timeout_s: 15
max_rows: 1000
lock_timeout_ms: 2000
read_uncommitted: false                    # see ADR 0007 before changing
datasets:
  customers:    { schema: dbo, table: customers,    key: customer_id }
  transactions: { schema: dbo, table: transactions, key: txn_id }
```

Only the listed tables can be queried. Tables must be schema-qualified in any statement.

## Account for the source owner to create

Run by the database owner, not by ELLA. Adjust names.

```sql
CREATE LOGIN ella_ro WITH PASSWORD = '<from the secret manager>', CHECK_POLICY = ON;
CREATE USER ella_ro FOR LOGIN ella_ro;
GRANT SELECT ON dbo.customers TO ella_ro;
GRANT SELECT ON dbo.transactions TO ella_ro;
-- no role memberships, no INSERT/UPDATE/DELETE/ALTER/CONTROL, no EXECUTE
```

Prefer a readable secondary (the connector sets ApplicationIntent=ReadOnly) over the primary.

## Privilege check

At connect, and on `recheck()`, the connector reads its own roles and permissions from the
catalogue and never tries a write. Findings look like `role db_owner` or
`INSERT on dbo.customers`. A write-capable account starts only if an administrator has
acknowledged exactly that set (docs/adr/0006). `status` carries the warning while it is true.
If the catalogue cannot be read, the connector does not start.

## Schema introspection

`introspect_schema(connector)` returns columns, types, nullability, primary keys, foreign
keys and row estimates (from sys.partitions) as `SchemaProfileInput`.

## Tests

- `uv run pytest connectors/sql-server`: validator, contract, privilege and evasion tests with
  an in-process fake. No network.
- `uv run pytest -m integration connectors/sql-server`: starts a SQL Server 2022 container
  (`ella-it-mssql`, port 11433, password made up per run), needs docker and about 2 GB of RAM.
