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
_NOT_DERIVED = (exp.From, exp.Join, exp.CTE, exp.Exists, exp.In, exp.SetOperation)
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


def is_star(e: exp.Expr) -> bool:
    return isinstance(e, exp.Star) or (isinstance(e, exp.Column) and isinstance(e.this, exp.Star))


def _order_term(term: exp.Expr, items: list[exp.Expr]) -> exp.Expr | None:
    """What an ORDER BY term stands for. An ordinal is the select-list expression it points at,
    and a bare name that is an alias in the select list is the aliased expression (SQLite reads
    an alias before a column of the same name). None when the term cannot be resolved: an
    ordinal past the list, or after a `*` that hides the positions."""
    term = _peel(term)
    if isinstance(term, exp.Literal) and term.is_int:
        i = int(term.this)
        if not 0 < i <= len(items) or any(is_star(e) for e in items[:i]):
            return None
        e = items[i - 1]
        return _peel(e.this if isinstance(e, exp.Alias) else e)
    if isinstance(term, exp.Column) and not term.table:
        for e in items:
            if isinstance(e, exp.Alias) and e.alias.lower() == term.name.lower():
                aliased: exp.Expr = _peel(e.this)
                return aliased
    return term


def _peel(term: exp.Expr) -> exp.Expr:
    """Strip what SQLite ignores when it reads an ORDER BY term: parentheses, COLLATE and the
    likely/unlikely/likelihood hints."""
    while True:
        if isinstance(term, exp.Paren | exp.Collate):
            term = term.this
        elif (
            isinstance(term, exp.Anonymous)
            and str(term.this).lower() in {"likely", "unlikely", "likelihood"}
            and term.expressions
        ):
            term = term.expressions[0]
        else:
            return term


def orders_rows(node: exp.Expr) -> bool:
    """True if the statement's ORDER BY puts rows in an order that depends on the rows. Each term
    is resolved through the select list first (an ordinal, an alias), and counts only if what it
    stands for varies with the rows: a column, an aggregate or a window. A constant (`ORDER BY
    'x'`, `ORDER BY (SELECT 1)`, an alias of one, an ordinal that points at one) orders nothing,
    and the rows come out in the engine's own order, which for GROUP BY and DISTINCT is the sort
    order of the key. A term that cannot be resolved does not count."""
    order = node.args.get("order")
    if order is None:
        return False
    items = list(node.expressions) if isinstance(node, exp.Select) else []
    for item in order.expressions:
        term = _order_term(item.this if isinstance(item, exp.Ordered) else item, items)
        if term is None:
            continue
        # Only a bare column, aggregate or window counts. Arithmetic over them can be constant
        # (`x - x`, `x * 0`), so it is treated as not ordering and the rows get shuffled.
        if isinstance(term, exp.Column | exp.AggFunc | exp.Window) and not is_star(term):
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


def flowing(node: exp.Expr) -> list[exp.Column]:
    """The column references whose values end up in the value of an expression, as against those
    that are only tested or counted. `MIN(x)`, `x || y`, `LENGTH(x)` and the result branches of a
    CASE carry x; `x = 'a'`, `COUNT(x)`, a CASE condition, a FILTER and a window's partition and
    order do not. A subquery is not entered: what it returns is judged where it is walked."""
    found: list[exp.Column] = []

    def walk(n: exp.Expr) -> None:
        if isinstance(n, exp.Column):
            if not is_star(n):
                found.append(n)
            return
        if isinstance(n, (exp.Count, exp.Select, exp.SetOperation, exp.Subquery, exp.Exists)):
            return
        if isinstance(n, (exp.Predicate, *_CONDITIONS)):
            return
        if isinstance(n, exp.Case):
            parts = [i.args.get("true") for i in n.args.get("ifs", [])] + [n.args.get("default")]
        elif isinstance(n, exp.If):
            parts = [n.args.get("true"), n.args.get("false")]
        elif isinstance(n, exp.Nullif | exp.Filter | exp.Window):
            parts = [n.this]
        else:
            parts = [x for v in n.args.values() for x in (v if isinstance(v, list) else [v])]
        for p in parts:
            if isinstance(p, exp.Expr):
                walk(p)

    walk(node)
    return found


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


# ---- structural invariant ----------------------------------------------------------------------
#
# The accepted language is defined in subset.py and enforced before any walk. This check is the
# backstop for a walk that forgets a position anyway: the lineage walk and the instrumentation
# walk each record the query-shaped nodes they visited, and a statement with a Select, set
# operation, Subquery, CTE or Table that either walk did not visit is refused.
# Node kinds whose ids the walkers must record.
STRUCTURAL: tuple[type[exp.Expr], ...] = (
    exp.Select,
    exp.SetOperation,
    exp.Subquery,
    exp.CTE,
    exp.Table,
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
