"""Read-only Microsoft SQL Server connector."""

from __future__ import annotations

from typing import Any

from ella_connector_sdk import (
    ConnectorError,
    EnvFileSecretResolver,
    PrivilegeGate,
    SecretResolver,
)
from ella_domain import AuditSink

from .config import DatasetSpec, SqlServerConfig
from .connector import SqlServerConnector, introspect_schema
from .drivers import OdbcDb, TdsDb
from .fakedb import FakeDb
from .introspect import SchemaProfileInput
from .session import DbApi, ReadOnlySqlServerSession, driver_gate
from .validator import validate_tsql_select

CONNECTOR_ID = "sql-server"


def create_connector(
    config: dict[str, Any],
    *,
    audit: AuditSink,
    resolver: SecretResolver | None = None,
    gate: PrivilegeGate | None = None,
    db: DbApi | None = None,
) -> SqlServerConnector:
    """Build from a config dict. `db` is for tests; otherwise a real driver is opened."""
    cfg = SqlServerConfig.model_validate(config)
    password = (resolver or EnvFileSecretResolver()).resolve(cfg.password_ref)
    if db is None:
        timeout = cfg.timeout_s or 15.0
        if cfg.driver == "odbc":
            db = OdbcDb(cfg, password, timeout_s=timeout)
        elif cfg.driver == "tds":
            db = TdsDb(cfg, password, timeout_s=timeout)
        else:  # pragma: no cover - the config model only allows the two
            raise ConnectorError("unknown driver")
    return SqlServerConnector(cfg, db=db, audit=audit, gate=gate, secrets=(password,))


__all__ = [
    "CONNECTOR_ID",
    "DatasetSpec",
    "DbApi",
    "FakeDb",
    "OdbcDb",
    "ReadOnlySqlServerSession",
    "SchemaProfileInput",
    "SqlServerConfig",
    "SqlServerConnector",
    "TdsDb",
    "create_connector",
    "driver_gate",
    "introspect_schema",
    "validate_tsql_select",
]
