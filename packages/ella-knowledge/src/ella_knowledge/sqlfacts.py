"""Static reading of SQL: relations, output columns, filters, joins and column lineage.

sqlglot parses; nothing is executed. Each statement is split off and parsed on its own, so one
bad statement loses only itself and is listed as a gap with its line range. A relation is a
view, a create-table-as, an insert-select, an update, a dbt model, a common table expression or
an inline subquery. Lineage resolves a column through aliases and through relations defined in
the upload, down to a column of a base table, or reports that the column is computed.

dbt model files are read with Jinja replaced by placeholders: `ref()` and `source()` become
table names, anything more dynamic becomes a marker that makes the file "opaque" and is listed
as a gap. dbt is never run.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError


@dataclass
class Gap:
    path: str
    start: int
    end: int
    reason: str


@dataclass
class Comment:
    line: int
    text: str


@dataclass
class Chunk:
    text: str
    start: int  # line of the first character of code
    end: int
    comments: list[Comment]


@dataclass
class JoinInfo:
    kind: str
    table: str
    on_sql: str


@dataclass
class OutCol:
    name: str
    expr: exp.Expression


@dataclass
class Src:
    alias: str
    table: str | None = None  # a name in the catalog or a base table
    rel: Rel | None = None  # a CTE or an inline subquery


@dataclass
class Rel:
    name: str
    kind: str  # view table insert update model cte inline select
    path: str
    start: int
    end: int
    cols: list[OutCol] = field(default_factory=list)
    star: bool = False
    sources: list[Src] = field(default_factory=list)
    joins: list[JoinInfo] = field(default_factory=list)
    where: exp.Expression | None = None
    sets: list[tuple[str, exp.Expression]] = field(default_factory=list)  # update
    sql: str = ""
    comments: list[Comment] = field(default_factory=list)
    children: list[Rel] = field(default_factory=list)  # ctes and inline subqueries
    opaque: bool = False  # dbt Jinja that could not be resolved

    def col(self, name: str) -> OutCol | None:
        for c in self.cols:
            if c.name.lower() == name.lower():
                return c
        return None


@dataclass
class FileFacts:
    path: str
    rels: list[Rel] = field(default_factory=list)
    gaps: list[Gap] = field(default_factory=list)
    statements: int = 0


# ---- statement splitting --------------------------------------------------------------------


def split_statements(text: str) -> list[Chunk]:
    """Split on `;` outside strings and comments. Comments are collected with their line."""
    chunks: list[Chunk] = []
    buf: list[str] = []
    comments: list[Comment] = []
    line = 1
    start_line: int | None = None
    i, n = 0, len(text)
    code_seen = False

    def flush(end_line: int) -> None:
        nonlocal buf, comments, start_line, code_seen
        if code_seen:
            chunks.append(Chunk("".join(buf).strip(), start_line or end_line, end_line, comments))
        buf, comments, start_line, code_seen = [], [], None, False

    while i < n:
        ch = text[i]
        if ch == "-" and text.startswith("--", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            comments.append(Comment(line, text[i + 2 : j].strip()))
            buf.append(text[i:j])
            i = j
            continue
        if ch == "/" and text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            body = text[i:j]
            comments.append(Comment(line, body[2:-2].strip() if body.endswith("*/") else body[2:]))
            buf.append(body)
            line += body.count("\n")
            i = j
            continue
        if ch in ("'", '"', "`"):
            j = i + 1
            while j < n:
                if text[j] == ch:
                    if j + 1 < n and text[j + 1] == ch:  # doubled quote
                        j += 2
                        continue
                    break
                j += 1
            seg = text[i : j + 1]
            if not code_seen:
                code_seen, start_line = True, line
            buf.append(seg)
            line += seg.count("\n")
            i = j + 1
            continue
        if ch == ";":
            flush(line)
            i += 1
            continue
        if not ch.isspace() and not code_seen:
            code_seen, start_line = True, line
        if ch == "\n":
            line += 1
        buf.append(ch)
        i += 1
    flush(line)
    return chunks


# ---- dbt Jinja ------------------------------------------------------------------------------

_REF = re.compile(
    r"\{\{\s*ref\(\s*(?:['\"][^'\"]+['\"]\s*,\s*)?['\"]([^'\"]+)['\"]\s*(?:,[^)]*)?\)\s*\}\}"
)
_SOURCE = re.compile(r"\{\{\s*source\(\s*['\"]([^'\"]+)['\"]\s*,\s*['\"]([^'\"]+)['\"]\s*\)\s*\}\}")
_JINJA_BLOCK = re.compile(r"\{%.*?%\}|\{#.*?#\}|\{\{\s*config\(.*?\)\s*\}\}", re.S)
_JINJA_EXPR = re.compile(r"\{\{.*?\}\}", re.S)


def dejinja(text: str) -> tuple[str, bool]:
    """Replace Jinja with SQL the parser can read, keeping line numbers. True if anything dynamic
    was left that the reader cannot resolve."""
    opaque = False
    text = _REF.sub(lambda m: m.group(1), text)
    text = _SOURCE.sub(lambda m: f"{m.group(1)}.{m.group(2)}", text)

    def blank(m: re.Match[str]) -> str:
        return "\n" * m.group(0).count("\n")

    if _JINJA_BLOCK.search(text):
        blocks = _JINJA_BLOCK.findall(text)
        opaque = any(b.startswith("{%") for b in blocks)
        text = _JINJA_BLOCK.sub(blank, text)
    if _JINJA_EXPR.search(text):
        opaque = True
        text = _JINJA_EXPR.sub(lambda m: "__jinja__" + "\n" * m.group(0).count("\n"), text)
    return text, opaque


# ---- relations ------------------------------------------------------------------------------


def table_name(t: exp.Expression) -> str:
    parts = [p for p in (t.args.get("catalog"), t.args.get("db"), t.args.get("this")) if p]
    return ".".join(str(getattr(p, "name", p)) for p in parts).lower()


def _alias_name(node: exp.Expression) -> str:
    a = node.args.get("alias")
    return (a.name if a is not None else "").lower()


def _unwrap(e: exp.Expression) -> exp.Expression:
    while isinstance(e, exp.Alias | exp.Paren):
        e = e.this
    return e


class _Builder:
    def __init__(self, path: str, comments: list[Comment], sql: str, opaque: bool) -> None:
        self.path, self.comments, self.sql, self.opaque = path, comments, sql, opaque

    def select(
        self,
        node: exp.Expression,
        name: str,
        kind: str,
        start: int,
        end: int,
        scope: dict[str, Rel],
    ) -> Rel | None:
        if not isinstance(node, exp.Select):
            return None
        rel = Rel(
            name,
            kind,
            self.path,
            start,
            end,
            sql=self.sql,
            comments=self.comments,
            opaque=self.opaque,
        )
        scope = dict(scope)
        with_ = node.args.get("with_") or node.args.get("with")
        if with_ is not None:
            for cte in with_.expressions:
                body = cte.this
                child = self.select(body, cte.alias.lower(), "cte", start, end, scope)
                if child is not None:
                    rel.children.append(child)
                    scope[child.name] = child
        for e in node.expressions:
            if isinstance(e, exp.Star):
                rel.star = True
            elif isinstance(e, exp.Alias):
                rel.cols.append(OutCol(e.alias, e.this))
            elif isinstance(e, exp.Column):
                if isinstance(e.this, exp.Star):
                    rel.star = True
                else:
                    rel.cols.append(OutCol(e.name, e))
            else:
                rel.cols.append(OutCol(f"_col{len(rel.cols) + 1}", e))
        frm = node.args.get("from_") or node.args.get("from")
        items: list[tuple[exp.Expression, exp.Join | None]] = []
        if frm is not None:
            items.append((frm.this, None))
        for j in node.args.get("joins") or []:
            items.append((j.this, j))
        for src, join in items:
            self._source(rel, src, join, scope)
        wh = node.args.get("where")
        rel.where = wh.this if wh is not None else None
        return rel

    def _source(
        self, rel: Rel, src: exp.Expression, join: exp.Join | None, scope: dict[str, Rel]
    ) -> None:
        if isinstance(src, exp.Table):
            nm = table_name(src)
            alias = _alias_name(src) or nm.rsplit(".", 1)[-1]
            if nm in scope:
                rel.sources.append(Src(alias, rel=scope[nm]))
            else:
                rel.sources.append(Src(alias, table=nm))
            tname = nm
        elif isinstance(src, exp.Subquery):
            alias = _alias_name(src) or f"_sub{len(rel.sources) + 1}"
            child = self.select(src.this, alias, "inline", rel.start, rel.end, scope)
            if child is not None:
                rel.children.append(child)
                rel.sources.append(Src(alias, rel=child))
            else:
                rel.sources.append(Src(alias))
            tname = alias
        else:
            rel.sources.append(Src(_alias_name(src) or "_x"))
            tname = "?"
        if join is not None:
            on = join.args.get("on")
            kind = (
                " ".join(str(join.args.get(k) or "") for k in ("side", "kind")).strip().lower()
                or "inner"
            )
            rel.joins.append(JoinInfo(kind, tname, on.sql() if on is not None else ""))


def analyse_sql(
    path: str, text: str, *, dialect: str | None = None, model_name: str | None = None
) -> FileFacts:
    """Facts of one file. `model_name` makes the file a dbt model (Jinja read, one select)."""
    facts = FileFacts(path)
    opaque = False
    if model_name is not None:
        text, opaque = dejinja(text)
        if opaque:
            facts.gaps.append(
                Gap(
                    path,
                    1,
                    text.count("\n") + 1,
                    "dbt model has Jinja that is not resolved statically",
                )
            )
    for ch in split_statements(text):
        facts.statements += 1
        try:
            node = sqlglot.parse_one(ch.text, read=dialect)
        except SqlglotError as e:
            facts.gaps.append(Gap(path, ch.start, ch.end, f"statement not parsed: {str(e)[:80]}"))
            continue
        if node is None:
            continue
        b = _Builder(path, ch.comments, ch.text, opaque)
        rel = _statement(b, node, ch, model_name)  # type: ignore[arg-type]
        if rel is None:
            facts.gaps.append(Gap(path, ch.start, ch.end, f"{type(node).__name__} not analysed"))
        else:
            facts.rels.append(rel)
    return facts


def _statement(b: _Builder, node: exp.Expression, ch: Chunk, model_name: str | None) -> Rel | None:
    s, e = ch.start, ch.end
    if isinstance(node, exp.Create) and isinstance(node.expression, exp.Select):
        kind = str(node.args.get("kind") or "").lower()
        target = node.this.this if isinstance(node.this, exp.Schema) else node.this
        if kind in ("view", "table") and isinstance(target, exp.Table):
            return b.select(
                node.expression, table_name(target), "view" if kind == "view" else "table", s, e, {}
            )
        return None
    if isinstance(node, exp.Insert) and isinstance(node.expression, exp.Select):
        target = node.this.this if isinstance(node.this, exp.Schema) else node.this
        if not isinstance(target, exp.Table):
            return None
        rel = b.select(node.expression, table_name(target), "insert", s, e, {})
        if rel is not None and isinstance(node.this, exp.Schema):
            names = [c.name for c in node.this.expressions]
            if len(names) == len(rel.cols):
                for oc, nm in zip(rel.cols, names, strict=True):
                    oc.name = nm
        return rel
    if isinstance(node, exp.Update) and isinstance(node.this, exp.Table):
        rel = Rel(table_name(node.this), "update", b.path, s, e, sql=b.sql, comments=b.comments)
        rel.sources.append(
            Src(_alias_name(node.this) or rel.name.rsplit(".", 1)[-1], table=rel.name)
        )
        for a in node.expressions:
            if isinstance(a, exp.EQ) and isinstance(a.this, exp.Column):
                rel.sets.append((a.this.name, a.expression))
        wh = node.args.get("where")
        rel.where = wh.this if wh is not None else None
        return rel
    if isinstance(node, exp.Select):
        if model_name is not None:
            return b.select(node, model_name, "model", s, e, {})
        return b.select(node, f"query@L{s}", "select", s, e, {})
    return None


# ---- catalogue and lineage ------------------------------------------------------------------


@dataclass
class Catalog:
    rels: dict[str, Rel] = field(default_factory=dict)

    def add(self, rel: Rel) -> None:
        if rel.kind in ("view", "table", "model"):
            self.rels[rel.name] = rel
            self.rels.setdefault(rel.name.rsplit(".", 1)[-1], rel)

    def get(self, name: str | None) -> Rel | None:
        if not name:
            return None
        n = name.lower()
        return self.rels.get(n) or self.rels.get(n.rsplit(".", 1)[-1])


@dataclass(frozen=True)
class Leaf:
    table: str  # base table, as written in the code
    column: str


@dataclass(frozen=True)
class Derived:
    """A column computed from others: no single base column."""

    rel: str
    column: str


Resolved = Leaf | Derived | None


def resolve_column(
    cat: Catalog, rel: Rel, qualifier: str | None, name: str, _depth: int = 0
) -> Resolved:
    """Follow a column through aliases and known relations to a base table column."""
    if _depth > 12:
        return None
    src = _pick_source(cat, rel, (qualifier or "").lower(), name)
    if src is None:
        return None
    child = src.rel or cat.get(src.table)
    if child is None:
        return Leaf(src.table or "", name.lower()) if src.table else None
    oc = child.col(name)
    if oc is None:
        if child.star:
            return resolve_column(cat, child, None, name, _depth + 1)
        return None
    e = _unwrap(oc.expr)
    if isinstance(e, exp.Column):
        return resolve_column(cat, child, e.table or None, e.name, _depth + 1)
    return Derived(child.name, oc.name)


def _pick_source(cat: Catalog, rel: Rel, qualifier: str, name: str) -> Src | None:
    if qualifier:
        for s in rel.sources:
            if s.alias == qualifier or (s.table or "").rsplit(".", 1)[-1] == qualifier:
                return s
        return None
    if len(rel.sources) == 1:
        return rel.sources[0]
    hits = []
    for s in rel.sources:
        child = s.rel or cat.get(s.table)
        if child is not None and child.col(name) is not None:
            hits.append(s)
    return hits[0] if len(hits) == 1 else None


def base_tables(cat: Catalog, rel: Rel, _seen: frozenset[str] = frozenset()) -> list[str]:
    """Base tables a relation reads from, through the relations defined in the upload."""
    out: list[str] = []
    for s in rel.sources:
        child = s.rel or cat.get(s.table)
        if child is not None and child.name not in _seen:
            out.extend(base_tables(cat, child, _seen | {rel.name}))
        elif s.table and child is None:
            out.append(s.table)
    return list(dict.fromkeys(out))
