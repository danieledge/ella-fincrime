"""Privilege inspection. Read-only catalogue queries only; nothing here tries a write.

Returns strings for the SDK's privilege gate: "INSERT on dbo.customers", "role db_owner".
A permission counts as write-capable if it is one of the data-change or schema-change
permissions, or one that lets the account give itself those.
"""

from __future__ import annotations

from collections.abc import Iterable

from ella_connector_sdk import ConnectorError

from .catalogue import OBJECT_WRITE_PERMS, ROLE_NAMES
from .session import ReadOnlySqlServerSession

_WRITE_PREFIXES = ("INSERT", "UPDATE", "DELETE", "ALTER", "CREATE", "CONTROL", "TAKE OWNERSHIP")
_WRITE_EXACT = {"IMPERSONATE", "RECEIVE", "SEND", "ADMINISTER BULK OPERATIONS"}


def is_write_permission(name: str) -> bool:
    n = name.strip().upper()
    return n.startswith(_WRITE_PREFIXES) or n in _WRITE_EXACT


def inspect_privileges(session: ReadOnlySqlServerSession, objects: Iterable[str]) -> list[str]:
    """`objects` are schema-qualified names such as `dbo.customers`."""
    found: set[str] = set()
    try:
        _, rows = session.catalogue("roles")
        if rows:
            for name, flag in zip(ROLE_NAMES, rows[0], strict=True):
                if flag == 1:
                    found.add(f"role {name}")
        for scope, template in (("server", "perms_server"), ("database", "perms_database")):
            _, rows = session.catalogue(template)
            found.update(f"{r[0]} on {scope}" for r in rows if is_write_permission(str(r[0])))
        for obj in objects:
            _, rows = session.catalogue("perms_object", [obj])
            found.update(f"{r[0]} on {obj}" for r in rows if is_write_permission(str(r[0])))
            params: list[str] = []
            for perm in OBJECT_WRITE_PERMS:
                params += [obj, perm]
            _, rows = session.catalogue("has_perms_object", params)
            if rows:
                for perm, flag in zip(OBJECT_WRITE_PERMS, rows[0], strict=True):
                    if flag == 1:
                        found.add(f"{perm} on {obj}")
        _, rows = session.catalogue("granted_writes")
        for perm, cls, target in rows:
            if is_write_permission(str(perm)):
                found.add(f"{perm} on {target} ({str(cls).lower()} grant)")
    except ConnectorError as e:
        # Cannot tell what the account may do, so do not proceed.
        raise ConnectorError(f"privilege check could not run: {e}") from None
    return sorted(found)
