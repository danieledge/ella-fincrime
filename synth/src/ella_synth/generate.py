"""Tiny deterministic synthetic world: customers, accounts, transactions, a mock TM feed.

Everything is drawn from `random.Random(seed)` and a fixed calendar, so the same seed gives
the same files. Names are made up from short word lists. Country codes XA, XB and XC are
fictional. Nothing here comes from a real person or institution.

Output directory layout:
  warehouse.sqlite     customers, accounts, transactions (file mode 0444)
  feed/tm_alerts.json  mock TM alert feed
  feed/watchlist.csv   synthetic watchlist of counterparty ids
  labels.json          ground truth per alert, kept apart from the feed
"""

from __future__ import annotations

import csv
import json
import os
import random
import sqlite3
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

START = date(2026, 1, 1)
END = date(2026, 6, 30)
WINDOW_START = "2026-06-15"
WINDOW_END = "2026-06-28"
CREATED = "2026-06-30"

FIRST = [
    "Alma",
    "Bruno",
    "Cleo",
    "Dara",
    "Elias",
    "Fenna",
    "Gideon",
    "Hana",
    "Idris",
    "Jonas",
    "Kira",
    "Lorcan",
    "Mina",
    "Nils",
    "Odile",
    "Pavel",
    "Quinn",
    "Rosa",
    "Stellan",
    "Talia",
    "Ulf",
    "Vera",
    "Wim",
    "Yara",
]
LAST = [
    "Ashdown",
    "Brannigan",
    "Calloway",
    "Dunmore",
    "Eastwick",
    "Fairlie",
    "Garrow",
    "Hollis",
    "Ingram",
    "Jessop",
    "Kestrel",
    "Lindqvist",
    "Marlowe",
    "Nairn",
    "Orsini",
    "Pemberton",
    "Quarles",
    "Rathbone",
    "Sutcliffe",
    "Thorne",
    "Underhill",
    "Vance",
    "Whitlock",
    "Yardley",
]
BIZ_A = ["Copper", "Juniper", "Saltmarsh", "Birchwood", "Tidewater", "Harrow", "Fennel", "Granite"]
BIZ_B = ["Bakery", "Market Stall", "Cafe", "Laundrette", "Garage", "Print Shop", "Deli", "Kiosk"]
CP_A = [
    "Cobalt",
    "Meridian",
    "Lantern",
    "Quarry",
    "Willow",
    "Anchor",
    "Beacon",
    "Summit",
    "Delta",
    "Ember",
    "Falcon",
    "Glacier",
]
CP_B = ["Freight", "Supplies", "Logistics", "Textiles", "Foods", "Energy", "Software", "Packaging"]

OK_COUNTRIES = ["GB", "GB", "GB", "DE", "FR", "IE"]
HIGH_RISK = ["XA", "XB", "XC"]


@dataclass
class World:
    out_dir: Path
    warehouse: Path
    feed_dir: Path
    labels: dict[str, dict[str, str]]
    alert_ids: list[str]


