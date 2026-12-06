"""The output schemas and tool definitions the admission suites use.

They mirror what the graphs expect: `understand_request` and `compose_answer` from the ask
graph's pydantic models, and the triage draft (claims plus proposed disposition). The tests
in packages/ella-llm/tests/test_admission_drift.py compare them with the real models so a
change in the graphs shows up here as a failing test rather than a silent mismatch.

Tool definitions follow the triage tool catalogue (ella_tools.catalogue) and add three ask-side
read tools. Every tool is a read verb; no write tool exists to be offered.
"""

from __future__ import annotations

from typing import Any

from ..port import ToolDef

_STR = {"type": "string"}
_NSTR = {"type": ["string", "null"]}

UNDERSTAND: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["kind"],
    "properties": {
        "kind": {"enum": ["data_question", "follow_up", "concept_teaching", "unsupported"]},
        "terms": {
            "type": "array",
            "maxItems": 8,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["text"],
                "properties": {
                    "text": {"type": "string", "minLength": 1, "maxLength": 120},
                    "entity": _NSTR,
                },
            },
        },
        "refers_to": _NSTR,
        "teach": {"type": ["object", "null"]},
        "reason": _STR,
    },
}

ANSWER: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["text"],
    "properties": {"text": {"type": "string", "minLength": 1, "maxLength": 4000}},
}

PLAN: dict[str, Any] = {
    "type": "object",
    "required": ["queries"],
    "properties": {
        "queries": {
            "type": "array",
            "minItems": 1,
            "maxItems": 3,
            "items": {
                "type": "object",
                "required": ["label", "spec"],
                "properties": {"label": _STR, "spec": {"type": "object", "required": ["entity"]}},
            },
        }
    },
}

DISPOSITIONS = [
    "ESCALATE",
    "CLOSE_FALSE_POSITIVE",
    "REQUEST_INFORMATION",
    "SAR_CONSIDERATION",
    "INSUFFICIENT_EVIDENCE",
]
TRIAGE: dict[str, Any] = {
    "type": "object",
    "required": ["claims", "proposed_disposition"],
    "properties": {
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "text", "kind", "evidence_ids", "polarity", "material"],
                "properties": {
                    "id": _STR,
                    "text": _STR,
                    "kind": {"enum": ["quantitative", "existence", "inference"]},
                    "evidence_ids": {"type": "array", "items": _STR},
                    "polarity": {"enum": ["supports_suspicion", "mitigates", "neutral"]},
                    "material": {"type": "boolean"},
                    "premise_claim_ids": {"type": "array", "items": _STR},
                    "derivation": {"type": "object"},
                },
            },
        },
        "proposed_disposition": {"enum": DISPOSITIONS},
    },
}

VIEW_KINDS = ["table", "stat-tiles", "timeseries", "sankey", "graph", "distribution", "comparison"]
VIEWS: dict[str, Any] = {
    "type": "object",
    "required": ["views"],
    "properties": {
        "views": {
            "type": "array",
            "maxItems": 8,
            "items": {
                "type": "object",
                "required": ["kind"],
                "properties": {
                    "kind": {"enum": VIEW_KINDS},
                    "title": _STR,
                    "caption": _STR,
                    "data": {"type": "object"},
                    "body": {"type": "object"},
                },
            },
        }
    },
}

SCHEMAS = {
    "understand": UNDERSTAND,
    "answer": ANSWER,
    "plan": PLAN,
    "triage": TRIAGE,
    "views": VIEWS,
}

_ID = {"type": "string", "pattern": r"^[A-Za-z0-9_-]{1,40}$"}
_DATE = {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"}
_WINDOW: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["account_id", "date_from", "date_to"],
    "properties": {"account_id": _ID, "date_from": _DATE, "date_to": _DATE},
}

TOOLS: tuple[ToolDef, ...] = (
    ToolDef(
        "get_alert",
        "Load one alert from the TM feed.",
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["alert_id"],
            "properties": {"alert_id": _ID},
        },
    ),
    ToolDef(
        "get_customer",
        "KYC profile of one customer.",
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["customer_id"],
            "properties": {"customer_id": _ID},
        },
    ),
    ToolDef(
        "search_transactions",
        "Transactions on one account between two dates.",
        {
            **_WINDOW,
            "properties": {
                **_WINDOW["properties"],
                "limit": {"type": "integer", "minimum": 1, "maximum": 1000},
            },
        },
    ),
    ToolDef(
        "aggregate_transactions", "Count and total by counterparty country and direction.", _WINDOW
    ),
    ToolDef(
        "search_watchlist",
        "Which of these counterparty ids are on the watchlist.",
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["counterparty_ids"],
            "properties": {"counterparty_ids": {"type": "array", "maxItems": 500, "items": _ID}},
        },
    ),
    ToolDef(
        "lookup_concept",
        "Find the approved definition of a business term.",
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["term"],
            "properties": {
                "term": {"type": "string", "minLength": 1, "maxLength": 120},
                "entity": _NSTR,
            },
        },
    ),
    ToolDef(
        "run_query",
        "Run a structured read query and return a result handle.",
        {
            "type": "object",
            "required": ["entity"],
            "properties": {
                "entity": {"enum": ["customers", "accounts", "transactions"]},
                "filters": {"type": "array"},
                "group_by": {"type": "array", "items": _STR},
                "limit": {"type": "integer", "minimum": 1, "maximum": 1000},
            },
        },
    ),
    ToolDef(
        "describe_handle",
        "Summary of an earlier result handle.",
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["handle"],
            "properties": {"handle": {"type": "string", "pattern": r"^h_[0-9a-f]{12}$"}},
        },
    ),
)
TOOL_BY_NAME = {t.name: t for t in TOOLS}
