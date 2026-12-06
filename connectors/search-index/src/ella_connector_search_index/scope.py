"""Index scope: which index names and patterns a connector instance may touch.

The administrator configures scope patterns (lowercase names with `*` wildcards). A request
may name a literal index or a pattern, and a pattern is allowed only if every name it could
expand to is also covered by a scope pattern. `alerts-2026-*` is inside `alerts-*`.
`alerts*` is not, and neither is `*`.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from ella_connector_sdk import InvalidRequest, ReadOnlyViolation

NAME = re.compile(r"^[a-z0-9][a-z0-9._*-]{0,254}$")
_BACKING = re.compile(r"^\.ds-(?P<name>.+)-\d{4}\.\d{2}\.\d{2}-\d{6}$")
_GEN = re.compile(r"^(?P<name>.+)-\d{6}$")


class OutOfScope(ReadOnlyViolation):
    pass


def validate_scope(patterns: Iterable[str]) -> tuple[str, ...]:
    out = tuple(patterns)
    if not out:
        raise InvalidRequest("at least one index pattern is required")
    for p in out:
        if not NAME.match(p) or p.strip("*") == "" or p.startswith(("-", "_")):
            raise InvalidRequest("index scope pattern is not allowed (lowercase names and * only)")
    return out


def _regex(pattern: str) -> re.Pattern[str]:
    return re.compile("".join(".*" if c == "*" else re.escape(c) for c in pattern), re.DOTALL)


def pattern_within(expr: str, scope: Iterable[str]) -> bool:
    """True if every name `expr` can match is matched by some scope pattern."""
    if not NAME.match(expr):
        return False
    # A wildcard in expr must be absorbed by a wildcard in the scope pattern, never by a
    # literal character, so it is swapped for a character no scope pattern contains.
    probe = expr.replace("*", "\x00")
    return any(_regex(s).fullmatch(probe) for s in scope)


def check_index_expression(expr: str, scope: Iterable[str]) -> str:
    """Validate a comma-separated index expression. Raises OutOfScope on anything else."""
    scope = tuple(scope)
    parts = expr.split(",")
    if not expr or len(parts) > 20:
        raise OutOfScope("empty or oversized index expression")
    for part in parts:
        if not pattern_within(part, scope):
            raise OutOfScope("index expression is outside the configured scope")
    return expr


def hit_in_scope(index_name: str, scope: Iterable[str]) -> bool:
    """Check the index a hit came from, which can be a backing index behind a data stream."""
    scope = tuple(scope)
    candidates = [index_name]
    for rx in (_BACKING, _GEN):
        m = rx.match(index_name)
        if m:
            candidates.append(m.group("name"))
    return any(pattern_within(c, scope) for c in candidates)