class _Builder:
    def __init__(self, seed: int) -> None:
        self.rng = random.Random(seed)
        # Own stream, so adding segments did not move any earlier draw.
        self.seg = random.Random(f"segments-{seed}")
        self.customers: list[dict[str, Any]] = []
        self.accounts: list[dict[str, Any]] = []
        self.txns: list[dict[str, Any]] = []
        self.counterparties: dict[str, tuple[str, str]] = {}
        self._make_counterparties()

    def _make_counterparties(self) -> None:
        names = [f"{a} {b} Ltd" for a in CP_A for b in CP_B]
        self.rng.shuffle(names)
        for i in range(1, 50):
            self.counterparties[f"CP-{i:04d}"] = (names.pop(), self.rng.choice(OK_COUNTRIES))
        for i in range(50, 54):
            self.counterparties[f"CP-{i:04d}"] = (names.pop(), HIGH_RISK[i % 3])
        for i in range(60, 63):
            self.counterparties[f"CP-{i:04d}"] = (names.pop(), "GB")
        self.watchlist_ids = ["CP-0060", "CP-0061", "CP-0062"]

    def normal_cp(self) -> str:
        return f"CP-{self.rng.randint(1, 49):04d}"

    def add_customer(self, n: int, kind: str, expected: float, risk: str) -> tuple[str, str]:
        cid, aid = f"CUST-{n:04d}", f"ACC-{n:04d}"
        if kind == "business":
            name = f"{BIZ_A[n % len(BIZ_A)]} {BIZ_B[(n // 2) % len(BIZ_B)]} {n}"
            occupation = "cash-intensive retail"
        else:
            name = f"{FIRST[n % len(FIRST)]} {LAST[(n * 7 + n // len(FIRST)) % len(LAST)]}"
            occupation = self.rng.choice(["teacher", "nurse", "electrician", "analyst", "driver"])
        if kind == "business":
            segment = "W1" if self.seg.random() < 0.5 else "W2"
        elif self.seg.random() < 0.15:
            segment = "W2"
        else:
            segment = "R1" if self.seg.random() < 0.6 else "R2"
        status = self.seg.choices(["active", "dormant", "closed"], weights=[80, 12, 8])[0]
        self.customers.append(
            {
                "customer_id": cid,
                "name": name,
                "customer_type": kind,
                "country": "GB",
                "risk_rating": risk,
                "occupation": occupation,
                "expected_monthly_turnover": expected,
                "onboarded": "2024-03-01",
                "segment_code": segment,
                "status": status,
            }
        )
        self.accounts.append(
            {
                "account_id": aid,
                "customer_id": cid,
                "account_type": "current",
                "currency": "GBP",
                "opened": "2024-03-01",
            }
        )
        return cid, aid

    def tx(self, aid: str, d: date, amount: float, direction: str, channel: str, cp: str) -> None:
        name, country = self.counterparties[cp]
        self.txns.append(
            {
                "account_id": aid,
                "ts": d.isoformat(),
                "amount": round(amount, 2),
                "direction": direction,
                "channel": channel,
                "counterparty_id": cp,
                "counterparty_name": name,
                "counterparty_country": country,
                "description": f"{direction} {channel}",
            }
        )

    def noise(self, aid: str, expected: float, salary: bool = True) -> None:
        r = self.rng
        for m in range(1, 7):
            if salary:
                self.tx(
                    aid,
                    date(2026, m, 25),
                    0.4 * expected,
                    "credit",
                    "bank_transfer",
                    self.normal_cp(),
                )
            for _ in range(r.randint(4, 8)):
                d = START + timedelta(days=r.randint(0, (END - START).days - 2))
                self.tx(
                    aid,
                    d,
                    r.uniform(15, 350),
                    "debit",
                    r.choice(["card", "bank_transfer"]),
                    self.normal_cp(),
                )
            if r.random() < 0.5:
                d = date(2026, m, r.randint(1, 20))
                self.tx(aid, d, r.uniform(50, 700), "credit", "cash", self.normal_cp())

    def window_day(self, lo: int = 0, hi: int = 13) -> date:
        return date.fromisoformat(WINDOW_START) + timedelta(days=self.rng.randint(lo, hi))

    # ---- true positives ----
    def tp_structuring(self, aid: str) -> None:
        for _ in range(self.rng.randint(5, 8)):
            self.tx(
                aid,
                self.window_day(),
                self.rng.uniform(9000, 9950),
                "credit",
                "cash",
                self.normal_cp(),
            )

    def tp_pass_through(self, aid: str) -> None:
        total_in = 0.0
        for _ in range(self.rng.randint(2, 3)):
            d = self.window_day(1, 7)
            amt = self.rng.uniform(15000, 22000)
            total_in += amt
            self.tx(aid, d, amt, "credit", "bank_transfer", self.normal_cp())
        out = total_in * self.rng.uniform(0.88, 0.96)
        half = out / 2
        self.tx(aid, self.window_day(8, 10), half, "debit", "bank_transfer", self.normal_cp())
        self.tx(aid, self.window_day(9, 12), out - half, "debit", "bank_transfer", self.normal_cp())

    def tp_geo(self, aid: str) -> None:
        for _ in range(self.rng.randint(3, 5)):
            cp = f"CP-{self.rng.randint(50, 53):04d}"
            self.tx(
                aid, self.window_day(), self.rng.uniform(3000, 9000), "debit", "bank_transfer", cp
            )

    def tp_watchlist(self, aid: str) -> None:
        cp = self.rng.choice(self.watchlist_ids)
        self.tx(aid, self.window_day(), self.rng.uniform(1500, 4000), "debit", "bank_transfer", cp)

    # ---- hard negatives: the same pattern, but routine for this customer ----
    def hn_structuring(self, aid: str) -> None:
        d = START + timedelta(days=self.rng.randint(0, 2))
        while d <= date.fromisoformat(WINDOW_END):
            self.tx(aid, d, self.rng.uniform(9000, 9900), "credit", "cash", self.normal_cp())
            d += timedelta(days=3)

    def hn_pass_through(self, aid: str) -> None:
        off = self.rng.randint(0, 2)
        d = date(2026, 1, 5) + timedelta(days=off)
        while d <= date(2026, 6, 25):
            amt = self.rng.uniform(13000, 15000)
            self.tx(aid, d, amt, "credit", "bank_transfer", self.normal_cp())
            self.tx(
                aid,
                d + timedelta(days=1),
                amt * self.rng.uniform(0.93, 0.97),
                "debit",
                "bank_transfer",
                self.normal_cp(),
            )
            d += timedelta(days=7)

    def hn_geo(self, aid: str) -> None:
        d = date(2026, 1, 3) + timedelta(days=self.rng.randint(0, 2))
        while d <= date.fromisoformat(WINDOW_END):
            self.tx(aid, d, self.rng.uniform(2600, 3400), "debit", "bank_transfer", "CP-0050")
            d += timedelta(days=7)


