"""Interface conformance. Layer (c): the protocol has no write verbs, and this proves it.

`public_interface` lists what a connector class exposes. `check_interface` fails if that
list contains anything beyond the four read verbs and the lifecycle members, or any name
that reads like a write, or a public handle to a raw connection.
"""

from __future__ import annotations

import re
from typing import Any

from .protocol import LIFECYCLE, VERBS, ReadOnlyConnector

WRITE_WORDS = re.compile(
    r"create|insert|update|delete|remove|write|put|patch|post|set_|assign|comment|escalate|"
    r"attach|ack|transition|execute|commit|drop|alter|truncate|upsert|merge|save|send|close_case",
    re.IGNORECASE,
)
RAW_HANDLES = {"conn", "connection", "cursor", "db", "session", "client"}


def public_interface(cls: type) -> list[str]:
    return sorted(n for n in dir(cls) if not n.startswith("_"))


def protocol_members() -> list[str]:
    return sorted(
        n for n in vars(ReadOnlyConnector) if not n.startswith("_") and n not in _PROTO_NOISE
    )


_PROTO_NOISE = {"is_protocol"}


def check_interface(cls: type) -> list[str]:
    """Return a list of problems. Empty means the class conforms."""
    problems: list[str] = []
    allowed = set(VERBS) | set(LIFECYCLE)
    names = public_interface(cls)
    for n in names:
        if n not in allowed:
            problems.append(f"unexpected public member {n!r}")
        if n in RAW_HANDLES:
            problems.append(f"raw handle {n!r} is public")
        if WRITE_WORDS.search(n):
            problems.append(f"member {n!r} reads like a write")
    for verb in VERBS:
        if verb not in names:
            problems.append(f"missing verb {verb!r}")
    return problems


def check_instance(obj: Any) -> list[str]:
    problems = check_interface(type(obj))
    for n in vars(obj):
        if not n.startswith("_") and n in RAW_HANDLES:
            problems.append(f"instance exposes raw handle {n!r}")
    return problems
