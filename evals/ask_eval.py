"""Eval harness stub for the ask path: business questions, an oracle predicate each.

Each case carries the question, the scripted model's reading of it (so the run is offline and
repeatable), and a direct SQL oracle against the synthetic warehouse. The score is predicate
correctness by result-set comparison: the rows the assistant's handle holds against the rows the
oracle returns, as sets of the key column (and in order when the case says order matters).
A real model is measured the same way by swapping the model behind `ask_model`.

    python -m evals.ask_eval            # prints a table and the score, exit 1 under 100 percent
"""

from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ella_api import Settings, create_app
from ella_llm import ScriptedAskModel
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from conftest import SPEC, hdr  # noqa: E402  (test principals; synthetic only)


@dataclass
class Case:
    question: str
    spec: dict[str, Any]  # what the model is scripted to plan
    oracle: str
    key: str
    ordered: bool = False
    terms: list[dict[str, str]] = field(default_factory=list)
    params: tuple[Any, ...] = ()


def f(field_: str, value: Any, op: str = "eq") -> dict[str, Any]:
    return {"kind": "field", "field": field_, "op": op, "value": value}


def tx(*filters: dict[str, Any], **kw: Any) -> dict[str, Any]:
    return {"entity": "transactions", "filters": list(filters), **kw}


def cust(*filters: dict[str, Any], **kw: Any) -> dict[str, Any]:
    return {"entity": "customers", "filters": list(filters), **kw}


def has_txn(*inner: dict[str, Any]) -> dict[str, Any]:
    return {"kind": "related", "entity": "transactions", "filters": list(inner)}


def window(days: int) -> dict[str, Any]:
    return {"kind": "window", "field": "ts", "period": "last_n_days", "n": days}


JOIN = (
    "SELECT DISTINCT c.customer_id FROM customers c JOIN accounts a ON a.customer_id=c.customer_id "
    "JOIN transactions t ON t.account_id=a.account_id WHERE "
)

CASES: list[Case] = [
    Case(
        "list 10 customers in GB",
        cust(f("country", "GB"), limit=10),
        "SELECT customer_id FROM customers WHERE country='GB' ORDER BY customer_id LIMIT 10",
        "customer_id",
        True,
    ),
    Case(
        "show 20 medium risk customers",
        cust(f("risk_rating", "medium"), limit=20),
        "SELECT customer_id FROM customers WHERE risk_rating='medium' ORDER BY customer_id LIMIT 20",
        "customer_id",
        True,
    ),
    Case(
        "customers who are not retail",
        cust(f("customer_type", "individual", "ne"), limit=100),
        "SELECT customer_id FROM customers WHERE customer_type<>'individual' ORDER BY customer_id LIMIT 100",
        "customer_id",
        True,
    ),
    Case(
        "customers in GB or DE",
        cust(f("country", ["GB", "DE"], "in"), limit=100),
        "SELECT customer_id FROM customers WHERE country IN ('GB','DE') ORDER BY customer_id LIMIT 100",
        "customer_id",
        True,
    ),
    Case(
        "customers onboarded in the last ten years",
        cust(
            {"kind": "window", "field": "onboarded", "period": "last_n_days", "n": 3650}, limit=100
        ),
        "SELECT customer_id FROM customers WHERE onboarded BETWEEN '2016-07-03' AND '2026-06-30' ORDER BY customer_id LIMIT 100",
        "customer_id",
        True,
    ),
    Case(
        "5 wholesale customers",
        {},
        "SELECT customer_id FROM customers WHERE segment_code IN ('W1','W2') AND status<>'closed' ORDER BY customer_id LIMIT 5",
        "customer_id",
        True,
    ),
    Case(
        "12 wholesale customers",
        {},
        "SELECT customer_id FROM customers WHERE segment_code IN ('W1','W2') AND status<>'closed' ORDER BY customer_id LIMIT 12",
        "customer_id",
        True,
    ),
    Case(
        "customers with a payment to XA in the last 90 days",
        cust(has_txn(f("counterparty_country", "XA"), window(90)), limit=100),
        JOIN
        + "t.counterparty_country='XA' AND t.ts BETWEEN '2026-04-01' AND '2026-06-30' ORDER BY 1 LIMIT 100",
        "customer_id",
        True,
    ),
    Case(
        "customers with a card payment over 200",
        cust(has_txn(f("channel", "card"), f("amount", 200, "gt")), limit=100),
        JOIN + "t.channel='card' AND t.amount>200 ORDER BY 1 LIMIT 100",
        "customer_id",
        True,
    ),
    Case(
        "customers with a debit over 900",
        cust(has_txn(f("direction", "debit"), f("amount", 900, "gt")), limit=50),
        JOIN + "t.direction='debit' AND t.amount>900 ORDER BY 1 LIMIT 50",
        "customer_id",
        True,
    ),
    Case(
        "transactions over 1000 in the last 30 days",
        tx(f("amount", 1000, "gt"), window(30), limit=100, order_by=["txn_id"]),
        "SELECT txn_id FROM transactions WHERE amount>1000 AND ts BETWEEN '2026-05-31' AND '2026-06-30' ORDER BY txn_id LIMIT 100",
        "txn_id",
        True,
    ),
    Case(
        "transactions to XB",
        tx(f("counterparty_country", "XB"), limit=100, order_by=["txn_id"]),
        "SELECT txn_id FROM transactions WHERE counterparty_country='XB' ORDER BY txn_id LIMIT 100",
        "txn_id",
        True,
    ),
    Case(
        "credits between 100 and 200",
        tx(
            f("direction", "credit"),
            f("amount", [100, 200], "between"),
            limit=100,
            order_by=["txn_id"],
        ),
        "SELECT txn_id FROM transactions WHERE direction='credit' AND amount BETWEEN 100 AND 200 ORDER BY txn_id LIMIT 100",
        "txn_id",
        True,
    ),
    Case(
        "total sent by country, top 5",
        tx(
            f("direction", "debit"),
            group_by=["counterparty_country"],
            aggregates=[{"fn": "sum", "field": "amount", "alias": "total"}],
            order_by=["-total", "counterparty_country"],
            limit=5,
        ),
        "SELECT counterparty_country FROM transactions WHERE direction='debit' GROUP BY 1 ORDER BY SUM(amount) DESC, 1 LIMIT 5",
        "counterparty_country",
        True,
    ),
    Case(
        "transactions per channel",
        tx(
            group_by=["channel"],
            aggregates=[{"fn": "count", "field": "*", "alias": "n"}],
            order_by=["-n", "channel"],
            limit=10,
        ),
        "SELECT channel FROM transactions GROUP BY 1 ORDER BY COUNT(*) DESC, 1 LIMIT 10",
        "channel",
        True,
    ),
    Case(
        "monthly volume",
        tx(
            group_by=["ts@month"],
            aggregates=[{"fn": "count", "field": "*", "alias": "n"}],
            order_by=["ts_month"],
            limit=60,
        ),
        "SELECT substr(ts,1,7) FROM transactions GROUP BY 1 ORDER BY 1 LIMIT 60",
        "ts_month",
        True,
    ),
    Case(
        "customers per country",
        cust(
            group_by=["country"],
            aggregates=[{"fn": "count", "field": "*", "alias": "n"}],
            order_by=["-n", "country"],
            limit=20,
        ),
        "SELECT country FROM customers GROUP BY 1 ORDER BY COUNT(*) DESC, 1 LIMIT 20",
        "country",
        True,
    ),
    Case(
        "average turnover by segment",
        cust(
            group_by=["segment_code"],
            aggregates=[{"fn": "avg", "field": "expected_monthly_turnover", "alias": "avg_t"}],
            order_by=["segment_code"],
            limit=10,
        ),
        "SELECT segment_code FROM customers GROUP BY 1 ORDER BY 1 LIMIT 10",
        "segment_code",
        True,
    ),
    Case(
        "closed customers",
        cust(f("status", "closed"), limit=100),
        "SELECT customer_id FROM customers WHERE status='closed' ORDER BY customer_id LIMIT 100",
        "customer_id",
        True,
    ),
    Case(
        "accounts opened in 2024",
        {
            "entity": "accounts",
            "filters": [f("opened", ["2024-01-01", "2024-12-31"], "between")],
            "limit": 100,
        },
        "SELECT account_id FROM accounts WHERE opened BETWEEN '2024-01-01' AND '2024-12-31' ORDER BY account_id LIMIT 100",
        "account_id",
        True,
    ),
]