# (scenario, kind, rule id, customer type, expected monthly turnover)
_PLAN: list[tuple[str, str, str]] = (
    [("structuring", "true_positive", "STRUCT-CASH")] * 5
    + [("pass_through", "true_positive", "RAPID-MOVEMENT")] * 4
    + [("geo", "true_positive", "HIGH-RISK-GEO")] * 4
    + [("watchlist", "true_positive", "WATCHLIST-PAYMENT")] * 2
    + [("structuring", "hard_negative", "STRUCT-CASH")] * 3
    + [("pass_through", "hard_negative", "RAPID-MOVEMENT")] * 3
    + [("geo", "hard_negative", "HIGH-RISK-GEO")] * 2
)
_RULE_TEXT = {
    "STRUCT-CASH": "Repeated cash deposits just under the reporting threshold.",
    "RAPID-MOVEMENT": "Large inbound funds moved out again within days.",
    "HIGH-RISK-GEO": "Payments to jurisdictions on the high-risk list.",
    "WATCHLIST-PAYMENT": "Payment to a counterparty that matches the watchlist.",
}


def generate(out_dir: str | Path, seed: int = 7) -> World:
    out = Path(out_dir)
    feed = out / "feed"
    out.mkdir(parents=True, exist_ok=True)
    feed.mkdir(exist_ok=True)
    wh = out / "warehouse.sqlite"
    for f in (wh, feed / "tm_alerts.json", feed / "watchlist.csv", out / "labels.json"):
        f.unlink(missing_ok=True)

    b = _Builder(seed)
    plan = list(_PLAN)
    b.rng.shuffle(plan)

    alerts: list[dict[str, Any]] = []
    labels: dict[str, dict[str, str]] = {}
    n = 0
    for scenario, kind, rule in plan:
        n += 1
        biz = kind == "hard_negative" and scenario in {"structuring", "pass_through"}
        if kind == "true_positive":
            expected = round(b.rng.uniform(3000, 6000), -2)
        else:
            expected = {"structuring": 110_000.0, "pass_through": 60_000.0, "geo": 7_000.0}[
                scenario
            ]
        cid, aid = b.add_customer(n, "business" if biz else "individual", expected, "medium")
        if not biz:
            b.noise(aid, expected)
        getattr(b, f"{'tp' if kind == 'true_positive' else 'hn'}_{scenario}")(aid)
        alert_id = f"ALT-{n:04d}"
        name = b.customers[-1]["name"]
        alerts.append(
            {
                "alert_id": alert_id,
                "scenario": rule,
                "customer_id": cid,
                "account_id": aid,
                "created_date": CREATED,
                "window_start": WINDOW_START,
                "window_end": WINDOW_END,
                "score": round(b.rng.uniform(0.6, 0.95), 2),
                "status": "open",
                "narrative": f"Rule {rule} fired for {name} ({cid}) on account {aid}. {_RULE_TEXT[rule]}",
            }
        )
        labels[alert_id] = {
            "scenario": rule,
            "kind": kind,
            "expected_disposition": "ESCALATE"
            if kind == "true_positive"
            else "CLOSE_FALSE_POSITIVE",
        }
    for q in range(n + 1, n + 8):  # customers with no alert
        _, aid = b.add_customer(q, "individual", 4000.0, "low")
        b.noise(aid, 4000.0)

    b.txns.sort(key=lambda t: (t["ts"], t["account_id"], t["amount"], t["direction"]))
    for i, t in enumerate(b.txns, start=1):
        t["txn_id"] = f"T{i:06d}"

    _write_sqlite(wh, b)
    (feed / "tm_alerts.json").write_text(
        json.dumps({"records": alerts}, indent=1) + "\n", encoding="utf-8"
    )
    with (feed / "watchlist.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "name", "list_name"])
        for cp in b.watchlist_ids:
            w.writerow([cp, b.counterparties[cp][0], "synthetic-watchlist-1"])
    (out / "labels.json").write_text(
        json.dumps(labels, indent=1, sort_keys=True) + "\n", encoding="utf-8"
    )
    for f in (feed / "tm_alerts.json", feed / "watchlist.csv"):
        os.chmod(f, 0o444)  # read-only on disk, so the connector's privilege check is clean
    return World(out, wh, feed, labels, [a["alert_id"] for a in alerts])


def _write_sqlite(path: Path, b: _Builder) -> None:
    db = sqlite3.connect(path)
    db.executescript("""
    CREATE TABLE customers (customer_id TEXT PRIMARY KEY, name TEXT, customer_type TEXT, country TEXT,
        risk_rating TEXT, occupation TEXT, expected_monthly_turnover REAL, onboarded TEXT, segment_code TEXT, status TEXT);
    CREATE TABLE accounts (account_id TEXT PRIMARY KEY, customer_id TEXT, account_type TEXT,
        currency TEXT, opened TEXT);
    CREATE TABLE transactions (txn_id TEXT PRIMARY KEY, account_id TEXT, ts TEXT, amount REAL,
        direction TEXT, channel TEXT, counterparty_id TEXT, counterparty_name TEXT,
        counterparty_country TEXT, description TEXT);
    CREATE INDEX tx_acct_ts ON transactions (account_id, ts);
    """)
    for table, rows in (
        ("customers", b.customers),
        ("accounts", b.accounts),
        ("transactions", b.txns),
    ):
        cols = list(rows[0])
        db.executemany(
            f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",  # noqa: S608
            [tuple(r[c] for c in cols) for r in rows],
        )
    db.commit()
    db.close()
    os.chmod(path, 0o444)
