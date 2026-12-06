"""Pricing, cost and the hard budget. The budget fails closed.

Before a call, the worst case is estimated (input characters over three, a deliberately high
count, plus the full `max_tokens` at the output price) and reserved. If the reservation would
cross the per-run or per-day limit, the call is not made. If the budget store cannot be read
or written, the call is not made. After the call the reservation is replaced by the actual
cost from the provider's usage. A call that fails releases its reservation.

A model with no price cannot be budgeted and is refused, unless its pricing is declared as
free (a local model). Prices are per million tokens and come from configuration, because they
change and the provider's own table is the source of truth.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .errors import BudgetExceeded
from .port import ChatRequest


@dataclass(frozen=True)
class Pricing:
    input_per_mtok: float
    output_per_mtok: float
    cached_input_per_mtok: float | None = None  # default: same as input

    @classmethod
    def free(cls) -> Pricing:
        return cls(0.0, 0.0, 0.0)

    def cost(self, usage: dict[str, int]) -> float:
        inp = usage.get("input_tokens", 0)
        cached = min(usage.get("cached_input_tokens", 0), inp)
        rate_c = (
            self.input_per_mtok
            if self.cached_input_per_mtok is None
            else self.cached_input_per_mtok
        )
        return (
            (inp - cached) * self.input_per_mtok
            + cached * rate_c
            + usage.get("output_tokens", 0) * self.output_per_mtok
        ) / 1e6


@dataclass(frozen=True)
class BudgetPolicy:
    per_run_usd: float
    per_day_usd: float


def estimate_input_tokens(req: ChatRequest) -> int:
    import json

    chars = sum(len(m.content) + 16 for m in req.messages)
    chars += sum(
        len(json.dumps(t.parameters)) + len(t.description) + len(t.name) for t in req.tools
    )
    if req.json_schema:
        chars += len(json.dumps(req.json_schema))
    return chars // 3 + 8


_SCHEMA = """
CREATE TABLE IF NOT EXISTS spend (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    day TEXT NOT NULL,
    run_id TEXT NOT NULL,
    model TEXT NOT NULL,
    state TEXT NOT NULL,            -- reserved | final
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL,
    ts TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS spend_day ON spend(day);
CREATE INDEX IF NOT EXISTS spend_run ON spend(run_id);
"""


class Budget:
    def __init__(
        self,
        path: str | Path,
        policy: BudgetPolicy,
        *,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.policy = policy
        self._now = now
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.executescript(_SCHEMA)

    def _day(self) -> str:
        return self._now().astimezone(UTC).date().isoformat()

    def spent_today(self) -> float:
        return float(
            self._db.execute(
                "SELECT COALESCE(SUM(cost_usd),0) FROM spend WHERE day=?", (self._day(),)
            ).fetchone()[0]
        )

    def spent_run(self, run_id: str) -> float:
        return float(
            self._db.execute(
                "SELECT COALESCE(SUM(cost_usd),0) FROM spend WHERE run_id=?", (run_id,)
            ).fetchone()[0]
        )

    def reserve(self, run_id: str, model: str, pricing: Pricing | None, req: ChatRequest) -> int:
        if pricing is None:
            raise BudgetExceeded("no price is configured for this model, so it cannot be budgeted")
        est_in = estimate_input_tokens(req)
        est = pricing.cost({"input_tokens": est_in, "output_tokens": req.max_tokens})
        try:
            with self._lock:
                run, day = self.spent_run(run_id), self.spent_today()
                if run + est > self.policy.per_run_usd:
                    raise BudgetExceeded(
                        f"per-run budget would be exceeded ({run:.4f} spent, {est:.4f} reserved needed, "
                        f"limit {self.policy.per_run_usd:.4f} USD)"
                    )
                if day + est > self.policy.per_day_usd:
                    raise BudgetExceeded(
                        f"per-day budget would be exceeded ({day:.4f} spent, {est:.4f} needed, "
                        f"limit {self.policy.per_day_usd:.4f} USD)"
                    )
                cur = self._db.execute(
                    "INSERT INTO spend (day, run_id, model, state, input_tokens, output_tokens, cost_usd, ts) "
                    "VALUES (?,?,?,'reserved',?,?,?,?)",
                    (
                        self._day(),
                        run_id,
                        model,
                        est_in,
                        req.max_tokens,
                        est,
                        self._now().isoformat(),
                    ),
                )
                return int(cur.lastrowid or 0)
        except sqlite3.Error:
            raise BudgetExceeded("the budget store is unavailable; the call was not made") from None

    def settle(self, token: int, usage: dict[str, int], cost: float) -> None:
        try:
            with self._lock:
                self._db.execute(
                    "UPDATE spend SET state='final', input_tokens=?, output_tokens=?, cost_usd=? WHERE id=?",
                    (usage.get("input_tokens", 0), usage.get("output_tokens", 0), cost, token),
                )
        except sqlite3.Error:
            raise BudgetExceeded("the budget store is unavailable") from None

    def release(self, token: int) -> None:
        with self._lock:
            self._db.execute("DELETE FROM spend WHERE id=? AND state='reserved'", (token,))


_ = time  # the module is imported for callers that patch it in tests
