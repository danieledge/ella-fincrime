"""In-process stand-in for a SQL Server, for tests and for the API's demo wiring.

It records every statement it is asked to run and answers the fixed catalogue templates
from a description of the account, so privilege checks can be exercised without a server.
Data queries go to an optional callback.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from .catalogue import OBJECT_WRITE_PERMS, ROLE_NAMES, TEMPLATES

Responder = Callable[[str, Sequence[Any]], tuple[list[str], list[tuple[Any, ...]]]]
_BY_SQL = {v: k for k, v in TEMPLATES.items()}


class FakeDb:
    """`privileges` uses the finding strings: "INSERT on dbo.t", "ALTER on database", "role db_owner"."""

    def __init__(
        self,
        *,
        privileges: Sequence[str] = (),
        tables: dict[str, list[tuple[str, str, bool]]] | None = None,
        responder: Responder | None = None,
        fail_with: Exception | None = None,
    ) -> None:
        self.executed: list[tuple[str, tuple[Any, ...]]] = []
        self.closed = False
        self._priv = set(privileges)
        self._tables = tables or {}
        self._responder = responder
        self._fail = fail_with

    @property
    def data_statements(self) -> list[tuple[str, tuple[Any, ...]]]:
        """Everything that was not a fixed catalogue template."""
        return [e for e in self.executed if e[0] not in _BY_SQL]

    def _perms(self, scope: str) -> list[tuple[Any, ...]]:
        suffix = f" on {scope}"
        base = [("CONNECT",), ("SELECT",)]
        return base + [(p[: -len(suffix)],) for p in sorted(self._priv) if p.endswith(suffix)]

    def execute(
        self, sql: str, params: Sequence[Any], *, fetch: int
    ) -> tuple[list[str], list[tuple[Any, ...]]]:
        self.executed.append((sql, tuple(params)))
        if self._fail is not None:
            raise self._fail
        name = _BY_SQL.get(sql)
        if name == "roles":
            return ["r"], [tuple(1 if f"role {r}" in self._priv else 0 for r in ROLE_NAMES)]
        if name == "perms_server":
            return ["p"], self._perms("server")
        if name == "perms_database":
            return ["p"], self._perms("database")
        if name == "perms_object":
            return ["p"], self._perms(str(params[0]))
        if name == "has_perms_object":
            obj = str(params[0])
            return ["p"] * len(OBJECT_WRITE_PERMS), [
                tuple(1 if f"{p} on {obj}" in self._priv else 0 for p in OBJECT_WRITE_PERMS)
            ]
        if name == "server_info":
            return ["v", "d"], [("16.0.0", "ella_test")]
        if name == "columns":
            cols = self._tables.get(f"{params[0]}.{params[1]}", [])
            return ["n", "t", "nul", "len", "prec", "scale", "pos", "sel"], [
                (n, t, "YES" if nul else "NO", None, None, None, i + 1, 1)
                for i, (n, t, nul) in enumerate(cols)
            ]
        if name == "primary_key":
            pk_cols = self._tables.get(f"{params[0]}.{params[1]}", [])
            return ["c"], [(pk_cols[0][0],)] if pk_cols else []
        if name in {"granted_writes", "synonym_base", "indexed_columns"}:
            return ["a"] * 3, []
        if name in {"foreign_keys"}:
            return ["a"] * 5, []
        if name == "row_estimate":
            return ["n"], [(len(self._tables),)]
        if self._responder is not None:
            out_cols, out_rows = self._responder(sql, params)
            return out_cols, out_rows[:fetch]
        return [], []

    def close(self) -> None:
        self.closed = True
