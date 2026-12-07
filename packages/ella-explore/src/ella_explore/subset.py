"""The SQL an exploration statement may use. This file is the whole definition of the language.

Everything the model writes is checked against it first, before any column is traced and before
any count is added, so the walks that come later only ever see statements of the shapes below.
Anything else is refused with a message that says what to write instead (ADR 0175).

The accepted language

  1. One statement. It is a single SELECT, or a UNION ALL of two or more plain SELECTs.
  2. UNION ALL is allowed at the top level only. Its branches each read one base table, with no
     join, GROUP BY, DISTINCT, aggregate, window, subquery, `*`, WITH, ORDER BY or LIMIT, and have
     the same number of columns. The union carries no WITH, ORDER BY, LIMIT or OFFSET of its own.
     UNION, INTERSECT and EXCEPT are not accepted.
  3. A set operation is never a row source: not in a CTE, a derived table, a subquery or a branch.
  4. WITH is on the outermost SELECT only, and is not recursive. Each CTE is one SELECT.
  5. Only the outermost SELECT may join. It joins base tables (not CTEs or derived tables) with
     INNER or LEFT JOIN, each ON a conjunction (AND, no OR) with at least one `a.x = b.y` between
     two different tables or aliases, or USING. Other conjuncts may follow it, without a subquery.
     No CROSS, NATURAL, RIGHT or FULL joins and no comma joins. Every other SELECT, in a CTE, a derived table or a subquery, has one
     FROM item.
  6. A LIMIT or OFFSET below the outermost SELECT needs an ORDER BY that orders the rows.
  7. VALUES, LATERAL, UNNEST, pivots, table-valued functions, `x IN tablename` and any other
     node type that is not on the list below are not accepted.

What follows from 2 to 5: no row source can repeat a record except the outermost join, and that
join is the one place the counts of distinct driving rows are taken (sources.py). That is why
there is no multiplicity analysis of derived tables, CTEs, set operations or recursion.

"Declared key" in rule 5 means a column equality the model wrote. The profile does not hold
foreign-key declarations, so the rule does not check that the two columns are keys.

What is not in the language here but is limited elsewhere: what a statement may do with an
identifying column (sqlrules.plain_use), denied columns (sources._Lineage), small groups
(sources._Instrument), and which rows survive a LIMIT (toolbox).
"""

from __future__ import annotations

from sqlglot import exp

from .errors import Refused
from .sqlrules import is_star, orders_rows

CODE = "outside_subset"

_SYNTAX_NAMES = (
    # query structure
    "Select", "Union", "Subquery", "CTE", "With", "Table", "TableAlias", "From", "Join", "Where",
    "Group", "Having", "Order", "Ordered", "Limit", "Offset", "Distinct", "Window", "WindowSpec",
    "Filter",
    # names and constants
    "Identifier", "Column", "Star", "Literal", "Null", "Boolean", "Alias", "Paren", "Tuple", "Var",
    "DataType", "DataTypeParam", "Dot",
    # predicates and operators
    "EQ", "NEQ", "GT", "GTE", "LT", "LTE", "Is", "In", "Between", "Like", "ILike", "Glob", "Not",
    "And", "Or", "Exists", "Escape", "Collate", "DPipe",
    "Add", "Sub", "Mul", "Div", "IntDiv", "Mod", "Neg",
)  # fmt: skip
# Function calls are covered by the SDK validator's allow-list of names, so any `exp.Func` passes.
_ALLOWED_TYPES = frozenset(getattr(exp, n) for n in _SYNTAX_NAMES if hasattr(exp, n))


def _no(what: str, instead: str) -> Refused:
    return Refused(CODE, f"{what} is not accepted; {instead}")


def _with(node: exp.Expr) -> exp.Expr | None:
    w = node.args.get("with_") or node.args.get("with")
    return w if isinstance(w, exp.Expr) else None