def build(tmp: Path) -> tuple[TestClient, ScriptedAskModel]:
    script: dict[str, dict[str, Any]] = {}
    for c in CASES:
        if c.spec:
            entry: dict[str, Any] = {
                "understand": {"kind": "data_question", "terms": c.terms},
                "plan": {"queries": [{"label": "result", "spec": c.spec}]},
            }
            script[c.question] = entry
    model = ScriptedAskModel(script)
    client = TestClient(create_app(Settings(data_dir=tmp, auth_tokens=SPEC), ask_model=model))
    client.headers.update(hdr("ann"))
    return client, model


def oracle_keys(tmp: Path, case: Case) -> list[Any]:
    db = sqlite3.connect(f"file:{tmp / 'synth' / 'warehouse.sqlite'}?mode=ro", uri=True)
    try:
        return [r[0] for r in db.execute(case.oracle, case.params).fetchall()]
    finally:
        db.close()


def run_case(client: TestClient, tmp: Path, case: Case) -> dict[str, Any]:
    want = oracle_keys(tmp, case)
    out = client.post("/ask", json={"question": case.question}).json()
    if out.get("status") != "done" or not out.get("handles"):
        return {
            "question": case.question,
            "ok": False,
            "why": out.get("answer", {}).get("text", "no answer"),
        }
    rows = client.get(f"/handles/{out['handles'][0]['handle']}/rows?view=raw&limit=200").json()[
        "rows"
    ]
    got = [r[case.key] for r in rows]
    ok = (
        bool(want) and got == want
        if case.ordered
        else sorted(got, key=str) == sorted(want, key=str)
    )
    return {"question": case.question, "ok": ok, "got": len(got), "want": len(want),
            "why": "" if ok else "result sets differ"}  # fmt: skip


def run_all() -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        client, _ = build(tmp)
        results = [run_case(client, tmp, c) for c in CASES]
    right = sum(r["ok"] for r in results)
    return {
        "cases": len(results),
        "correct": right,
        "score": right / len(results),
        "results": results,
    }


def main() -> int:
    rep = run_all()
    for r in rep["results"]:
        print(
            ("PASS " if r["ok"] else "FAIL ")
            + r["question"]
            + ("" if r["ok"] else "  -> " + r["why"])
        )
    print(f"\npredicate correctness: {rep['correct']}/{rep['cases']} = {rep['score']:.0%}")
    (Path(tempfile.gettempdir()) / "ella-ask-eval.json").write_text(json.dumps(rep, indent=1))
    return 0 if rep["correct"] == rep["cases"] else 1


if __name__ == "__main__":
    sys.exit(main())
