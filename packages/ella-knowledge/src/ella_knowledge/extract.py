"""Candidate generation: typed items with provenance, from the facts of the static readers.

Rules, not a model:

  * a view, model or create-table-as that filters rows, and is named for what it selects,
    yields a concept candidate whose predicate is the filter (a plain `customers` view with a
    filter is not named for a segment, so it yields nothing);
  * a flag column (`CASE WHEN p THEN 1 ELSE 0 END`, a boolean expression, an UPDATE that sets a
    flag) yields a concept candidate whose predicate is `p`;
  * a CASE that maps codes to labels yields a code list and, per label, a concept candidate;
  * an IN list in a concept predicate yields a code list of the codes it selects;
  * dbt accepted_values tests, documented code tables, column descriptions and glossary terms
    yield code lists, field definitions and term candidates;
  * every output column of a view or model yields a lineage edge.

A predicate that cannot be translated is not dropped: the item is kept, non-executable, with
the reason, so that the coverage report and the reviewer can see it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ella_domain import canonical_json, sha256_hex
from sqlglot import exp

from .canonical import Mapper
from .dbt import DbtFacts
from .docs import ParsedDoc
from .ingest import Artefact
from .model import Cite, Item, ItemType, Origin
from .predicates import (
    Built,
    PredicateBuilder,
    Unmapped,
    Unsupported,
    conjuncts,
    flatten_all,
    literal_value,
)
from .sqlfacts import Catalog, Derived, FileFacts, Leaf, Rel, resolve_column

GENERIC_PREFIX = {
    "v",
    "vw",
    "view",
    "stg",
    "dim",
    "fct",
    "fact",
    "rpt",
    "mart",
    "int",
    "base",
    "tmp",
    "dw",
    "x",
}
_POSITIVE = {"1", "y", "yes", "true", "t", "on"}


def _words(raw: str) -> list[str]:
    raw = raw.rsplit(".", 1)[-1]
    raw = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", raw)
    return [w for w in re.split(r"[^A-Za-z0-9]+", raw.lower()) if w]


def singular(w: str) -> str:
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith("s") and not w.endswith(("ss", "us", "is")) and len(w) > 3:
        return w[:-1]
    return w


def concept_names(tokens: list[str], entity: str) -> tuple[str, str, list[str]]:
    """(id, label, synonyms) from name words and the entity they select."""
    ent = singular(entity)
    toks = [*tokens[:-1], singular(tokens[-1])] if tokens else []
    qualifier = [t for t in toks if t != ent]
    if ent not in toks:
        toks.append(ent)
    label = " ".join(toks)
    cid = "_".join(toks)
    syn = [" ".join(qualifier)] if qualifier else []
    return cid[:63], label[:80], syn


def view_qualifier(tokens: list[str], entity: str) -> list[str]:
    ent = singular(entity)
    return [t for t in tokens if singular(t) != ent and t not in GENERIC_PREFIX]


def flag_words(col: str) -> list[str]:
    w = _words(col)
    while w and w[0] in {"is", "has", "flag", "ind", "in", "was", "can"}:
        w = w[1:]
    while w and w[-1] in {"flag", "ind", "fl", "indicator", "yn"}:
        w = w[:-1]
    return w


@dataclass
class TermRef:
    item_id: str
    term: str
    entity_hint: str = ""


@dataclass
class Extraction:
    items: list[Item] = field(default_factory=list)
    gaps: list[dict[str, Any]] = field(default_factory=list)
    unmapped: list[dict[str, str]] = field(default_factory=list)
    comments_of: dict[str, list[str]] = field(default_factory=dict)  # item id -> nearby comments


def _short(s: str, n: int = 400) -> str:
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[: n - 1] + "…"


class Extractor:
    def __init__(
        self,
        run_id: str,
        artefacts: dict[str, Artefact],
        mapper: Mapper,
        *,
        commit: str | None = None,
        injection: dict[str, dict[int, list[str]]] | None = None,
    ) -> None:
        self.run_id, self.arts, self.mapper, self.commit = run_id, artefacts, mapper, commit
        self.inj = injection or {}
        self.items: dict[tuple[str, str], Item] = {}
        self.order: list[Item] = []
        self.ex = Extraction()
        self.cat = Catalog()
        self.builder = PredicateBuilder(self.cat, mapper)
        self._dup: dict[str, int] = {}
        # SQL held inside an artefact (a dbt manifest): synthetic path -> (artefact, pointer, sql)
        self.virtual: dict[str, tuple[Artefact, str, str]] = {}

    # ---- item plumbing --------------------------------------------------------------------
    def _add(
        self,
        typ: ItemType,
        key: str,
        title: str,
        origin: Origin,
        payload: dict[str, Any],
        cite: Cite,
        fp_parts: Any,
        *,
        flags: list[str] | None = None,
        notes: list[str] | None = None,
        drafted: dict[str, Any] | None = None,
        comments: list[str] | None = None,
    ) -> Item:
        fp = sha256_hex(canonical_json(fp_parts))
        existing = self.items.get((key, fp))
        if existing is not None:
            if all(
                (c.path, c.start_line, c.pointer) != (cite.path, cite.start_line, cite.pointer)
                for c in existing.citations
            ):
                existing.citations.append(cite)
            for f in flags or []:
                if f not in existing.flags:
                    existing.flags.append(f)
            return existing
        n = self._dup.get(key, 0)
        self._dup[key] = n + 1
        item = Item(
            id="it_" + sha256_hex(f"{self.run_id}|{key}|{fp}|{n}")[:12],
            run_id=self.run_id,
            type=typ,
            key=key,
            title=title,
            origin=origin,
            payload=payload,
            citations=[cite],
            fingerprint=fp,
            drafted={k: v for k, v in (drafted or {}).items()},
            flags=list(flags or []),
            notes=list(notes or []),
        )
        self.items[(key, fp)] = item
        self.order.append(item)
        if comments:
            self.ex.comments_of[item.id] = comments
        return item

    def _code_cite(self, rel: Rel) -> Cite:
        if rel.path in self.virtual:
            art, pointer, sql = self.virtual[rel.path]
            return Cite(kind="structured", path=art.path, sha256=art.sha256, pointer=pointer,
                        quote=_short(sql), commit=self.commit)  # fmt: skip
        art = self.arts[rel.path]
        lines = art.text.split("\n")
        quote = _short("\n".join(lines[rel.start - 1 : rel.end]))
        return Cite(kind="code", path=rel.path, sha256=art.sha256, start_line=rel.start,
                    end_line=rel.end, quote=quote, commit=self.commit)  # fmt: skip

    def _flags_for(self, rel: Rel) -> tuple[list[str], list[str]]:
        flags: list[str] = []
        notes: list[str] = []
        if rel.opaque:
            flags.append("opaque")
        if "[SECRET:" in rel.sql:
            flags.append("redacted_content")
            notes.append("a secret was redacted inside this statement")
        if rel.joins:
            flags.append("joined")
            notes.append("the relation joins " + ", ".join(j.table for j in rel.joins))
        hits = {
            ln: r for ln, r in self.inj.get(rel.path, {}).items() if rel.start - 4 <= ln <= rel.end
        }
        if hits:
            flags.append("injection")
            notes.append(
                "text that reads like an instruction to an assistant on line(s) "
                + ", ".join(str(k) for k in sorted(hits))
                + "; it was ignored"
            )
        return flags, notes

    # ---- reading the code -----------------------------------------------------------------
    def read_sql(self, facts: list[FileFacts]) -> None:
        for f in facts:
            for g in f.gaps:
                self.ex.gaps.append(
                    {
                        "kind": "code",
                        "path": g.path,
                        "start": g.start,
                        "end": g.end,
                        "reason": g.reason,
                    }
                )
            for r in f.rels:
                self.cat.add(r)
        for f in facts:
            for r in f.rels:
                self._rel(r)

    def _all_rels(self, rel: Rel) -> list[Rel]:
        out = [rel]
        for c in rel.children:
            out.extend(self._all_rels(c))
        return out

    def _rel(self, top: Rel) -> None:
        if top.kind in ("view", "table", "model", "insert"):
            self._population(top)
            self._lineage(top)
        if top.kind == "update":
            self._update(top)
        for rel in self._all_rels(top):
            self._columns(rel, top)

    # -- population concepts (filtered views) ------------------------------------------------
    def _effective(self, rel: Rel, depth: int = 0) -> list[tuple[Rel, exp.Expression]]:
        out: list[tuple[Rel, exp.Expression]] = []
        if rel.where is not None:
            out.extend((rel, c) for c in conjuncts(rel.where))
        if depth < 6 and len(rel.sources) == 1:
            s = rel.sources[0]
            child = s.rel or self.cat.get(s.table)
            if child is not None and child is not rel:
                out.extend(self._effective(child, depth + 1))
        return out

    def _built_all(
        self, conj: list[tuple[Rel, exp.Expression]]
    ) -> tuple[Built | None, list[str], list[dict[str, str]]]:
        parts: list[dict[str, Any]] = []
        merged = Built({}, "")
        reasons: list[str] = []
        unmapped: list[dict[str, str]] = []
        for ctx, node in conj:
            try:
                b = self.builder.build(ctx, node)
            except Unsupported as e:
                reasons.append(e.reason)
                continue
            except Unmapped as e:
                unmapped.append({"table": e.table, "column": e.column})
                continue
            if merged.entity and merged.entity != b.entity:
                reasons.append("the filter spans more than one entity")
                continue
            merged.entity = b.entity
            merged.fields |= b.fields
            merged.leaves += b.leaves
            merged.literals += b.literals
            merged.long_literals += b.long_literals
            parts.append(b.expr)
        if reasons or unmapped or not parts:
            return None, reasons, unmapped
        merged.expr = flatten_all(parts)
        return merged, reasons, unmapped

    def _population(self, rel: Rel) -> None:
        conj = self._effective(rel)
        if not conj:
            return
        built, reasons, unmapped = self._built_all(conj)
        entity = built.entity if built else self._entity_guess(conj)
        if not entity:
            return
        toks = _words(rel.name)
        while toks and toks[0] in GENERIC_PREFIX:
            toks = toks[1:]
        if not toks or not view_qualifier(toks, entity):
            return  # not named for what it selects
        cid, label, syn = concept_names(toks, entity)
        self._concept_item(rel, rel, cid, label, syn, entity, built, reasons, unmapped,
                           "filter of " + rel.kind + " " + rel.name)  # fmt: skip

    def _entity_guess(self, conj: list[tuple[Rel, exp.Expression]]) -> str | None:
        for ctx, node in conj:
            for c in node.find_all(exp.Column):
                r = resolve_column(self.cat, ctx, c.table or None, c.name)
                if isinstance(r, Leaf):
                    e = self.mapper.entity_of(r.table)
                    if e:
                        return e
        return None

    def _concept_item(
        self,
        rel: Rel,
        host: Rel,
        cid: str,
        label: str,
        syn: list[str],
        entity: str,
        built: Built | None,
        reasons: list[str],
        unmapped: list[dict[str, str]],
        how: str,
    ) -> Item:
        flags, notes = self._flags_for(host)
        payload: dict[str, Any] = {
            "id": cid, "entity": entity, "label": label, "synonyms": syn, "description": "",
            "expr": built.expr if built else None, "how": how,
        }  # fmt: skip
        if built is None:
            if unmapped:
                flags.append("unmapped")
                payload["unmapped"] = unmapped
                self.ex.unmapped.extend({**u, "item": cid} for u in unmapped)
                notes.append(
                    "blocked: unmapped attribute "
                    + ", ".join(f"{u['table']}.{u['column']}" for u in unmapped)
                )
            if reasons:
                flags.append("unsupported")
                notes.append("not executable: " + "; ".join(sorted(set(reasons))))
        elif built.long_literals:
            flags.append("long_literal")
            notes.append(
                "a string value in the filter is long or has spaces; it is not sent to a model"
            )
        item = self._add(
            "concept",
            f"concept|{entity}|{cid}",
            label,
            "structured" if rel.path.endswith(".json") else "static_code",
            payload,
            self._code_cite(host),
            {"entity": entity, "expr": built.expr if built else None, "unmapped": unmapped},
            flags=flags,
            notes=notes,
            drafted={"label": "source", "synonyms": "source"},
            comments=[c.text for c in host.comments if c.text],
        )
        if built is not None:
            item.payload["physical"] = sorted({f"{t}.{c}" for t, c in built.leaves})
        return item

    # -- output columns: flags, label maps, code lists -----------------------------------------
    def _columns(self, rel: Rel, top: Rel) -> None:
        if top.kind == "update":
            return
        for oc in rel.cols:
            e = oc.expr
            while isinstance(e, exp.Paren | exp.Alias):
                e = e.this
            if isinstance(e, exp.Case):
                self._case(rel, top, oc.name, e)
            elif isinstance(
                e,
                exp.In
                | exp.EQ
                | exp.NEQ
                | exp.GT
                | exp.GTE
                | exp.LT
                | exp.LTE
                | exp.And
                | exp.Or
                | exp.Between,
            ) and oc.name.lower().startswith(("is_", "has_")):
                self._flag_concept(rel, top, oc.name, e)

    def _flag_concept(self, rel: Rel, top: Rel, colname: str, cond: exp.Expression) -> None:
        try:
            built = self.builder.build(rel, cond)
            reasons: list[str] = []
            unmapped: list[dict[str, str]] = []
        except Unsupported as e:
            built, reasons, unmapped = None, [e.reason], []
        except Unmapped as e:
            built, reasons, unmapped = None, [], [{"table": e.table, "column": e.column}]
        entity = built.entity if built else self._entity_guess([(rel, cond)])
        if not entity:
            return
        toks = flag_words(colname) or _words(colname)
        cid, label, syn = concept_names(toks, entity)
        self._concept_item(rel, top, cid, label, syn, entity, built, reasons, unmapped,
                           f"flag column {colname}")  # fmt: skip

    def _case(self, rel: Rel, top: Rel, colname: str, case: exp.Case) -> None:
        ifs = case.args.get("ifs") or []
        operand = case.this
        arms: list[tuple[exp.Expression, exp.Expression]] = []
        for i in ifs:
            then = i.args.get("true")
            if then is not None:
                arms.append((i.this, then))
        if not arms:
            return
        thens = [
            literal_value(t)
            if isinstance(t, exp.Literal | exp.Neg)
            else (True if isinstance(t, exp.Boolean) and t.this else None)
            for _, t in arms
        ]
        if operand is not None:
            # CASE col WHEN 'A' THEN 'Active' ...: a label map for one column
            if not isinstance(operand, exp.Column):
                return
            pairs: dict[str, Any] = {}
            for (cond, _), then in zip(arms, thens, strict=True):
                v = literal_value(cond)
                if v is not None and isinstance(then, str):
                    pairs[str(v)] = then
            self._label_list(rel, top, operand, pairs, f"CASE on {operand.name}")
            return
        positive = [
            i
            for i, t in enumerate(thens)
            if isinstance(t, bool) or (t is not None and str(t).lower() in _POSITIVE)
        ]
        label_arms = [
            i
            for i, t in enumerate(thens)
            if isinstance(t, str)
            and str(t).lower() not in _POSITIVE | {"0", "n", "no", "false", "f", "off"}
        ]
        if positive and not label_arms:
            for i in positive[:1]:
                self._flag_concept(rel, top, colname, arms[i][0])
            return
        if label_arms:
            by_col: dict[str, dict[str, Any]] = {}
            col_node: dict[str, exp.Column] = {}
            for i in label_arms:
                cond, then = arms[i][0], str(thens[i])
                toks = _words(then)
                if not toks:
                    continue
                try:
                    built = self.builder.build(rel, cond)
                    reasons: list[str] = []
                    unmapped: list[dict[str, str]] = []
                except Unsupported as e:
                    built, reasons, unmapped = None, [e.reason], []
                except Unmapped as e:
                    built, reasons, unmapped = None, [], [{"table": e.table, "column": e.column}]
                entity = built.entity if built else self._entity_guess([(rel, cond)])
                if entity:
                    cid, label, syn = concept_names(toks, entity)
                    self._concept_item(rel, top, cid, label, syn, entity, built, reasons, unmapped,
                                       f"CASE arm '{then}' of {colname}")  # fmt: skip
                if isinstance(cond, exp.In | exp.EQ) and isinstance(cond.this, exp.Column):
                    vals = (
                        [literal_value(v) for v in cond.expressions]
                        if isinstance(cond, exp.In)
                        else [literal_value(cond.expression)]
                    )
                    key = cond.this.name.lower()
                    col_node[key] = cond.this
                    for v in vals:
                        if v is not None:
                            by_col.setdefault(key, {})[str(v)] = then
            for key, pairs in by_col.items():
                self._label_list(rel, top, col_node[key], pairs, f"CASE arms of {colname}")

    def _label_list(
        self, rel: Rel, top: Rel, col: exp.Column, pairs: dict[str, Any], how: str
    ) -> None:
        if not pairs:
            return
        r = resolve_column(self.cat, rel, col.table or None, col.name)
        if not isinstance(r, Leaf):
            return
        got = self.mapper.field_of(r.table, r.column)
        if got is None:
            self.ex.unmapped.append(
                {"table": r.table, "column": r.column, "item": f"code_list {col.name}"}
            )
            return
        entity, fld = got
        flags, notes = self._flags_for(top)
        self._add(
            "code_list",
            f"code_list|{entity}.{fld}|labels",
            f"{entity}.{fld} codes",
            "static_code",
            {"entity": entity, "field": fld, "values": pairs, "kind": "labels", "how": how},
            self._code_cite(top),
            {"entity": entity, "field": fld, "values": pairs},
            flags=flags,
            notes=notes,
            drafted={"values": "source"},
        )

    # -- update statements ---------------------------------------------------------------------
    def _update(self, rel: Rel) -> None:
        if rel.where is None:
            return
        for col, val in rel.sets:
            v = (
                literal_value(val)
                if isinstance(val, exp.Literal)
                else (True if isinstance(val, exp.Boolean) and val.this else None)
            )
            if not (isinstance(v, bool) or (v is not None and str(v).lower() in _POSITIVE)):
                continue
            conj = [(rel, c) for c in conjuncts(rel.where)]
            built, reasons, unmapped = self._built_all(conj)
            entity = built.entity if built else self._entity_guess(conj)
            if not entity:
                continue
            toks = flag_words(col) or _words(col)
            cid, label, syn = concept_names(toks, entity)
            self._concept_item(
                rel, rel, cid, label, syn, entity, built, reasons, unmapped, f"UPDATE sets {col}"
            )

    # -- lineage -------------------------------------------------------------------------------
    def _lineage(self, rel: Rel) -> None:
        for oc in rel.cols[:200]:
            e = oc.expr
            while isinstance(e, exp.Paren | exp.Alias):
                e = e.this
            leaves: list[str] = []
            derived = False
            for c in [e] if isinstance(e, exp.Column) else list(e.find_all(exp.Column)):
                r = resolve_column(self.cat, rel, c.table or None, c.name)
                if isinstance(r, Leaf):
                    leaves.append(f"{r.table}.{r.column}")
                elif isinstance(r, Derived):
                    derived = True
                    leaves.append(f"{r.rel}.{r.column}")
            if not leaves:
                continue
            sources = sorted(set(leaves))
            expr_sql = _short(e.sql(), 300)
            target = f"{rel.name}.{oc.name.lower()}"
            flags, notes = self._flags_for(rel)
            self._add(
                "lineage",
                f"lineage|{target}",
                target,
                "static_code",
                {
                    "target": target,
                    "sources": sources,
                    "expression": expr_sql,
                    "transform": "copy" if isinstance(e, exp.Column) else "expression",
                    "through_computed": derived,
                },
                self._code_cite(rel),
                {"target": target, "sources": sources, "expression": expr_sql},
                flags=[f for f in flags if f in ("opaque", "injection", "redacted_content")],
                notes=notes,
            )

    # ---- dbt ------------------------------------------------------------------------------
    def read_dbt(self, path: str, facts: DbtFacts) -> None:
        art = self.arts[path]
        for m in facts.models:
            for col, desc in m.columns.items():
                if not desc:
                    continue
                got = self._dbt_field(m.name, col)
                if got is None:
                    continue
                entity, fld = got
                self._add(
                    "field_def",
                    f"field_def|{entity}.{fld}",
                    f"{entity}.{fld}",
                    "structured",
                    {"entity": entity, "field": fld, "description": desc, "source": "dbt column description"},
                    Cite(kind="structured", path=path, sha256=art.sha256,
                         pointer=f"{m.pointer}/columns/{col}/description", quote=_short(desc, 200)),
                    {"entity": entity, "field": fld, "description": desc},
                    drafted={"description": "source"},
                )  # fmt: skip
        for a in facts.accepted:
            got = self._dbt_field(a.model, a.column)
            if got is None:
                continue
            entity, fld = got
            vals = {v: None for v in a.values}
            self._add(
                "code_list",
                f"code_list|{entity}.{fld}|accepted",
                f"{entity}.{fld} accepted values",
                "structured",
                {
                    "entity": entity,
                    "field": fld,
                    "values": vals,
                    "kind": "accepted_values",
                    "how": "dbt accepted_values test",
                },
                Cite(
                    kind="structured",
                    path=path,
                    sha256=art.sha256,
                    pointer=a.pointer,
                    quote=", ".join(a.values)[:200],
                ),
                {"entity": entity, "field": fld, "values": vals},
            )

    def _dbt_field(self, model: str, col: str) -> tuple[str, str] | None:
        """A model column's canonical field: through the model's own lineage when it is known,
        otherwise by the model name as a table name."""
        rel = self.cat.get(model)
        if rel is not None:
            r = resolve_column(self.cat, rel, None, col)
            if isinstance(r, Leaf):
                return self.mapper.field_of(r.table, r.column)
            return None
        return self.mapper.field_of(model, col)

    # ---- documents ----------------------------------------------------------------------------
    def read_doc(self, path: str, doc: ParsedDoc) -> list[tuple[Item, Any]]:
        art = self.arts[path]
        out: list[tuple[Item, Any]] = []
        hits = self.inj.get(path, {})

        def cite(start: int, end: int, quote: str) -> Cite:
            return Cite(kind="document", path=path, sha256=art.sha256, start_line=start,
                        end_line=end, page=art.page_of(start), quote=_short(quote, 300))  # fmt: skip

        def flags_at(start: int, end: int) -> list[str]:
            return ["injection"] if any(start <= ln <= end for ln in hits) else []

        for t in doc.terms:
            key = "term|" + " ".join(re.findall(r"[a-z0-9]+", t.term.lower()))
            item = self._add(
                "term", key, t.term, "static_doc",
                {"term": t.term, "definition": t.definition, "section": t.section, "how": t.how,
                 "claim": _claim_dict(t)},
                cite(t.start, t.end, t.quote),
                {"term": t.term, "definition": t.definition},
                flags=flags_at(t.start, t.end),
                drafted={"definition": "source"},
            )  # fmt: skip
            out.append((item, t))
        for ct in doc.code_tables:
            fld_guess = re.sub(r"(?i)\b(codes?|values?|table)\b", "", ct.heading).strip().lower()
            self._add(
                "code_list", f"code_list|doc|{path}|{ct.start}", f"{ct.heading}", "static_doc",
                {"entity": "", "field": "", "values": ct.codes, "kind": "documented", "field_hint": fld_guess,
                 "how": "code table in a document"},
                cite(ct.start, ct.end, ", ".join(f"{k}={v}" for k, v in list(ct.codes.items())[:8])),
                {"values": ct.codes, "hint": fld_guess},
                flags=flags_at(ct.start, ct.end),
                drafted={"values": "source"},
            )  # fmt: skip
        for fd in doc.fields:
            self._add(
                "field_def", f"field_def|doc|{fd.name.lower()}", fd.name, "static_doc",
                {"entity": "", "field": fd.name.lower(), "description": fd.description,
                 "values": fd.values, "source": "document table"},
                cite(fd.start, fd.end, fd.description),
                {"field": fd.name.lower(), "description": fd.description},
                flags=flags_at(fd.start, fd.end),
                drafted={"description": "source"},
            )  # fmt: skip
        return out

    def finish(self) -> Extraction:
        self._selected_sets()
        self.ex.items = list(self.order)
        return self.ex

    def _selected_sets(self) -> None:
        """A code list of the codes a concept's IN list selects."""
        for item in [i for i in self.order if i.type == "concept" and i.payload.get("expr")]:
            expr = item.payload["expr"]
            top = expr["all"] if list(expr) == ["all"] else [expr]
            for clause in top:
                if list(clause) == ["in"] and len(clause["in"]["values"]) >= 2:
                    fld, vals = clause["in"]["field"], clause["in"]["values"]
                    entity = item.payload["entity"]
                    v = {str(x): None for x in vals}
                    sel = self._add(
                        "code_list",
                        f"code_list|{entity}.{fld}|selected_by|{item.payload['id']}",
                        f"{entity}.{fld} codes selected by {item.payload['label']}",
                        item.origin,
                        {"entity": entity, "field": fld, "values": v, "kind": "selected_set",
                         "selected_by": item.payload["id"], "how": "IN list in a concept filter"},
                        item.citations[0],
                        {"entity": entity, "field": fld, "values": v},
                        flags=[f for f in item.flags if f in ("injection", "redacted_content")],
                    )  # fmt: skip
                    sel.notes = list(item.notes)


def _claim_dict(t: Any) -> dict[str, Any]:
    c = t.claim
    return {
        "codes": c.codes,
        "statuses": c.statuses,
        "thresholds": [
            {"measure": x.measure, "period": x.period, "op": x.op, "value": x.value, "text": x.text}
            for x in c.thresholds
        ],
    }