def _from_items(sel: exp.Select) -> list[exp.Expr]:
    frm = sel.args.get("from_") or sel.args.get("from")
    return ([frm.this] if frm is not None else []) + [j.this for j in sel.args.get("joins") or []]


def union_leaves(node: exp.Expr) -> list[exp.Expr]:
    """The branches of a chain of UNION ALL, left to right. A branch that is not a bare SELECT
    (a parenthesised one, INTERSECT, a UNION) is returned as it is, for the caller to refuse."""
    if type(node) is exp.Union and not node.args.get("distinct"):
        return union_leaves(node.this) + union_leaves(node.expression)
    return [node]


def _chain(node: exp.Expr) -> list[exp.Expr]:
    """The UNION ALL nodes of a chain, outermost first."""
    if type(node) is exp.Union and not node.args.get("distinct"):
        return [node, *_chain(node.this), *_chain(node.expression)]
    return []


def syntax_problems(tree: exp.Expr) -> list[str]:
    """Names of node types in the statement that are neither a function nor on the list."""
    bad: dict[str, None] = {}
    for n in tree.walk():
        if isinstance(n, exp.Table) and not isinstance(n.this, exp.Identifier):
            bad["a table that is not a plain name"] = None
        elif isinstance(n, exp.In) and n.args.get("field") is not None:
            bad["IN with a bare table name"] = None  # reads a table no FROM names
        elif type(n) in _ALLOWED_TYPES or (
            isinstance(n, exp.Func) and not isinstance(n, exp.UDTF | exp.Query)
        ):
            continue
        else:
            bad[type(n).__name__] = None
    return list(bad)


def require_syntax(tree: exp.Expr) -> None:
    bad = syntax_problems(tree)
    if bad:
        raise _no(", ".join(bad), "use plain SELECTs, joins, CTEs and subqueries")


def require_subset(tree: exp.Expr) -> None:
    """Refuse a statement outside the accepted language. Run once, on the parsed statement, before
    any walk that traces columns or adds counts."""
    require_syntax(tree)
    chain = {id(n) for n in _chain(tree)}
    for n in tree.walk():
        if isinstance(n, exp.Intersect | exp.Except) or (
            isinstance(n, exp.Union) and n.args.get("distinct")
        ):
            raise _no(
                "UNION, INTERSECT and EXCEPT",
                "use UNION ALL of plain SELECTs at the top level, or run the queries separately",
            )
        if isinstance(n, exp.SetOperation) and id(n) not in chain:
            raise _no(
                "a UNION ALL inside a CTE, a derived table, a subquery or a branch",
                "UNION ALL is only accepted at the top level; query each table separately "
                "or join them",
            )
        if isinstance(n, exp.With):
            if n.args.get("recursive"):
                raise _no(
                    "a recursive CTE",
                    "use a plain CTE or a subquery; recursion can repeat records",
                )
            if n.parent is not tree:
                raise _no("a WITH below the top level", "put the CTE before the outermost SELECT")
        if isinstance(n, exp.Select) and n is not tree:
            _select(n, root=False, ctes=_cte_names(tree))
    if isinstance(tree, exp.Select):
        _select(tree, root=True, ctes=_cte_names(tree))
    elif isinstance(tree, exp.Union):
        _union(tree)
    else:
        raise _no("this statement", "write one SELECT, or a UNION ALL of plain SELECTs")


def _cte_names(tree: exp.Expr) -> set[str]:
    w = _with(tree)
    return {c.alias.lower() for c in w.expressions} if w is not None else set()


