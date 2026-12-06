"""Linking documents to code, and finding where they disagree.

A defined term in a document is linked to a concept candidate from code when the term matches
the concept's name or synonyms (the same lexical rule the registry uses to resolve a user's
words). Linked pairs are compared:

  * the document says "segment W1, W2" and the code selects other codes,
  * the document defines the term by a threshold (turnover over x) and the code selects by
    segment code, or the reverse,
  * the document gives a different threshold from the code,
  * the document restricts to a status and the code does not, or names a different one.

Where the document's wording can be turned into a predicate by pattern (codes on the segment
field, a threshold on the matching measure field), that predicate is counted against the data
next to the code's predicate, so the owner sees how many rows each side would select and how
many are in only one. The document predicate exists for this comparison only. It never becomes a
concept.

Precedence follows the owner's decision of 2026-12-06 (docs/knowledge-bootstrap.md 16.3, row 4):
the code's selection is the default, the conflict is always raised, and triage use stays blocked
until the owner records a decision.
"""

from __future__ import annotations

import re
from typing import Any

from ella_concepts import ConceptDef, LexicalMatcher, compile_concept
from ella_connector_sdk import And, Cmp, InList, Predicate
from ella_domain import sha256_hex
from ella_tools.query import SemanticModel

from .model import Conflict, Item
from .predicates import expr_text
from .validate import Validator

_NEG_STATUS = re.compile(
    r"(?i)\b(?:not|excluding|other\s+than|except|without|never)\s+(?:be\s+|being\s+)?"
    r"(active|dormant|inactive|closed|open|suspended)\b"
)
_POSITIVE_STATUS = {"active", "open"}


def _tag(fld: str) -> str:
    f = fld.lower()
    if "segment" in f or f in ("seg", "seg_cd"):
        return "segment"
    if "status" in f:
        return "status"
    for m in (
        "turnover",
        "revenue",
        "income",
        "balance",
        "volume",
        "assets",
        "deposits",
        "value",
        "sales",
    ):
        if m in f:
            return m
    return f


def _clauses(expr: dict[str, Any]) -> list[tuple[str, str, Any]]:
    """(field, op, value) for the clauses of the top-level conjunction (and nested ones)."""
    out: list[tuple[str, str, Any]] = []
    ((k, body),) = expr.items()
    if k == "all":
        for c in body:
            out.extend(_clauses(c))
    elif k in ("eq", "ne", "gt", "gte", "lt", "lte"):
        out.append((body["field"], k, body["value"]))
    elif k == "in":
        out.append((body["field"], "in", list(body["values"])))
    elif k == "between":
        out.append((body["field"], "between", [body["low"], body["high"]]))
    elif k in ("any", "not"):
        out.append(("*", k, expr_text(expr)))
    return out


def link_terms(concepts: list[Item], terms: list[Item]) -> list[Item]:
    """Lexical links; returns the terms that found no concept, for the model step."""
    matcher = LexicalMatcher()
    unlinked: list[Item] = []
    for t in terms:
        hit = False
        for c in concepts:
            d = ConceptDef.model_validate(
                {
                    "id": c.payload["id"], "entity": c.payload["entity"], "label": c.payload["label"],
                    "synonyms": [s for s in c.payload.get("synonyms", []) if s], "expr": {"eq": {"field": "x", "value": 1}},
                }
            )  # fmt: skip
            if matcher.score(t.payload["term"], d) >= 1.0:
                add_link(t, c, "same_as", "lexical", t.citations[0].quote)
                hit = True
        if not hit:
            unlinked.append(t)
    return unlinked


def add_link(term: Item, concept: Item, relation: str, method: str, quote: str) -> None:
    term.links.append({"with": concept.id, "relation": relation, "method": method, "quote": quote})
    concept.links.append({"with": term.id, "relation": relation, "method": method, "quote": quote})


