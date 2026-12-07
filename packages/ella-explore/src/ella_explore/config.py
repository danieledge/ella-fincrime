"""Mode, budgets and entitlements. Plain data; the checks that use them are in code paths the
model cannot reach."""

from __future__ import annotations

import threading
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from enum import StrEnum

from .errors import BudgetExhausted


class Mode(StrEnum):
    EXPLORATION = "exploration"
    GOVERNED = "governed"


EXPLORATORY_LABEL = (
    "Exploratory. Produced by ad hoc queries or code that nobody has approved. "
    "It cannot be used for a recommendation, an indicator, an export or an evidence pack."
)

ALL_TOOLS = frozenset(
    {
        "list_sources", "describe", "run_query", "run_code", "show_rows", "scratchpad", "plan",
        "spawn_subtasks", "emit_view", "record_finding",
    }
)  # fmt: skip
GOVERNED_TOOLS = frozenset(
    {
        "list_sources", "describe", "run_governed_query", "show_rows", "scratchpad", "plan",
        "emit_view", "record_finding",
    }
)  # fmt: skip


@dataclass(frozen=True)
class Budgets:
    """Per-run limits. Each is enforced where the work happens, not in the prompt."""

    max_turns: int = 30
    max_tool_calls: int = 60
    max_queries: int = 25
    max_rows: int = 50_000  # rows fetched from sources, summed over the run
    max_bytes: int = 8_000_000  # bytes fetched from sources, summed over the run
    max_tokens: int = 250_000  # model tokens in and out
    max_seconds: float = 300.0  # wall clock for the whole run
    max_cost_usd: float = 2.0  # model spend, from reported cost
    max_code_runs: int = 10
    max_subtasks: int = 3
    max_parallel: int = 3
    per_query_rows: int = 5000
    per_query_bytes: int = 1_000_000
    query_timeout_s: float = 10.0
    max_scan_rows: int = 2_000_000  # estimated rows a statement may examine
    small_count_k: int = 5  # groups smaller than this are suppressed in what a model sees
    max_near_duplicates: int = 6  # queries per run that differ from each other only in constants

    def slice(self, share: float) -> Budgets:
        """A child's share of this budget. Counts round up so a small slice can still act."""
        share = max(0.05, min(1.0, share))

        def i(v: int) -> int:
            return max(1, int(v * share + 0.999))

        return replace(
            self,
            max_turns=i(self.max_turns),
            max_tool_calls=i(self.max_tool_calls),
            max_queries=i(self.max_queries),
            max_rows=i(self.max_rows),
            max_bytes=i(self.max_bytes),
            max_tokens=i(self.max_tokens),
            max_seconds=self.max_seconds * share,
            max_cost_usd=self.max_cost_usd * share,
            max_code_runs=i(self.max_code_runs),
            max_subtasks=0,  # depth one
        )


@dataclass(frozen=True)
class Entitlements:
    """What this user may reach. Tools never add to it.

    `sources` and `objects` restrict reads; `denied_columns` removes columns from schema,
    results and code inputs. `None` means unrestricted within the deployment's own scope.
    """

    subject: str
    roles: frozenset[str] = frozenset({"investigator"})
    tools: frozenset[str] = ALL_TOOLS | GOVERNED_TOOLS
    sources: frozenset[str] | None = None
    objects: frozenset[str] | None = None  # "source.object" names
    denied_columns: frozenset[str] = frozenset()  # "source.object.column"

    def allows_tool(self, name: str) -> bool:
        return name in self.tools

    def allows_source(self, source: str) -> bool:
        return self.sources is None or source in self.sources

    def allows_object(self, source: str, obj: str) -> bool:
        if not self.allows_source(source):
            return False
        return self.objects is None or f"{source}.{obj}" in self.objects

    def allows_column(self, source: str, obj: str, column: str) -> bool:
        return f"{source}.{obj}.{column}" not in self.denied_columns

    def narrowed(self, tools: frozenset[str]) -> Entitlements:
        """The same user with fewer tools. Used for subtasks: the intersection, never more."""
        return replace(self, tools=self.tools & tools)


class BudgetLedger:
    """Counters for one run or one slice of it. A child ledger charges its parent too, so a
    subtask cannot spend what the parent no longer has."""

    KINDS = (
        "turns", "tool_calls", "queries", "rows", "bytes", "tokens", "code_runs", "subtasks",
        "cost_usd",
    )  # fmt: skip

    def __init__(
        self,
        limits: Budgets,
        *,
        parent: BudgetLedger | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.limits = limits
        self._parent = parent
        self._clock = clock
        self._start = clock()
        self._lock = threading.Lock()
        self.used: dict[str, float] = dict.fromkeys(self.KINDS, 0.0)
        self._shapes: Counter[str] = Counter()

    def _limit(self, kind: str) -> float:
        return float(getattr(self.limits, f"max_{kind}"))

    def charge(self, kind: str, amount: float = 1.0) -> None:
        """Add to a counter, or raise `BudgetExhausted` without adding when it would not fit."""
        if self._parent is not None:
            self._parent.charge(kind, amount)
        with self._lock:
            limit = self._limit(kind)
            if self.used[kind] + amount > limit:
                if self._parent is not None:
                    self._parent.refund(kind, amount)
                raise BudgetExhausted(kind, limit, self.used[kind])
            self.used[kind] += amount

    def note_shape(self, shape: str) -> int:
        """Count one more query of this shape (a statement with its constants removed) in the run
        and return the count. Kept on the root ledger, so subtasks share it."""
        if self._parent is not None:
            return self._parent.note_shape(shape)
        with self._lock:
            self._shapes[shape] += 1
            return self._shapes[shape]

    def refund(self, kind: str, amount: float) -> None:
        with self._lock:
            self.used[kind] = max(0.0, self.used[kind] - amount)
        if self._parent is not None:
            self._parent.refund(kind, amount)

    def charge_up_to(self, kind: str, amount: float) -> float:
        """Charge as much as fits and return how much was charged (for rows and bytes, where
        a result can be cut to fit)."""
        with self._lock:
            room = max(0.0, self._limit(kind) - self.used[kind])
        take = min(room, amount)
        if self._parent is not None:
            take = min(take, max(0.0, self._parent._room(kind)))
        if take > 0:
            self.charge(kind, take)
        return take

    def _room(self, kind: str) -> float:
        with self._lock:
            r = max(0.0, self._limit(kind) - self.used[kind])
        return min(r, self._parent._room(kind)) if self._parent is not None else r

    def check_clock(self) -> None:
        elapsed = self._clock() - self._start
        if elapsed > self.limits.max_seconds:
            raise BudgetExhausted("seconds", self.limits.max_seconds, elapsed)
        if self._parent is not None:
            self._parent.check_clock()

    def remaining(self, kind: str) -> float:
        return self._room(kind)

    def seconds_left(self) -> float:
        left = self.limits.max_seconds - (self._clock() - self._start)
        return min(left, self._parent.seconds_left()) if self._parent is not None else left

    def snapshot(self) -> dict[str, float]:
        with self._lock:
            out = dict(self.used)
        out["seconds"] = round(self._clock() - self._start, 3)
        return out


@dataclass
class ExploreConfig:
    mode: Mode = Mode.EXPLORATION
    budgets: Budgets = field(default_factory=Budgets)
    tier: str = "T1"  # the model deployment's tier, for free-text and sandbox decisions
    max_result_chars: int = 12_000  # one tool result as the model sees it
    prompt_version: str = "explore/0.2.0"
    require_findings: bool = False  # ask once for record_finding before accepting an answer
    instructions: str = ""  # a use case's own rules, added to the system prompt
