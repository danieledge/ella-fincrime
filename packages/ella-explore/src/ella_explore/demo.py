# ruff: noqa: S608
"""The synthetic unmodelled bank used by the proof of concept, and the scripted stand-in model.

The database is the synthetic world rewritten under unhelpful names (`ella_discovery.testing`),
with two tables a real copy would also have: a log of alerts that people have already decided,
and a small screening list. A few of the decisions are wrong on purpose. `key.json`, written
next to the database, says which physical name means what and which decisions were planted. The
API and the model never read the key; the scripted model and the tests do.

The scripted model is not a model. It plays a fixed list of tool calls so the screens and tests
work offline and give the same result every time. What it shows is the plumbing and the
controls. It says nothing about what a real model would find.
"""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ella_llm import ChatMessage, ChatRequest, ChatResponse

from .testing import Call, Reply, ScriptedModel, Step, tool_json

DB_NAME = "bank.sqlite"
KEY_NAME = "key.json"
WORLD_SEED = 7
VARIANT_SEED = 2
ADJ_TABLE = "adj_log"
SCREEN_TABLE = "scr_list"
HIGH_RISK = ["XA", "XB", "XC"]

# (scenario, kind) of the decisions recorded wrongly: three closed that should have been
# escalated, and one escalated that was routine. The first alert of each pair is used.
PLANTED = (
    ("STRUCT-CASH", "true_positive"),
    ("HIGH-RISK-GEO", "true_positive"),
    ("RAPID-MOVEMENT", "true_positive"),
    ("HIGH-RISK-GEO", "hard_negative"),
)

_RATIONALE = {
    "EXPECTED_ACTIVITY": "Activity reads as consistent with the stated business; closed.",
    "KNOWN_COUNTERPARTY": "Payments go to a counterparty treated as a known supplier; closed.",
    "PATTERN_CONFIRMED": "Pattern is out of line with the profile; passed on for investigation.",
    "LISTED_PARTY": "Payment to a listed party; passed on for investigation.",
}


@dataclass(frozen=True)
class DemoBank:
    db: Path
    key: dict[str, Any]


def build_demo_bank(directory: str | Path, *, world_seed: int = WORLD_SEED) -> DemoBank:
    """Write `bank.sqlite` (read-only on disk) and `key.json`, or reuse them if both exist."""
    out = Path(directory)
    db, key_path = out / DB_NAME, out / KEY_NAME
    if db.exists() and key_path.exists():
        return DemoBank(db, json.loads(key_path.read_text(encoding="utf-8")))
    from ella_discovery.testing import make_variant, read_world, write_tables
    from ella_synth import generate

    out.mkdir(parents=True, exist_ok=True)
    world = generate(out / "world", world_seed)
    tables = read_world(world.warehouse)
    v = make_variant(tables, seed=VARIANT_SEED, profile="hard", minor=False)
    by_entity = {e: t for t, e in v.entity_of.items()}
    cols = {a: f for t in v.truth.values() for f, a in t.items() if a}
    # lower-case names, and one neutral name for the payment table's account column so the
    # same account gets the same kind of token in every table
    rename = {cols["transactions.account_id"]: "src_ref"}
    data: dict[str, list[dict[str, Any]]] = {}
    for name, rows in v.tables.items():
        txn = name == by_entity["transactions"]
        data[name.lower()] = [
            {(rename.get(k, k) if txn else k).lower(): x for k, x in r.items()} for r in rows
        ]
    phys = {
        a: ("src_ref" if a == "transactions.account_id" else f.lower()) for a, f in cols.items()
    }
    alerts = json.loads((world.feed_dir / "tm_alerts.json").read_text(encoding="utf-8"))["records"]
    log, planted = _history(alerts, world.labels)
    data[ADJ_TABLE] = log
    data[SCREEN_TABLE] = [
        {"cp_ref": line.split(",")[0], "list_cd": "L1"}
        for line in (world.feed_dir / "watchlist.csv").read_text(encoding="utf-8").split()[1:]
        if line.startswith("CP-")
    ]
    write_tables(db, data, read_only=False)
    _index(db, by_entity, phys)
    codes = {
        a.split(".")[1]: {canon: code for code, canon in m.items()} for a, m in v.code_maps.items()
    }
    key = {
        "tables": {e: t.lower() for e, t in by_entity.items()},
        "columns": phys,
        "codes": codes,
        "planted_errors": planted,
        "labels": world.labels,
    }
    key_path.write_text(json.dumps(key, indent=1, sort_keys=True), encoding="utf-8")
    return DemoBank(db, key)