def _union(node: exp.Union) -> None:
    for key in ("with_", "with", "order", "limit", "offset"):
        if node.args.get(key) is not None:
            raise _no(
                "WITH, ORDER BY, LIMIT or OFFSET on a UNION ALL",
                "a UNION ALL is only a list of rows; for ordering or a limit run one SELECT",
            )
    leaves = union_leaves(node)
    width = len(leaves[0].expressions) if isinstance(leaves[0], exp.Select) else -1
    for leaf in leaves:
        if not isinstance(leaf, exp.Select):
            raise _no(
                "a UNION ALL branch that is not a plain SELECT",
                "write each branch as SELECT ... FROM one_table [WHERE ...]",
            )
        items = _from_items(leaf)
        plain = (
            len(items) == 1
            and isinstance(items[0], exp.Table)
            and not leaf.args.get("joins")
            and not any(
                leaf.args.get(k) is not None
                for k in (
                    "group",
                    "having",
                    "distinct",
                    "with_",
                    "with",
                    "order",
                    "limit",
                    "offset",
                )
            )
            and not any(
                isinstance(x, exp.AggFunc | exp.Window | exp.Subquery | exp.Select)
                for x in leaf.walk()
                if x is not leaf
            )
        )
        if not plain:
            raise _no(
                "a UNION ALL branch with a join, grouping, DISTINCT, an aggregate, a window or a subquery",
                "write each branch as SELECT ... FROM one_table [WHERE ...]; aggregate "
                "per table in separate queries",
            )
        if any(is_star(e) for e in leaf.expressions) or len(leaf.expressions) != width:
            raise _no(
                "a UNION ALL with * or branches of different widths",
                "name the same number of columns in every branch",
            )


def _select(sel: exp.Select, *, root: bool, ctes: set[str]) -> None:
    items = _from_items(sel)
    joins = sel.args.get("joins") or []
    if joins and not root:
        raise _no(
            "a join below the outermost SELECT",
            "join the base tables in the outermost SELECT and aggregate there; use IN (SELECT ...) "
            "to filter by another table",
        )
    if joins:
        for it in items:
            if not isinstance(it, exp.Table) or it.name.lower() in ctes:
                raise _no(
                    "a join with a CTE or a derived table",
                    "join base tables only; filter by a derived result with IN (SELECT ...)",
                )
        for j in joins:
            _join(j)
    else:
        for it in items:
            if not (
                isinstance(it, exp.Table)
                or (isinstance(it, exp.Subquery) and isinstance(it.this, exp.Select))
            ):
                raise _no("this FROM item", "use a table, a CTE name or a derived SELECT")
    cut = sel.args.get("limit") is not None or sel.args.get("offset") is not None
    if cut and not root and not orders_rows(sel):
        raise _no(
            "LIMIT or OFFSET below the outermost SELECT without an ORDER BY",
            "order by a column or a measure, so which rows are kept does not depend on the engine",
        )


def _join(j: exp.Join) -> None:
    kind, side = str(j.args.get("kind") or "").upper(), str(j.args.get("side") or "").upper()
    if j.args.get("method") or kind not in ("", "INNER", "OUTER") or side not in ("", "LEFT"):
        raise _no("this join type", "use INNER JOIN or LEFT JOIN ... ON a.key = b.key")
    if j.args.get("using"):
        return
    on = j.args.get("on")
    if on is None:
        raise _no("a join with no ON", "join ON a.key = b.key")
    terms: list[exp.Expr] = []
    stack = [on]
    while stack:
        n = stack.pop()
        while isinstance(n, exp.Paren):
            n = n.this
        if isinstance(n, exp.And):
            stack += [n.this, n.expression]
        else:
            terms.append(n)
    keys = [t for t in terms if _key_equality(t)]
    if not keys:
        raise _no(
            "an ON with no column equality between two tables",
            "join ON a.key = b.key; other conditions may follow it joined by AND",
        )
    for t in terms:
        if t not in keys and any(isinstance(x, exp.Subquery | exp.Select) for x in t.walk()):
            raise _no("a subquery in an ON", "join ON a.key = b.key and filter in WHERE")


def _key_equality(t: exp.Expr) -> bool:
    return (
        isinstance(t, exp.EQ)
        and isinstance(t.this, exp.Column)
        and isinstance(t.expression, exp.Column)
        and bool(t.this.table)
        and bool(t.expression.table)
        and t.this.table.lower() != t.expression.table.lower()
    )
