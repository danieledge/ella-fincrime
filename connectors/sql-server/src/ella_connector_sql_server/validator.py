"""T-SQL validator. Allows exactly one SELECT-shaped statement and nothing else.

Same approach as the SDK's `validate_select`, with the tsql dialect and the T-SQL ways of
doing things that a plain SELECT should not do: EXEC, linked servers, OPENROWSET and
friends, SELECT INTO, temp tables, variables, table hints, FOR XML/JSON, sequences.

Allow-list based. Anything that does not parse is refused. The caller gets back SQL
regenerated from the tree, without comments, with a row cap, so what runs is what was
checked. Parsing is sqlglot's, not the server's: where sqlglot reads a statement
differently from SQL Server, the query is more likely refused than let through, but the
driver gate and the database role are there for the cases this misses.
"""

from __future__ import annotations

import re

import sqlglot
from ella_connector_sdk import SqlRejected
from sqlglot import exp
from sqlglot.errors import SqlglotError

DIALECT = "tsql"
MAX_SQL_CHARS = 20_000
_GO_LINE = re.compile(r"^\s*GO\b", re.IGNORECASE | re.MULTILINE)

ALLOWED_FUNCTIONS: frozenset[str] = frozenset(
    {
        "COUNT",
        "SUM",
        "AVG",
        "MIN",
        "MAX",
        "ABS",
        "ROUND",
        "LOWER",
        "UPPER",
        "LENGTH",
        "COALESCE",
        "NULLIF",
        "SUBSTRING",
        "TRIM",
        "LTRIM",
        "RTRIM",
        "CAST",
        "TRY_CAST",
        "CONVERT",
        "CASE",
        "IF",
        "CONCAT",
        "YEAR",
        "MONTH",
        "DAY",
        "EXTRACT",
        "DATE_ADD",
        "DATEDIFF",
        "TS_OR_DS_TO_DATE",
        "CURRENT_TIMESTAMP",
    }
)

_BANNED_NAMES = (
    "Insert",
    "Update",
    "Delete",
    "Merge",
    "Create",
    "Drop",
    "Alter",
    "AlterTable",
    "Command",
    "Execute",
    "ExecuteSql",
    "Declare",
    "DeclareItem",
    "Into",
    "Lock",
    "Set",
    "Transaction",
    "Commit",
    "Rollback",
    "Copy",
    "LoadData",
    "Use",
    "TruncateTable",
    "Grant",
    "Analyze",
    "NextValueFor",
    "Parameter",
    "SessionParameter",
    "Kill",
    "Pragma",
    "Attach",
    "Detach",
)
_BANNED: tuple[type[exp.Expression], ...] = tuple(
    getattr(exp, n) for n in _BANNED_NAMES if hasattr(exp, n)
)


def _check_limit_node(limit: exp.Expression | None, max_rows: int) -> bool:
    """Tighten TOP / FETCH in place. Returns True if a usable limit is now present."""
    if limit is None:
        return False
    if isinstance(limit, exp.Limit):
        opts = limit.args.get("limit_options")
        if opts is not None and opts.args.get("percent"):
            raise SqlRejected("TOP ... PERCENT is not allowed")
        lit = limit.expression
        if isinstance(lit, exp.Paren):
            lit = lit.this
        if not (isinstance(lit, exp.Literal) and lit.is_int):
            raise SqlRejected("TOP must be an integer literal")
        if int(lit.this) > max_rows:
            limit.set("expression", exp.Literal.number(max_rows))
        return True
    if isinstance(limit, exp.Fetch):
        opts = limit.args.get("limit_options")
        if opts is not None and opts.args.get("percent"):
            raise SqlRejected("FETCH ... PERCENT is not allowed")
        lit = limit.args.get("count")
        if not (isinstance(lit, exp.Literal) and lit.is_int):
            raise SqlRejected("FETCH count must be an integer literal")
        if int(lit.this) > max_rows:
            limit.set("count", exp.Literal.number(max_rows))
        return True
    raise SqlRejected("unsupported row limit form")