def _claim_predicate(
    claim: dict[str, Any], entity: str, schema: SemanticModel, observed: dict[str, dict[str, int]]
) -> tuple[Predicate | None, list[str]]:
    """The document's wording as a predicate, for counting only. Notes list what was left out."""
    fields = sorted(schema.fields(entity) or set())
    parts: list[Predicate] = []
    notes: list[str] = []
    if claim["codes"]:
        seg = next((f for f in fields if _tag(f) == "segment"), None)
        if seg:
            parts.append(InList(field=seg, value=list(claim["codes"])))
        else:
            notes.append("no segment field to read the document's codes against")
    for th in claim["thresholds"]:
        fld = next((f for f in fields if _tag(f) == th["measure"]), None)
        if fld is None:
            notes.append(f"no field for '{th['measure']}'")
            continue
        per = "monthly" if "monthly" in fld else "annual" if "annual" in fld else ""
        if th["period"] and per and th["period"] != per:
            notes.append(
                f"the document says {th['period']} {th['measure']}; the field is {per}: not compared"
            )
            continue
        parts.append(Cmp(op=th["op"], field=fld, value=th["value"]))
    pos = [s for s in claim["statuses"] if s in _POSITIVE_STATUS]
    sfield = next((f for f in fields if _tag(f) == "status"), None)
    if pos and sfield and not claim.get("negated"):
        seen = {k.lower(): k for k in observed.get(sfield, {})}
        vals = [seen[s] for s in pos if s in seen]
        if vals:
            parts.append(InList(field=sfield, value=list(vals)))
    if not parts:
        return None, notes
    return (parts[0] if len(parts) == 1 else And(args=parts)), notes


def detect(
    run_id: str,
    pairs: list[tuple[Item, Item]],
    schema: SemanticModel,
    validator: Validator | None,
    as_of: Any,
) -> list[Conflict]:
    out: list[Conflict] = []
    for term, concept in pairs:
        if not concept.payload.get("expr"):
            continue
        claim = dict(term.payload["claim"])
        claim["negated"] = sorted(
            {m.lower() for m in _NEG_STATUS.findall(term.payload["definition"])}
        )
        clauses = _clauses(concept.payload["expr"])
        diffs: list[dict[str, str]] = []
        seg_clauses = [c for c in clauses if _tag(c[0]) == "segment" and c[1] in ("in", "eq")]
        if claim["codes"]:
            if seg_clauses:
                code_vals = sorted(
                    {str(v) for _, op, val in seg_clauses for v in (val if op == "in" else [val])}
                )
                if code_vals != sorted(claim["codes"]):
                    diffs.append(
                        {
                            "kind": "values_differ",
                            "text": f"the document names codes {', '.join(claim['codes'])}; the code selects {', '.join(code_vals)}",
                        }
                    )
            else:
                used = (
                    ", ".join(sorted({c[0] for c in clauses if c[0] != "*"})) or "other conditions"
                )
                diffs.append(
                    {
                        "kind": "basis_differs",
                        "text": f"the document defines the term by segment codes ({', '.join(claim['codes'])}); the code selects by {used}",
                    }
                )
        for th in claim["thresholds"]:
            mine = [
                c
                for c in clauses
                if _tag(c[0]) == th["measure"] and c[1] in ("gt", "gte", "lt", "lte", "between")
            ]
            if not mine:
                used = (
                    ", ".join(sorted({c[0] for c in clauses if c[0] != "*"})) or "other conditions"
                )
                diffs.append(
                    {
                        "kind": "basis_differs",
                        "text": f"the document defines the term by {th['measure']} ({th['text']}); the code selects by {used}",
                    }
                )
            else:
                f, op, val = mine[0]
                if (op, val) != (th["op"], th["value"]) and op != "between":
                    diffs.append(
                        {
                            "kind": "threshold_differs",
                            "text": f"the document says {th['measure']} {th['op']} {th['value']:g}; the code has {f} {op} {val}",
                        }
                    )
        status_clauses = [c for c in clauses if _tag(c[0]) == "status"]
        pos = [s for s in claim["statuses"] if s in _POSITIVE_STATUS and s not in claim["negated"]]
        if pos:
            if not status_clauses:
                diffs.append(
                    {
                        "kind": "status_differs",
                        "text": f"the document limits the term to {', '.join(pos)} relationships; the code has no status condition",
                    }
                )
            else:
                _, op, val = status_clauses[0]
                have = {str(v).lower() for v in (val if op == "in" else [val])}
                if op in ("eq", "in") and not have & set(pos):
                    diffs.append(
                        {
                            "kind": "status_differs",
                            "text": f"the document says {', '.join(pos)}; the code selects status {', '.join(sorted(have))}",
                        }
                    )
        if not diffs:
            for a, b in ((term, concept), (concept, term)):
                for ln in a.links:
                    if ln["with"] == b.id:
                        ln["agrees"] = True
            continue
        data: dict[str, Any] = {"comparable": False, "differences": diffs}
        notes: list[str] = []
        if validator is not None:
            try:
                comp = compile_concept(
                    ConceptDef.model_validate(
                        {
                            "id": concept.payload["id"],
                            "entity": concept.payload["entity"],
                            "label": concept.payload["label"],
                            "expr": concept.payload["expr"],
                        }
                    ),
                    as_of=as_of,
                    fields=schema.fields,
                )
                observed = {}
                for f in schema.fields(concept.payload["entity"]) or set():
                    if _tag(f) == "status":
                        observed[f] = validator.distribution(concept.payload["entity"], f) or {}
                cp, notes = _claim_predicate(claim, concept.payload["entity"], schema, observed)
                if cp is not None:
                    counts = validator.compare(concept.payload["entity"], comp.predicate, cp)
                    if counts is not None:
                        data.update(comparable=True, **counts)
            except Exception as e:  # a failed comparison must not hide the conflict
                notes.append(f"comparison against data failed: {type(e).__name__}")
        if notes:
            data["notes"] = notes
        kinds = [d["kind"] for d in diffs]
        primary = kinds[0]
        cid = "cf_" + sha256_hex(f"{run_id}|{term.id}|{concept.id}")[:12]
        out.append(
            Conflict(
                id=cid,
                run_id=run_id,
                kind=primary,
                severity="medium" if set(kinds) == {"status_differs"} else "high",
                item_ids=[concept.id, term.id],
                summary="; ".join(d["text"] for d in diffs),
                document={
                    "term": term.payload["term"],
                    "definition": term.payload["definition"],
                    "citation": term.citations[0].model_dump(),
                    "reading": {k: claim[k] for k in ("codes", "thresholds", "statuses")},
                },
                code={
                    "concept": concept.payload["id"],
                    "predicate": expr_text(concept.payload["expr"]),
                    "citation": concept.citations[0].model_dump(),
                },
                data=data,
            )
        )
    return out