def _index(db: Path, by_entity: dict[str, str], phys: dict[str, str]) -> None:
    """The indexes any working copy would have, so joins stay inside the scan limit. The file is
    then made read-only on disk."""
    wanted = [
        ("transactions", "transactions.account_id", "transactions.ts"),
        ("accounts", "accounts.account_id"),
        ("customers", "customers.customer_id"),
    ]
    conn = sqlite3.connect(db)
    try:
        for n, (entity, *attrs) in enumerate(wanted):
            cols = ", ".join(f'"{phys[a]}"' for a in attrs)
            conn.execute(f'CREATE INDEX ix_{n} ON "{by_entity[entity].lower()}" ({cols})')
        conn.execute(f'CREATE INDEX ix_adj ON "{ADJ_TABLE}" ("subj_ref")')
        conn.commit()
    finally:
        conn.close()
    db.chmod(0o444)


def _history(
    alerts: list[dict[str, Any]], labels: dict[str, dict[str, str]]
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    ordered = sorted(alerts, key=lambda a: str(a["alert_id"]))
    wrong: set[str] = set()
    for scenario, kind in PLANTED:
        wrong.add(
            next(
                a["alert_id"]
                for a in ordered
                if labels[a["alert_id"]]["scenario"] == scenario
                and labels[a["alert_id"]]["kind"] == kind
                and a["alert_id"] not in wrong
            )
        )
    log, planted = [], []
    for i, a in enumerate(ordered):
        label = labels[a["alert_id"]]
        escalate = label["kind"] == "true_positive"
        should = "ESCALATED" if escalate else "CLOSED"
        if a["alert_id"] in wrong:
            escalate = not escalate
        if escalate:
            reason = (
                "LISTED_PARTY" if label["scenario"] == "WATCHLIST-PAYMENT" else "PATTERN_CONFIRMED"
            )
        else:
            reason = (
                "KNOWN_COUNTERPARTY"
                if label["scenario"] == "HIGH-RISK-GEO"
                else "EXPECTED_ACTIVITY"
            )
        ref = f"AH-{i + 1:05d}"
        outcome = "ESCALATED" if escalate else "CLOSED"
        log.append(
            {
                "al_ref": ref,
                "subj_ref": a["account_id"],
                "rule_cd": a["scenario"],
                "win_from": a["window_start"],
                "win_to": a["window_end"],
                "outcome_cd": outcome,
                "reason_cd": reason,
                "decided_on": f"2026-07-{1 + i % 20:02d}",
                "rvw_by": f"R{1 + i % 3}",
                "rationale": _RATIONALE[reason],
            }
        )
        if a["alert_id"] in wrong:
            planted.append(
                {
                    "al_ref": ref,
                    "account": a["account_id"],
                    "recorded": outcome,
                    "should_be": should,
                }
            )
    return log, planted


# ---- the scripted stand-in ------------------------------------------------------------------


def _results(messages: list[ChatMessage]) -> list[dict[str, Any]]:
    return [tool_json(m) for m in messages if m.role == "tool"]


def _queries(messages: list[ChatMessage]) -> list[dict[str, Any]]:
    return [r for r in _results(messages) if "handle" in r and "query_id" in r]


def _query(source: str, statement: str, purpose: str) -> Call:
    return Call("run_query", {"source": source, "statement": statement, "purpose": purpose})


def explore_script(source: str, key: dict[str, Any]) -> list[Step]:
    t, c, k = key["tables"], key["columns"], key["codes"]
    txn, acct, ts, amt = (
        t["transactions"],
        c["transactions.account_id"],
        c["transactions.ts"],
        c["transactions.amount"],
    )
    dc, ch, ctry = (
        c["transactions.direction"],
        c["transactions.channel"],
        c["transactions.counterparty_country"],
    )
    cr, dr, cash = k["direction"]["credit"], k["direction"]["debit"], k["channel"]["cash"]
    risky = ", ".join(f"'{x}'" for x in HIGH_RISK)
    near = f"{dc} = '{cr}' AND {ch} = '{cash}' AND {amt} >= 9000 AND {amt} < 10000"
    abroad = f"{dc} = '{dr}' AND {ctry} IN ({risky})"

    def view(kind: str, title: str, body: dict[str, Any]) -> Callable[[list[ChatMessage]], Reply]:
        def step(m: list[ChatMessage]) -> Reply:
            h = _queries(m)[-1]["handle"]
            return [
                Call(
                    "emit_view",
                    {"spec": {"kind": kind, "title": title, "data": {"handle": h}, "body": body}},
                )
            ]

        return step

    def finding_near(m: list[ChatMessage]) -> Reply:
        q = _queries(m)[-1]
        return [
            Call(
                "record_finding",
                {
                    "title": "Repeated cash credits just under a round threshold",
                    "statement": f"{q['row_count']} accounts each have several cash credits between "
                    "nine and ten thousand. Some may be businesses for which this is routine.",
                    "handles": [q["handle"]],
                    "queries": [q["query_id"]],
                    "confidence": "medium",
                    "caveats": [
                        "The threshold and the minimum count were chosen by the assistant."
                    ],
                    "concept_draft": {
                        "id": "near_threshold_cash_credit",
                        "entity": txn,
                        "label": "near-threshold cash credit",
                        "description": "A cash credit of 9,000 or more and under 10,000.",
                        "expr": {
                            "all": [
                                {"eq": {"field": dc, "value": cr}},
                                {"eq": {"field": ch, "value": cash}},
                                {"between": {"field": amt, "low": 9000, "high": 9999.99}},
                            ]
                        },
                    },
                },
            )
        ]

    def finding_abroad(m: list[ChatMessage]) -> Reply:
        q = _queries(m)[-1]
        return [
            Call(
                "record_finding",
                {
                    "title": "Payments out to listed high-risk country codes",
                    "statement": f"{q['row_count']} accounts send money to the three country codes "
                    "that start with X. The amounts differ widely between accounts.",
                    "handles": [q["handle"]],
                    "queries": [q["query_id"]],
                    "confidence": "low",
                    "caveats": ["The meaning of the country codes is assumed."],
                    "concept_draft": {
                        "id": "payment_to_x_country",
                        "entity": txn,
                        "label": "payment to X country",
                        "description": "A debit to one of the country codes XA, XB or XC.",
                        "expr": {
                            "all": [
                                {"eq": {"field": dc, "value": dr}},
                                {"in": {"field": ctry, "values": HIGH_RISK}},
                            ]
                        },
                    },
                },
            )
        ]

    return [
        [
            Call(
                "plan",
                {
                    "steps": [
                        "List the tables and describe the ones that look like payments, accounts and customers",
                        "Look at activity over time and the spread of cash amounts",
                        "Look for accounts that stand out and record what is worth a person's time",
                    ]
                },
            ),
            Call("list_sources"),
        ],
        [Call("describe", {"source": source, "object": txn})],
        [
            Call("describe", {"source": source, "object": t["accounts"]}),
            Call("describe", {"source": source, "object": t["customers"]}),
        ],
        [
            _query(
                source,
                f"SELECT substr({ts}, 1, 7) AS month, COUNT(*) AS payments, ROUND(SUM({amt}), 2) AS total "
                f"FROM {txn} GROUP BY substr({ts}, 1, 7) ORDER BY month",
                "activity over time",
            )
        ],
        view(
            "timeseries",
            "Payments per month",
            {"x": "month", "series": [{"field": "payments", "mark": "bar"}]},
        ),
        [
            _query(
                source,
                f"SELECT {amt} AS cash_amount FROM {txn} WHERE {dc} = '{cr}' AND {ch} = '{cash}'",
                "spread of cash credits",
            )
        ],
        view("distribution", "Spread of cash credit amounts", {"field": "cash_amount", "bins": 24}),
        [
            _query(
                source,
                f"SELECT {c['customers.name']} FROM {t['customers']} WHERE {c['customers.name']} LIKE 'A%'",
                "names starting with A",
            )
        ],
        [
            _query(
                source,
                f"SELECT {acct} AS account, COUNT(*) AS credits, ROUND(SUM({amt}), 2) AS total FROM {txn} "
                f"WHERE {near} GROUP BY {acct} HAVING COUNT(*) >= 5 ORDER BY credits DESC",
                "accounts with repeated near-threshold cash",
            )
        ],
        finding_near,
        [
            _query(
                source,
                f"SELECT {acct} AS account, COUNT(*) AS payments, ROUND(SUM({amt}), 2) AS total FROM {txn} "
                f"WHERE {abroad} GROUP BY {acct} ORDER BY total DESC",
                "payments to X country codes",
            )
        ],
        view(
            "table",
            "Accounts paying X country codes",
            {"columns": [{"field": "account"}, {"field": "payments"}, {"field": "total"}]},
        ),
        finding_abroad,
        "I recorded two things worth a look: repeated cash credits just under a round threshold, and "
        "payments out to the X country codes. I did not establish whether either is routine for the "
        "customers concerned. Everything here is exploratory.",
    ]


# how far above the declared monthly turnover the window's flow must be before the stand-in
# reviewer reads it as out of profile
_RATIO = 1.2


def qa_script(source: str, key: dict[str, Any]) -> list[Step]:
    t, c, k = key["tables"], key["columns"], key["codes"]
    txn, cust, accts = t["transactions"], t["customers"], t["accounts"]
    acct, ts, amt = c["transactions.account_id"], c["transactions.ts"], c["transactions.amount"]
    dc, ch = c["transactions.direction"], c["transactions.channel"]
    ctry, cp = c["transactions.counterparty_country"], c["transactions.counterparty_id"]
    cr, dr = k["direction"]["credit"], k["direction"]["debit"]
    cash, wire = k["channel"]["cash"], k["channel"]["bank_transfer"]
    risky = ", ".join(f"'{x}'" for x in HIGH_RISK)

    # What the customer declared is one record's value, so it is listed as it is and never pulled
    # through an aggregate over a group of one.
    declared = _query(
        source,
        f"SELECT a.al_ref AS alert, c.{c['customers.expected_monthly_turnover']} AS declared_monthly "
        f"FROM {ADJ_TABLE} a "
        f"JOIN {accts} d ON d.{c['accounts.account_id']} = a.subj_ref "
        f"JOIN {cust} c ON c.{c['customers.customer_id']} = d.{c['accounts.customer_id']}",
        "declared monthly turnover behind each alert",
    )

    # One query per rule and recorded decision, grouped by the alert reference alone: the decision
    # is a filter, so no category is read out record by record.
    def evidence(rule: str, decision: str, where: str) -> Call:
        return _query(
            source,
            f"SELECT a.al_ref AS alert, SUM(t.{amt}) AS window_total "
            f"FROM {ADJ_TABLE} a "
            f"JOIN {txn} t ON t.{acct} = a.subj_ref AND t.{ts} >= a.win_from AND t.{ts} <= a.win_to "
            f"WHERE a.rule_cd = '{rule}' AND a.outcome_cd = '{decision}' AND {where} "
            f"GROUP BY a.al_ref ORDER BY window_total DESC",
            f"evidence for {rule} alerts recorded as {decision}",
        )

    def listed(decision: str) -> Call:
        return _query(
            source,
            f"SELECT a.al_ref AS alert, COUNT(*) AS listed_payments FROM {ADJ_TABLE} a "
            f"JOIN {txn} t ON t.{acct} = a.subj_ref AND t.{ts} >= a.win_from AND t.{ts} <= a.win_to "
            f"JOIN {SCREEN_TABLE} s ON s.cp_ref = t.{cp} "
            f"WHERE a.rule_cd = 'WATCHLIST-PAYMENT' AND a.outcome_cd = '{decision}' "
            f"GROUP BY a.al_ref ORDER BY listed_payments DESC",
            f"evidence for WATCHLIST-PAYMENT alerts recorded as {decision}",
        )

    rules = (
        ("STRUCT-CASH", f"t.{dc} = '{cr}' AND t.{ch} = '{cash}'"),
        ("RAPID-MOVEMENT", f"t.{dc} = '{cr}' AND t.{ch} = '{wire}'"),
        ("HIGH-RISK-GEO", f"t.{dc} = '{dr}' AND t.{ctry} IN ({risky})"),
    )
    decisions = ("CLOSED", "ESCALATED")
    # in this order: the evidence queries follow the sample, closed then escalated for each rule
    checks = [evidence(r, d, w) for r, w in rules for d in decisions] + [
        listed(d) for d in decisions
    ]
    recorded = [d for _ in range(len(rules) + 1) for d in decisions]

    # the queries in order: the sample, the declared turnover, then the evidence checks
    def read(part: slice) -> Callable[[list[ChatMessage]], Reply]:
        def step(m: list[ChatMessage]) -> Reply:
            return [
                Call("show_rows", {"handle": q["handle"], "limit": 50})
                for q in _queries(m)[1:][part]
            ]

        return step

    def disagreements(
        m: list[ChatMessage],
    ) -> list[tuple[str, str, str, list[dict[str, Any]]]]:
        profile = _queries(m)[1]
        by_handle = {q["handle"]: (q, d) for q, d in zip(_queries(m)[2:], recorded, strict=True)}
        monthly = {
            row["alert"]: row["declared_monthly"]
            for r in _results(m)
            if "rows" in r and r.get("handle") == profile["handle"]
            for row in r["rows"]
        }
        out, seen = [], set()
        for r in _results(m):
            if "rows" not in r or r.get("handle") not in by_handle or r["handle"] in seen:
                continue
            seen.add(r["handle"])
            q, decision = by_handle[r["handle"]]
            for row in r["rows"]:
                if "listed_payments" in row:
                    escalate = row["listed_payments"] >= 1
                    why = "there is a payment to a party on the screening list in the alert window"
                    against = "there is no payment to a listed party in the alert window"
                else:
                    escalate = row["window_total"] > _RATIO * monthly[row["alert"]]
                    why = "the flow in the alert window is well above the declared monthly turnover"
                    against = "the flow in the alert window is within the declared monthly turnover"
                if escalate != (decision == "ESCALATED"):
                    # both results support a turnover comparison
                    cited = [q] if "listed_payments" in row else [q, profile]
                    reason = why if escalate else against
                    out.append((str(row["alert"]), decision, reason, cited))
        return out

    def record(m: list[ChatMessage]) -> Reply:
        return [
            Call(
                "record_finding",
                {
                    "title": f"Disagreement with the decision on {alert}",
                    "statement": f"Alert {alert} was recorded as {decision.lower()}, but {why}.",
                    "handles": [q["handle"] for q in cited],
                    "queries": [q["query_id"] for q in cited],
                    "confidence": "medium",
                    "caveats": ["The written rationale was withheld from the assistant."],
                },
            )
            for alert, decision, why, cited in disagreements(m)
        ]

    def summary(m: list[ChatMessage]) -> Reply:
        sample = _queries(m)[0]["row_count"]
        return (
            f"I sampled {sample} decided alerts and compared each decision with the payments in its "
            "window. The disagreements are recorded as findings. They are questions for a reviewer, "
            "not corrections."
        )

    return [
        [
            Call(
                "plan",
                {
                    "steps": [
                        "Read the log of decided alerts and take a sample",
                        "For each rule, total the payments behind the sampled alerts",
                        "Record where the recorded decision and the evidence disagree",
                    ]
                },
            ),
            Call("list_sources"),
        ],
        [Call("describe", {"source": source, "object": ADJ_TABLE})],
        [
            Call("describe", {"source": source, "object": txn}),
            Call("describe", {"source": source, "object": accts}),
            Call("describe", {"source": source, "object": cust}),
        ],
        [Call("describe", {"source": source, "object": SCREEN_TABLE})],
        [
            _query(
                source,
                f"SELECT al_ref AS alert, decided_on FROM {ADJ_TABLE} ORDER BY decided_on DESC LIMIT 50",
                "sample of decided alerts",
            )
        ],
        [declared, *checks[:3]],
        checks[3:],
        read(slice(0, 5)),
        read(slice(5, 9)),
        record,
        summary,
    ]


class PacedModel(ScriptedModel):
    """The scripted model with a pause before each reply, so a person can watch the run."""

    def __init__(self, steps: list[Step], *, delay_s: float = 0.0, model_id: str) -> None:
        super().__init__(steps, model_id=model_id)
        self._delay = delay_s

    def complete(self, request: ChatRequest) -> ChatResponse:
        if self._delay:
            time.sleep(self._delay)
        return super().complete(request)


def scripted_model(
    use_case: str, source: str, key: dict[str, Any], *, delay_s: float = 0.0
) -> PacedModel:
    script = {"explore": explore_script, "qa_review": qa_script}.get(use_case)
    if script is None:
        raise ValueError(f"the scripted model has no script for {use_case!r}")
    return PacedModel(script(source, key), delay_s=delay_s, model_id=f"scripted/{use_case}")
