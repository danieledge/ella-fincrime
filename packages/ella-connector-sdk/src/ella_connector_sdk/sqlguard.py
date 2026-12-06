"""SQL validator. Allows exactly one SELECT-shaped statement and nothing else.

Allow-list based: anything not recognised is rejected, and anything that does not parse
is rejected. The caller gets back SQL regenerated from the parsed tree, with comments
removed and the row limit tightened, so what runs is what was validated.

sqlglot is a general transpiler, not a reference parser for SQLite. Where it cannot parse
something legitimate the query is refused. That is the intended failure direction.
"""

from __future__ import annotations

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from .errors import SqlRejected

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
        "IFNULL",
        "NULLIF",
        "SUBSTRING",
        "SUBSTR",
        "TRIM",
        "CAST",
        "CASE",
        "IF",
        "DATE",
        "STRFTIME",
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
    "Pragma",
    "Attach",
    "Detach",
    "Command",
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
)
_BANNED: tuple[type[exp.Expression], ...] = tuple(
    getattr(exp, n) for n in _BANNED_NAMES if hasattr(exp, n)
)


def validate_select(
    sql: str,
    *,
    allowed_tables: frozenset[str] | set[str],
    max_rows: int,
    dialect: str = "sqlite",
    allowed_functions: frozenset[str] = ALLOWED_FUNCTIONS,
) -> str:
    """Return the regenerated, limit-tightened SQL, or raise SqlRejected."""
    try:
        parsed = [s for s in sqlglot.parse(sql, dialect=dialect) if s is not None]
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

    wanted = {t.lower() for t in allowed_tables}
    ctes = {c.alias.lower() for c in root.find_all(exp.CTE)}
    for table in root.find_all(exp.Table):
        if table.args.get("db") or table.args.get("catalog"):
            raise SqlRejected("schema-qualified tables are not allowed")
        if not isinstance(table.this, exp.Identifier):
            raise SqlRejected("table-valued functions are not allowed")
        name = table.name.lower()
        if name not in wanted and name not in ctes:
            raise SqlRejected(f"table {table.name!r} is not an approved dataset")

    allowed = {f.upper() for f in allowed_functions}
    for fn in root.find_all(exp.Func):
        if isinstance(fn, exp.Connector):  # AND, OR are operators here, not function calls
            continue
        name = (fn.name if isinstance(fn, exp.Anonymous) else fn.sql_name()).upper()
        if name not in allowed:
            raise SqlRejected(f"function {name} is not on the allow-list")

    limit = root.args.get("limit")
    if limit is None:
        root.limit(max_rows, copy=False)
    else:
        lit = limit.expression
        if not (isinstance(lit, exp.Literal) and lit.is_int):
            raise SqlRejected("LIMIT must be an integer literal")
        if int(lit.this) > max_rows:
            root.limit(max_rows, copy=False)
    return root.sql(dialect=dialect, comments=False)