def duplicate_definitions(
    run_id: str, items: list[Item], validator: Validator | None, schema: SemanticModel, as_of: Any
) -> list[Conflict]:
    """Two code paths that define the same concept id with different predicates."""
    by_key: dict[str, list[Item]] = {}
    for i in items:
        if i.type == "concept" and i.payload.get("expr"):
            by_key.setdefault(i.key, []).append(i)
    out: list[Conflict] = []
    for key, group in by_key.items():
        if len(group) < 2:
            continue
        a, b = group[0], group[1]
        data: dict[str, Any] = {"comparable": False}
        if validator is not None:
            try:
                pa, pb = (
                    compile_concept(
                        ConceptDef.model_validate(
                            {
                                "id": g.payload["id"],
                                "entity": g.payload["entity"],
                                "label": g.payload["label"],
                                "expr": g.payload["expr"],
                            }
                        ),
                        as_of=as_of,
                        fields=schema.fields,
                    ).predicate
                    for g in (a, b)
                )
                c = validator.compare(a.payload["entity"], pa, pb)
                if c:
                    data.update(
                        comparable=True,
                        both=c["both"],
                        first_only=c["code_only"],
                        second_only=c["document_only"],
                    )
            except Exception:  # noqa: S110
                pass
        out.append(
            Conflict(
                id="cf_" + sha256_hex(f"{run_id}|{key}|dup")[:12],
                run_id=run_id,
                kind="code_vs_code",
                severity="high",
                item_ids=[g.id for g in group],
                summary="two code paths define this concept differently",
                document={},
                code={
                    "concept": a.payload["id"],
                    "predicates": [expr_text(g.payload["expr"]) for g in group],
                    "citations": [g.citations[0].model_dump() for g in group],
                },
                data=data,
            )
        )
    return out
