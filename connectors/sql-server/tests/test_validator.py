from __future__ import annotations

import pytest
from ella_connector_sdk import SqlRejected
from ella_connector_sql_server import validate_tsql_select

TABLES = {"dbo.transactions", "dbo.customers"}


def ok(sql: str, max_rows: int = 1001) -> str:
    return validate_tsql_select(sql, allowed_tables=TABLES, max_rows=max_rows)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM dbo.transactions",
        "SELECT account_id, SUM(amount) AS t FROM dbo.transactions WHERE ts >= ? GROUP BY account_id",
        "WITH x AS (SELECT * FROM dbo.transactions) SELECT COUNT(*) FROM x",
        "SELECT a FROM dbo.transactions UNION SELECT a FROM dbo.customers",
        "SELECT * FROM dbo.transactions WHERE a IN (SELECT a FROM dbo.customers)",
        "SELECT * FROM [dbo].[Transactions];",
        "SELECT ISNULL(a, 0), LEN(b), DATEPART(year, d), CAST(c AS int) FROM dbo.customers",
        "SELECT a FROM dbo.customers ORDER BY a OFFSET 0 ROWS FETCH NEXT 10 ROWS ONLY",
    ],
)
def test_reads_pass(sql: str) -> None:
    assert ok(sql).upper().startswith(("SELECT", "WITH"))


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO dbo.customers (a) VALUES (1)",
        "UPDATE dbo.customers SET a = 1",
        "DELETE FROM dbo.customers",
        "MERGE dbo.customers AS t USING dbo.transactions AS s ON 1=1 WHEN MATCHED THEN DELETE",
        "TRUNCATE TABLE dbo.customers",
        "DROP TABLE dbo.customers",
        "CREATE TABLE dbo.evil (a int)",
        "ALTER TABLE dbo.customers ADD evil int",
        "EXEC sp_who",
        "EXEC('SELECT 1')",
        "EXECUTE xp_cmdshell 'dir'",
        "SELECT sp_who()",
        "SELECT * FROM OPENROWSET('SQLNCLI', 'x', 'SELECT 1')",
        "SELECT * FROM OPENQUERY(srv, 'SELECT 1')",
        "SELECT * FROM OPENDATASOURCE('SQLNCLI', 'x').db.dbo.t",
        "BULK INSERT dbo.customers FROM 'f.csv'",
        "SELECT * INTO dbo.copy FROM dbo.customers",
        "SELECT * INTO #t FROM dbo.customers",
        "SELECT * FROM srv.db.dbo.customers",
        "SELECT * FROM db.dbo.customers",
        "SELECT * FROM #t",
        "SELECT * FROM ##t",
        "WAITFOR DELAY '00:00:30'",
        "SELECT 1; WAITFOR DELAY '00:00:30'",
        "SELECT 1; SELECT 2",
        "SELECT 1\nGO\nSELECT 2",
        "SELECT 1\ngo 5",
        "DECLARE @a int = 1",
        "SELECT @@version",
        "SELECT @a",
        "WITH x AS (SELECT 1 a) DELETE FROM dbo.customers",
        "SELECT * FROM sys.objects",
        "SELECT * FROM customers",
        "SELECT * FROM dbo.customers WITH (UPDLOCK)",
        "SELECT * FROM dbo.customers WITH (NOLOCK)",
        "SELECT * FROM dbo.customers OPTION (MAXDOP 1)",
        "SELECT * FROM dbo.customers FOR XML AUTO",
        "SELECT dbo.f(1) FROM dbo.customers",
        "SELECT NEXT VALUE FOR dbo.s",
        "SELECT TOP 5 PERCENT * FROM dbo.customers",
        "SELECT * FROM dbo.customers CROSS APPLY fn(1)",
        "SELECT * FROM STRING_SPLIT('a,b', ',')",
        "SELECT OBJECT_ID('x')",
        "USE master",
        "GRANT ALL ON dbo.customers TO public",
        "SELECT 'a' " + "x" * 25_000,
    ],
)
def test_everything_else_is_rejected(sql: str) -> None:
    with pytest.raises(SqlRejected):
        ok(sql)


def test_limits_are_injected_and_tightened() -> None:
    assert ok("SELECT a FROM dbo.customers", 50) == "SELECT TOP 50 a FROM dbo.customers"
    assert ok("SELECT TOP 5000 a FROM dbo.customers", 50) == "SELECT TOP 50 a FROM dbo.customers"
    assert ok("SELECT TOP 5 a FROM dbo.customers", 50) == "SELECT TOP 5 a FROM dbo.customers"
    out = ok("SELECT a FROM dbo.customers ORDER BY a OFFSET 0 ROWS FETCH NEXT 9999 ROWS ONLY", 50)
    assert "FETCH NEXT 50 ROWS" in out
    with pytest.raises(SqlRejected):
        ok("SELECT a FROM dbo.customers ORDER BY a OFFSET 3 ROWS")


def test_set_operations_are_wrapped_so_the_cap_applies() -> None:
    out = ok("SELECT a FROM dbo.customers UNION SELECT a FROM dbo.transactions", 50)
    assert out.startswith("SELECT TOP 50 * FROM (")


def test_comments_are_stripped() -> None:
    out = ok("SELECT a /* hi */ FROM dbo.customers -- there")
    assert "hi" not in out and "there" not in out


def test_table_names_are_case_insensitive_but_still_checked() -> None:
    assert ok("SELECT 1 FROM DBO.CUSTOMERS")
    with pytest.raises(SqlRejected):
        ok("SELECT 1 FROM dbo.Other")