def validate_tsql_select(
    sql: str,
    *,
    allowed_tables: frozenset[str] | set[str],
    max_rows: int,
    allowed_functions: frozenset[str] = ALLOWED_FUNCTIONS,
) -> str:
    """Return the regenerated, row-capped T-SQL, or raise SqlRejected.

    `allowed_tables` holds `schema.table` names. A table must be schema-qualified to be
    accepted; only a CTE name may appear bare.
    """
    if len(sql) > MAX_SQL_CHARS:
        raise SqlRejected("statement is too long")
    if _GO_LINE.search(sql):
        raise SqlRejected("GO is a client batch separator, not a statement")
    try:
        parsed = [s for s in sqlglot.parse(sql, dialect=DIALECT) if s is not None]
    except SqlglotError as e:
        raise SqlRejected(f"does not parse: {type(e).__name__}") from e
    if len(parsed) != 1:
        raise SqlRejected(f"expected one statement, found {len(parsed)}")
    root = parsed[0]
    if not isinstance(root, exp.Select | exp.SetOperation):
        raise SqlRejected(f"only SELECT is allowed, found {type(root).__name__}")

    for node in root.walk():
        if isinstance(node, _BANNED):
            raise SqlRejected(f"{type(node).__name__} is not allowed")
        if isinstance(node, exp.Identifier) and (
            node.args.get("temporary") or node.args.get("global_")
        ):
            raise SqlRejected("temp tables are not allowed")
        if isinstance(node, exp.Identifier) and node.name.startswith(("#", "@")):
            raise SqlRejected("temp tables and variables are not allowed")
        if isinstance(node, exp.Select):
            for arg in ("for_", "options", "locks"):
                if node.args.get(arg):
                    raise SqlRejected(f"{arg.rstrip('_').upper()} clause is not allowed")
        if isinstance(node, exp.Dot) and isinstance(node.expression, exp.Func):
            raise SqlRejected("qualified function calls are not allowed")

    wanted = {t.lower() for t in allowed_tables}
    ctes = {c.alias.lower() for c in root.find_all(exp.CTE)}
    for table in root.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            raise SqlRejected("linked-server names and table-valued functions are not allowed")
        if table.args.get("catalog"):
            raise SqlRejected("three and four part names are not allowed")
        if table.args.get("hints"):
            raise SqlRejected("table hints are not allowed")
        db = table.args.get("db")
        if db is None:
            if table.name.lower() not in ctes:
                raise SqlRejected(f"table {table.name!r} must be schema-qualified")
            continue
        qualified = f"{db.name}.{table.name}".lower()
        if qualified not in wanted:
            raise SqlRejected(f"table {db.name}.{table.name} is not an approved dataset")

    allowed = {f.upper() for f in allowed_functions}
    for fn in root.find_all(exp.Func):
        if isinstance(fn, exp.Connector):
            continue
        name = (fn.name if isinstance(fn, exp.Anonymous) else fn.sql_name()).upper()
        if name not in allowed:
            raise SqlRejected(f"function {name} is not on the allow-list")

    if isinstance(root, exp.SetOperation):
        if _any_limit_inside(root):
            raise SqlRejected("TOP inside a set operation is not supported")
        root = exp.select("*").from_(root.subquery("_ella")).limit(max_rows)
    else:
        if root.args.get("offset") and not isinstance(root.args.get("limit"), exp.Fetch):
            raise SqlRejected("OFFSET needs FETCH")
        if not _check_limit_node(root.args.get("limit"), max_rows):
            root.limit(max_rows, copy=False)
    return root.sql(dialect=DIALECT, comments=False)


def _any_limit_inside(node: exp.Expression) -> bool:
    return any(s.args.get("limit") for s in node.find_all(exp.Select))
