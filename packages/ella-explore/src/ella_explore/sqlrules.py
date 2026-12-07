"""Pure helpers over parsed SQL that the exploration source uses to decide what a statement may do
with an identifying column and how many records a result row stands for.

Nothing here knows about a database or a user. The functions take sqlglot trees.

How an identifying column may be used
-------------------------------------

An identifying column (a name, an identifier, free text) reaches the model only as a token. That
is safe while the model cannot ask a question whose answer depends on the spelling. So a column
of that kind may be

  * selected, grouped by, used as a partition key, counted (`COUNT(col)`, `COUNT(DISTINCT col)`);
  * compared for equality with `=`, `<>`, `IN` or `IS NULL`, including as the subject of a simple
    CASE, and carried through `COALESCE`, `NULLIF` and the result branches of CASE and IF
    (equality is the one test the model can already make with a token it holds);
  * given to LAG, LEAD, FIRST_VALUE or LAST_VALUE, which pass a value on unchanged.

Every other use is refused, wherever it appears in the statement: in the select list, a WHERE or
HAVING, a join condition, a CASE condition, an aggregate argument, a window clause or a subquery.
That is functions (SUBSTR, LENGTH, INSTR, UPPER, REPLACE, CAST ...), arithmetic and
concatenation, ordering and range comparisons, LIKE and BETWEEN, ORDER BY in a query or a window,
MIN, MAX, SUM, AVG and GROUP_CONCAT, and a bare column used as a condition. Each of those either
lets the model test a property of the text or learn how values sort, and masking the output does
not help, because the output is a function of the text.

`plain_use` answers the question for one column reference.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from sqlglot import exp

from .errors import Refused

HIDDEN_PREFIX = "__ella_"

_PASS_THROUGH = (exp.Paren, exp.Alias, exp.Coalesce, exp.Nullif, exp.Distinct)
_PASS_VALUE = (exp.Lag, exp.Lead, exp.FirstValue, exp.LastValue)
_PASS = _PASS_THROUGH + _PASS_VALUE
_EQUALITY = (exp.EQ, exp.NEQ, exp.In, exp.Is, exp.Count, exp.Group)
_NOT_DERIVED = (exp.From, exp.Join, exp.CTE, exp.Exists, exp.In, exp.SetOperation, exp.Lateral)
_CONDITIONS = (
    exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.Between, exp.In, exp.Like, exp.ILike,
    exp.Glob, exp.Is, exp.Not, exp.And, exp.Or,
)  # fmt: skip


def plain_use(col: exp.Expr) -> bool:
    """True if this column reference is used only in a form that cannot reveal its content."""
    node: exp.Expr = col
    while True:
        p = node.parent
        if p is None:
            return True
        if isinstance(p, _PASS):
            node = p
        elif isinstance(p, exp.Case):
            if p.args.get("this") is node:
                return True  # the subject of a simple CASE is compared for equality
            node = p
        elif isinstance(p, exp.If):
            if p.args.get("this") is node:
                return False  # a bare column used as the condition
            node = p
        elif isinstance(p, _EQUALITY):
            return True
        elif isinstance(p, exp.Window):
            if any(node is x for x in p.args.get("partition_by") or []):
                return True
            node = p
        elif isinstance(p, exp.Select):
            if not any(node is x for x in p.expressions):
                return False
            up = p.parent
            if (
                isinstance(up, exp.Subquery)
                and up.parent is not None
                and not isinstance(up.parent, _NOT_DERIVED)
            ):
                node = up  # a scalar subquery: its value flows into the expression around it
            else:
                return True  # the select list of a statement, derived table, CTE or EXISTS
        else:
            return False


def own_nodes(select: exp.Expr) -> list[exp.Expr]:
    """Every node that belongs to this SELECT, without descending into nested SELECTs or set
    operations. The nested ones are returned as `children`."""
    nodes, _ = _split(select)
    return nodes


def child_selects(select: exp.Expr) -> list[exp.Expr]:
    _, kids = _split(select)
    return kids


def _split(select: exp.Expr) -> tuple[list[exp.Expr], list[exp.Expr]]:
    nodes: list[exp.Expr] = []
    kids: list[exp.Expr] = []
    stack: list[exp.Expr] = []
    for v in select.args.values():
        stack.extend(x for x in (v if isinstance(v, list) else [v]) if isinstance(x, exp.Expr))
    while stack:
        n = stack.pop()
        if isinstance(n, exp.Select | exp.SetOperation):
            kids.append(n)
            continue
        nodes.append(n)
        for v in n.args.values():
            stack.extend(x for x in (v if isinstance(v, list) else [v]) if isinstance(x, exp.Expr))
    return nodes, kids


def orders_rows(node: exp.Expr) -> bool:
    """True if the statement's ORDER BY puts rows in an order that depends on the rows. An ORDER BY
    on a constant (`ORDER BY 'x'`, `ORDER BY (SELECT 1)`) orders nothing: the rows come out in the
    engine's own order, which for GROUP BY and DISTINCT is the sort order of the key. Ordering by
    a column, an aggregate, a window or an ordinal counts."""
    order = node.args.get("order")
    if order is None:
        return False
    for item in order.expressions:
        inner = item.this if isinstance(item, exp.Ordered) else item
        if isinstance(inner, exp.Literal) and inner.is_int:
            return True
        own = [inner, *_split(inner)[0]]
        if any(isinstance(n, exp.Column | exp.AggFunc | exp.Window) for n in own):
            return True
    return False


@dataclass(frozen=True)
class Shape:
    grouped: bool
    aggregated: bool  # a GROUP BY, or an aggregate that is not inside a window
    windowed: bool
    distinct: bool

    @property
    def bearing(self) -> bool:
        """Rows of the result stand for more than one record, or carry a figure computed over a
        population."""
        return self.aggregated or self.windowed or self.distinct


def shape_of(select: exp.Select) -> Shape:
    grouped = select.args.get("group") is not None
    aggregated = grouped
    windowed = False
    for n in own_nodes(select):
        if isinstance(n, exp.Window):
            windowed = True
        elif isinstance(n, exp.AggFunc) and n.find_ancestor(exp.Window) is None:
            aggregated = True
    return Shape(grouped, aggregated, windowed, bool(select.args.get("distinct")))


def aggregates(select: exp.Select) -> list[exp.AggFunc]:
    """Aggregate calls of this select that are not window functions."""
    return [
        n
        for n in own_nodes(select)
        if isinstance(n, exp.AggFunc) and n.find_ancestor(exp.Window) is None
    ]


def windows(select: exp.Select) -> list[exp.Window]:
    return [n for n in own_nodes(select) if isinstance(n, exp.Window)]


def conditions_in(agg: exp.Expr) -> list[exp.Expr]:
    """The tests that decide which rows an aggregate counts: CASE and IF conditions, NULLIF,
    comparisons used as values, and a FILTER clause. Each is returned once."""
    found: dict[str, exp.Expr] = {}

    def add(c: exp.Expr) -> None:
        found.setdefault(c.sql(dialect="sqlite"), c)

    if isinstance(agg.parent, exp.Filter):
        where = agg.parent.expression
        add(where.this if isinstance(where, exp.Where) else where)
    for n in agg.walk():
        if isinstance(n, exp.If):
            case = n.parent
            if isinstance(case, exp.Case) and case.args.get("this") is not None:
                add(exp.EQ(this=case.args["this"].copy(), expression=n.this.copy()))
            else:
                add(n.this)
        elif isinstance(n, exp.Nullif):
            add(exp.EQ(this=n.this.copy(), expression=n.expression.copy()))
        elif isinstance(n, _CONDITIONS):
            inside = n.parent
            while inside is not None and inside is not agg:
                if isinstance(inside, (exp.If, *_CONDITIONS)) and inside is not n:
                    break
                inside = inside.parent
            else:
                add(n)
    return list(found.values())


def literals_resolvable(lit: exp.Literal) -> bool:
    """A token written as a string literal is turned into the value it stands for only where it
    is compared for equality. Anywhere else it stays what the model wrote."""
    p = lit.parent
    while isinstance(p, exp.Paren | exp.Tuple):
        p = p.parent
    if isinstance(p, exp.EQ | exp.NEQ | exp.In | exp.Nullif):
        return True
    return (
        isinstance(p, exp.If)
        and p.args.get("this") is lit
        and isinstance(p.parent, exp.Case)
        and p.parent.args.get("this") is not None
    )


def skeleton(tree: exp.Expr) -> str:
    """The statement with every constant replaced, so two statements that differ only in the
    values they test have the same skeleton."""
    t = tree.copy()
    for lit in list(t.find_all(exp.Literal)):
        lit.replace(exp.Literal.string("?"))
    for in_ in t.find_all(exp.In):
        items = in_.args.get("expressions")
        if items:
            in_.set("expressions", [items[0]])
    return str(t.sql(dialect="sqlite", comments=False))


# ---- structural invariants ----------------------------------------------------------------------
#
# Every control above walks the tree by hand. A walker that forgets a node kind or a position
# (a WITH on a set operation, a subquery in OFFSET) leaves part of the statement unchecked, and
# whatever sits there is a bypass. Two rules close that class, whatever the walkers do:
#
#   * a node type that is not on the list below is refused, so nothing the walkers have never
#     heard of can reach the source;
#   * the lineage walk and the instrumentation walk each record the query-shaped nodes they
#     visited, and a statement with a Select, set operation, Subquery, CTE or Table that either
#     walk did not visit is refused.
#
# Function calls are covered by the SDK validator's allow-list of names, so any `exp.Func` passes
# here. Everything else must be named.
_SYNTAX_NAMES = (
    # query structure
    "Select", "Union", "Intersect", "Except", "Subquery", "CTE", "With", "Table", "TableAlias",
    "From", "Join", "Where", "Group", "Having", "Order", "Ordered", "Limit", "Offset", "Values",
    "Distinct", "Window", "WindowSpec", "Filter",
    # names and constants
    "Identifier", "Column", "Star", "Literal", "Null", "Boolean", "Alias", "Paren", "Tuple", "Var",
    "DataType", "DataTypeParam", "Dot",
    # predicates and operators
    "EQ", "NEQ", "GT", "GTE", "LT", "LTE", "Is", "In", "Between", "Like", "ILike", "Glob", "Not",
    "And", "Or", "Exists", "Escape", "Collate", "DPipe",
    "Add", "Sub", "Mul", "Div", "IntDiv", "Mod", "Neg",
)  # fmt: skip
ALLOWED_SYNTAX: tuple[type[exp.Expr], ...] = tuple(
    getattr(exp, n) for n in _SYNTAX_NAMES if hasattr(exp, n)
)
# Node kinds whose ids the walkers must record.
STRUCTURAL: tuple[type[exp.Expr], ...] = (
    exp.Select,
    exp.SetOperation,
    exp.Subquery,
    exp.CTE,
    exp.Table,
)
_ALLOWED_TYPES = frozenset(ALLOWED_SYNTAX)


def unsupported_nodes(tree: exp.Expr) -> list[str]:
    """Names of node types in the statement that are neither a function (the validator's list
    covers those) nor on the explicit allow-list. A table that is a function call, a LATERAL, an
    UNNEST or a pivot is among them."""
    bad: dict[str, None] = {}
    for n in tree.walk():
        if isinstance(n, exp.Table) and not isinstance(n.this, exp.Identifier):
            bad[type(n).__name__ + " (not a plain table)"] = None
        elif isinstance(n, exp.In) and n.args.get("field") is not None:
            # `x IN tablename` reads a table that is not in any FROM, so no walker binds it
            bad["IN with a bare table name"] = None
        elif type(n) in _ALLOWED_TYPES or (
            isinstance(n, exp.Func) and not isinstance(n, exp.UDTF | exp.Query)
        ):
            continue
        else:
            bad[type(n).__name__] = None
    return list(bad)


def require_supported(tree: exp.Expr) -> None:
    bad = unsupported_nodes(tree)
    if bad:
        raise Refused(
            "unsupported_node",
            f"{', '.join(bad)} is not supported in an exploration statement; use plain SELECTs, "
            "joins, CTEs and subqueries",
        )


def unvisited_nodes(tree: exp.Expr, *walks: Iterable[int]) -> list[str]:
    """Names of the Select, set operation, Subquery, CTE and Table nodes of the tree that at least
    one of the walks did not record. Each walk is the set of node ids it visited."""
    seen = [set(w) for w in walks]
    missed: dict[str, None] = {}
    for n in tree.walk():
        if isinstance(n, STRUCTURAL) and any(id(n) not in s for s in seen):
            missed[type(n).__name__] = None
    return list(missed)


def require_visited(tree: exp.Expr, *walks: Iterable[int]) -> None:
    missed = unvisited_nodes(tree, *walks)
    if missed:
        raise Refused(
            "unvisited_node",
            f"part of the statement ({', '.join(missed)}) could not be checked, so it is not run; "
            "simplify the nesting",
        )
