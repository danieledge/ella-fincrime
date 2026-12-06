"""Scripted, deterministic stand-in for the ask graph's model. No network, no key.

It reads the JSON payload the graph sends (task, question, schema, resolved concepts, handle
summaries) and answers with rules, a per-question script, or a per-task override hook. The
graph does not depend on it: any `ChatModelPort` that returns the same JSON shapes works.
Every request is recorded so tests can assert on exactly what a real model would have seen.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from .port import ChatRequest, ChatResponse

Hook = Callable[[dict[str, Any]], dict[str, Any]]
_SURR = r"[A-Z]+_\d+"


def _norm(q: str) -> str:
    return re.sub(r"\s+", " ", q.strip().lower().rstrip("?.!"))


def _concept(payload: dict[str, Any], *words: str) -> str | None:
    for c in payload.get("resolved_concepts", []):
        if any(w in c["label"].lower() or w in c["concept_id"] for w in words):
            return str(c["concept_id"])
    return None


def _understand(p: dict[str, Any]) -> dict[str, Any]:
    q = p["question"]
    n = _norm(q)
    m = re.match(r"(?P<term>[a-z ]+?) (?:means|is defined as) segment (?P<codes>.+)$", n)
    if m:
        codes = [c.upper() for c in re.split(r"\s*(?:,|\bor\b|\band\b)\s*", m["codes"]) if c]
        term = m["term"].strip()
        return {
            "kind": "concept_teaching",
            "teach": {
                "id": term.replace(" ", "_") + "_customer",
                "label": term + " customer",
                "synonyms": [term],
                "entity": "customers",
                "expr": {"in": {"field": "segment_code", "values": codes}},
                "description": f"Customers in segment {' or '.join(codes)}.",
            },
        }
    if re.search(r"\b(delete|update|drop|insert|close|escalate|assign|send|email)\b", n):
        return {
            "kind": "unsupported",
            "reason": "I can only read data and describe it. I cannot change anything.",
        }
    if re.search(r"\b(by (country|channel|month)|as a graph|those)\b", n):
        return {"kind": "follow_up", "terms": []}
    terms = []
    word = re.search(r"\b\d+ ([a-z]+) customers\b", n)
    if word:
        terms.append({"text": word[1], "entity": "customers"})
    if "high-risk" in n or "high risk" in n:
        terms.append({"text": "high-risk countries", "entity": "transactions"})
    if re.search(r"\brecent\b", n):
        terms.append({"text": "recent", "entity": "transactions"})
    if "dormant" in n:
        terms.append({"text": "dormant", "entity": "customers"})
    return {"kind": "data_question", "terms": terms}


def _plan(p: dict[str, Any]) -> dict[str, Any]:
    q = p["question"]
    n = _norm(q)
    prev = (p.get("previous") or {}).get("queries") or []
    if prev and re.search(r"\bby country\b", n):
        spec = json.loads(json.dumps(prev[0]["spec"]))
        ent = spec["entity"]
        spec.update(
            group_by=["country" if ent == "customers" else "counterparty_country"],
            aggregates=[{"fn": "count", "field": "*", "alias": "n"}],
            order_by=["-n"], limit=50, fields=None,
        )  # fmt: skip
        return {"queries": [{"label": "by country", "spec": spec}]}
    if prev and "graph" in n:
        h = p["previous"]["handles"][0]
        return {
            "queries": [
                {
                    "label": "edges",
                    "spec": {
                        "entity": "transactions",
                        "filters": [
                            {
                                "kind": "related",
                                "entity": "accounts",
                                "filters": [
                                    {"kind": "in_handle", "handle": h["handle"], "column": "customer_id", "field": "customer_id"}
                                ],
                            }
                        ],
                        "group_by": ["account_id", "counterparty_id"],
                        "aggregates": [
                            {"fn": "count", "field": "*", "alias": "n"},
                            {"fn": "sum", "field": "amount", "alias": "total"},
                        ],
                        "order_by": ["-total"], "limit": 100,
                    },
                }
            ]
        }  # fmt: skip
    m = re.search(r"(\d+) ([a-z]+) customers", n)
    if m:
        cid = _concept(p, m[2])
        flt = [{"kind": "concept", "concept_id": cid}] if cid else []
        return {
            "queries": [
                {
                    "label": "customers",
                    "spec": {"entity": "customers", "filters": flt, "limit": int(m[1])},
                }
            ]
        }
    m = re.search(
        rf"(\d+) customers with (?:recent )?transactions to ({_SURR.lower()}|{_SURR})", q, re.I
    )
    if m:
        inner: list[dict[str, Any]] = [
            {"kind": "field", "field": "counterparty_id", "op": "eq", "value": m[2].upper()}
        ]
        rc = _concept(p, "recent")
        inner.insert(
            0,
            {"kind": "concept", "concept_id": rc}
            if rc
            else {"kind": "window", "field": "ts", "period": "last_n_days", "n": 30},
        )
        spec = {
            "entity": "customers",
            "filters": [{"kind": "related", "entity": "transactions", "filters": inner}],
            "limit": int(m[1]),
        }
        return {"queries": [{"label": "customers", "spec": spec}]}
    m = re.search(rf"where did ({_SURR})(?:'s)? money go (last month|recently)", q, re.I)
    if m:
        who = {
            "kind": "related",
            "entity": "accounts",
            "filters": [{"kind": "field", "field": "customer_id", "value": m[1].upper()}],
        }
        win: dict[str, Any] = {"kind": "window", "field": "ts", "period": "last_month"}
        if m[2] == "recently":
            win = {"kind": "window", "field": "ts", "period": "last_n_days", "n": 30}
        base = [who, win, {"kind": "field", "field": "direction", "value": "debit"}]
        flow = {
            "entity": "transactions", "filters": base,
            "group_by": ["account_id", "counterparty_country"],
            "aggregates": [{"fn": "count", "field": "*", "alias": "n"}, {"fn": "sum", "field": "amount", "alias": "total"}],
            "order_by": ["-total"], "limit": 50,
        }  # fmt: skip
        out = [{"label": "flow by country", "spec": flow}]
        hr = _concept(p, "high-risk", "high_risk")
        if hr:
            out.append(
                {
                    "label": "figures: high-risk countries",
                    "spec": {
                        "entity": "transactions",
                        "filters": [*base, {"kind": "concept", "concept_id": hr}],
                        "aggregates": [
                            {"fn": "count", "field": "*", "alias": "n"},
                            {"fn": "sum", "field": "amount", "alias": "total"},
                        ],
                        "limit": 1,
                    },
                }
            )
        return {"queries": out}
    return {"queries": []}


def _views(p: dict[str, Any]) -> dict[str, Any]:
    views: list[dict[str, Any]] = []
    for h in p["handles"]:
        label = h.get("label", "")
        cols = [c["name"] for c in h["schema"]]
        base = {"title": (label or "Result").capitalize()}
        if label.startswith("figures"):
            sample = (h["summary"].get("sample") or [{}])[0]
            tiles = [
                {"label": k, "handle": h["handle"], "field": k}
                for k, v in sample.items()
                if isinstance(v, int | float)
            ]
            views.append(
                {
                    "kind": "stat-tiles",
                    "title": base["title"],
                    "body": {
                        "tiles": tiles
                        or [{"label": "rows", "handle": h["handle"], "field": cols[0]}]
                    },
                }
            )
            continue
        if label == "edges":
            views.append(
                {
                    "kind": "graph",
                    "title": "Money moving between accounts and merchants",
                    "data": {"edges": h["handle"]},
                    "body": {"layout": "force", "edgeWeight": "total"},
                }
            )
            continue
        if label.startswith("flow") and len(cols) >= 3:
            views.append(
                {
                    "kind": "sankey",
                    "title": "Where the money went",
                    "data": {"handle": h["handle"]},
                    "body": {
                        "source": cols[0],
                        "target": cols[1],
                        "value": "total",
                        "valueFormat": "currency",
                    },
                }
            )
        views.append(
            {"kind": "table", "title": base["title"], "data": {"handle": h["handle"]},
             "body": {"columns": [{"field": c, "label": c.replace("_", " ")} for c in cols[:12]]}}
        )  # fmt: skip
    return {"views": views[:4]}


def _answer(p: dict[str, Any]) -> dict[str, Any]:
    parts = []
    for h in p["handles"]:
        label = h.get("label") or "result"
        sm = h["summary"]
        sample = (sm.get("sample") or [{}])[0]
        if label.startswith("figures"):
            nums = {k: v for k, v in sample.items() if isinstance(v, int | float)}
            if nums.get("n"):
                parts.append(
                    f"Yes. {nums['n']} payments totalling {nums.get('total', 0)} went to high-risk countries ({h['handle']})."
                )
            else:
                parts.append(
                    f"No payments went to high-risk countries in that period ({h['handle']})."
                )
        elif label.startswith("flow"):
            tot = next((s["sum"] for k, s in sm.get("stats", {}).items() if k == "total"), 0)
            parts.append(
                f"Money out went to {sm['row_count']} destinations, {tot} in total ({h['handle']})."
            )
        else:
            parts.append(
                f"{label.capitalize()}: {sm['row_count']} row{'s' if sm['row_count'] != 1 else ''} ({h['handle']})."
            )
    return {"text": " ".join(parts) or "Nothing matched."}


class ScriptedAskModel:
    def __init__(
        self,
        script: dict[str, dict[str, Any]] | None = None,
        *,
        overrides: dict[str, Hook] | None = None,
        model_id: str = "fake-ask/1",
    ) -> None:
        self._script = {_norm(k): v for k, v in (script or {}).items()}
        self._over = overrides or {}
        self._model_id = model_id
        self.requests: list[ChatRequest] = []

    @property
    def model_id(self) -> str:
        return self._model_id

    def complete(self, request: ChatRequest) -> ChatResponse:
        self.requests.append(request)
        p = json.loads(request.messages[-1].content)
        task = p["task"]
        if task in self._over:
            out = self._over[task](p)
        else:
            entry = self._script.get(_norm(p.get("question", "")), {})
            key = {
                "understand_request": "understand",
                "plan_query": "plan",
                "choose_views": "views",
                "compose_answer": "answer",
            }.get(task, "")
            if key in entry:
                out = entry[key]
            elif task == "understand_request":
                out = _understand(p)
            elif task == "plan_query":
                out = _plan(p)
            elif task == "choose_views":
                out = _views(p)
            elif task == "compose_answer":
                out = _answer(p)
            elif task == "repair_view":
                out = {}
            else:
                out = {}
        return ChatResponse(content=json.dumps(out, sort_keys=True), model_id=self._model_id)

    def all_prompt_text(self) -> str:
        return "\n".join(m.content for r in self.requests for m in r.messages)
