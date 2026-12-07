"""Open exploration for ELLA: a bounded model loop over generic read-only tools."""

from .boundary import Boundary, injection_flags
from .config import (
    ALL_TOOLS,
    EXPLORATORY_LABEL,
    GOVERNED_TOOLS,
    BudgetLedger,
    Budgets,
    Entitlements,
    ExploreConfig,
    Mode,
)
from .errors import BudgetExhausted, ExploreError, Refused
from .governed import AskPathBackend, GovernedBackend, GovernedResult
from .guard import assert_governed
from .loop import ExploreLoop, ExploreResult
from .masking import ColumnClass, classify_column
from .promote import promote_finding
from .record import FindingRecord, QueryRecord, RunRecord, RunStore, StepRecord
from .replay import QueryReplay, replay_queries, what_the_model_saw
from .sandbox import Sandbox, SandboxLimits, SandboxResult, SandboxUnavailable
from .schema import SchemaCache
from .sources import (
    EXPLORE_FUNCTIONS,
    ExploreSource,
    Scope,
    SearchExploreSource,
    SqliteExploreSource,
)
from .toolbox import Shared, Toolbox

__all__ = [
    "ALL_TOOLS",
    "EXPLORATORY_LABEL",
    "EXPLORE_FUNCTIONS",
    "GOVERNED_TOOLS",
    "AskPathBackend",
    "Boundary",
    "BudgetExhausted",
    "BudgetLedger",
    "Budgets",
    "ColumnClass",
    "Entitlements",
    "ExploreConfig",
    "ExploreError",
    "ExploreLoop",
    "ExploreResult",
    "ExploreSource",
    "FindingRecord",
    "GovernedBackend",
    "GovernedResult",
    "Mode",
    "QueryRecord",
    "QueryReplay",
    "Refused",
    "RunRecord",
    "RunStore",
    "Sandbox",
    "SandboxLimits",
    "SandboxResult",
    "SandboxUnavailable",
    "SchemaCache",
    "Scope",
    "SearchExploreSource",
    "Shared",
    "SqliteExploreSource",
    "StepRecord",
    "Toolbox",
    "assert_governed",
    "classify_column",
    "injection_flags",
    "promote_finding",
    "replay_queries",
    "what_the_model_saw",
]
