"""Synthetic data for the search-index demo path.

`synthetic_indices` shapes the Phase 0 synthetic world (alerts, customers, accounts,
transactions, watchlist) as index documents with explicit mappings. `bulk_ndjson` renders
them as a bulk body for a loader. The connector itself never writes: loading is done by test
or demo tooling with its own credentials, and the only place that does it in this repo is
the optional integration test against a local container.
"""

from __future__ import annotations

import csv
import json
import sqlite3
from pathlib import Path
from typing import Any

KEYS = {
    "alerts": "alert_id",
    "customers": "customer_id",
    "accounts": "account_id",
    "transactions": "txn_id",
    "watchlist": "id",
}
_KEYWORD_FIELDS = {
    "alert_id",
    "scenario",
    "customer_id",
    "account_id",
    "txn_id",
    "id",
    "direction",
    "channel",
    "counterparty_id",
    "counterparty_country",
    "country",
    "risk_rating",
    "customer_type",
    "account_type",
    "currency",
    "list_name",
    "ts",
    "opened",
    "onboarded",
}
_DOUBLES = {"amount", "expected_monthly_turnover"}


def _mapping(sample: dict[str, Any]) -> dict[str, Any]:
    props: dict[str, Any] = {}
    for k, v in sample.items():
        if k in _DOUBLES:
            props[k] = {"type": "double"}
        elif k in _KEYWORD_FIELDS or k.endswith("_id") or k.startswith("window_"):
            props[k] = {"type": "keyword"}
        elif isinstance(v, int | float) and not isinstance(v, bool):
            props[k] = {"type": "double"}
        else:
            props[k] = {
                "type": "text",
                "fields": {"keyword": {"type": "keyword", "ignore_above": 256}},
            }
    return props


def synthetic_indices(world_dir: str | Path) -> dict[str, dict[str, Any]]:
    root = Path(world_dir)
    tables: dict[str, list[dict[str, Any]]] = {}
    db = sqlite3.connect(f"file:{root / 'warehouse.sqlite'}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    for t in ("customers", "accounts", "transactions"):
        tables[t] = [dict(r) for r in db.execute(f"SELECT * FROM {t}")]  # noqa: S608
    db.close()
    feed = json.loads((root / "feed" / "tm_alerts.json").read_text(encoding="utf-8"))
    tables["alerts"] = feed["records"] if isinstance(feed, dict) else feed
    with (root / "feed" / "watchlist.csv").open(encoding="utf-8", newline="") as fh:
        tables["watchlist"] = list(csv.DictReader(fh))
    out: dict[str, dict[str, Any]] = {}
    for name, rows in tables.items():
        key = KEYS[name]
        out[name] = {
            "mappings": _mapping(rows[0]),
            "docs": [{"_id": str(r[key]), **r} for r in rows],
        }
    return out


def bulk_ndjson(index: str, spec: dict[str, Any]) -> str:
    """Bulk body for one index. For a loader's use only; the connector cannot send it."""
    lines = []
    for d in spec["docs"]:
        doc = {k: v for k, v in d.items() if k != "_id"}
        lines.append(json.dumps({"index": {"_index": index, "_id": d["_id"]}}))
        lines.append(json.dumps(doc))
    return "\n".join(lines) + "\n"
