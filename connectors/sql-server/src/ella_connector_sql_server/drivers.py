"""Driver adapters behind the DbApi port.

`TdsDb` uses python-tds (MIT, pure Python, no system library). `OdbcDb` uses pyodbc (MIT)
and needs an ODBC driver installed on the host by the operator; it is imported only when
selected. Neither adapter validates SQL. That is the session's job.
"""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Callable, Sequence
from typing import Any

from ella_connector_sdk import ConnectorError, Secret, SourceTimeout

from .config import SqlServerConfig

log = logging.getLogger(__name__)


def to_pyformat(sql: str) -> str:
    """Turn `?` placeholders into python-tds's `%s`. Literal percent signs are doubled."""
    return sql.replace("%", "%%").replace("?", "%s")


def _preamble(cfg: SqlServerConfig) -> list[str]:
    # Fixed templates with integer settings only. Not built from any request.
    out = [f"SET LOCK_TIMEOUT {int(cfg.lock_timeout_ms)}", "SET DEADLOCK_PRIORITY LOW"]
    if cfg.read_uncommitted:
        out.append("SET TRANSACTION ISOLATION LEVEL READ UNCOMMITTED")
    return out


def typed_params(params: Sequence[Any]) -> tuple[Any, ...]:
    """python-tds sends a Python str as nvarchar. Compared with a varchar column that makes the
    server convert the column, which turns an index seek into a scan. Plain ASCII text is the
    same in either type, so it is sent as varchar; anything else stays nvarchar."""
    from pytds import tds_base, tds_types

    out: list[Any] = []
    for p in params:
        if isinstance(p, str) and p.isascii() and len(p) <= 8000:
            out.append(tds_base.Param(type=tds_types.VarCharType(size=8000), value=p))
        else:
            out.append(p)
    return tuple(out)


class TdsDb:
    def __init__(self, cfg: SqlServerConfig, password: Secret, *, timeout_s: float) -> None:
        self._cfg = cfg
        self._password = password
        self._timeout = timeout_s
        self._lock = threading.Lock()
        self._conn: Any = None
        self._connect()

    def _connect(self) -> None:
        import pytds

        c = self._cfg
        try:
            self._conn = pytds.connect(
                dsn=c.host,
                port=c.port,
                database=c.database,
                user=c.username,
                password=self._password.reveal(),
                timeout=self._timeout,
                login_timeout=min(self._timeout, 15),
                appname=c.application_name,
                autocommit=False,
                readonly=True,  # ApplicationIntent=ReadOnly
                cafile=c.tls_cafile,
                isolation_level=1 if c.read_uncommitted else 0,
            )
            cur = self._conn.cursor()
            for stmt in _preamble(c):
                cur.execute(stmt)
            cur.close()
            self._conn.rollback()
        except ImportError as e:
            raise ConnectorError("TLS needs pyOpenSSL, which is not installed") from e
        except Exception as e:
            raise ConnectorError(
                f"cannot connect: {type(e).__name__}: {self._password.scrub(str(e))[:200]}"
            ) from None
        log.info("connected to %s:%s database %s", c.host, c.port, c.database)

    def execute(
        self, sql: str, params: Sequence[Any], *, fetch: int
    ) -> tuple[list[str], list[tuple[Any, ...]]]:
        import pytds

        with self._lock:
            if self._conn is None:
                self._connect()
            cur = self._conn.cursor()
            try:
                cur.execute(to_pyformat(sql), typed_params(params) if params else None)
                cols = [d[0] for d in cur.description or []]
                rows = [tuple(r) for r in cur.fetchmany(fetch)] if cols else []
                return cols, rows
            except pytds.TimeoutError:
                self._drop()
                raise SourceTimeout("query exceeded the time limit") from None
            except (pytds.ClosedConnectionError, pytds.InterfaceError):
                self._drop()
                raise ConnectorError("connection lost") from None
            finally:
                if self._conn is not None:
                    try:
                        cur.close()
                        self._conn.rollback()
                    except Exception:
                        self._drop()

    def _drop(self) -> None:
        try:
            if self._conn is not None:
                self._conn.close()
        except Exception:  # noqa: S110
            pass
        self._conn = None

    def close(self) -> None:
        with self._lock:
            self._drop()


_ODBC_BAD = re.compile(r"[;{}=]")


def odbc_connection_string(cfg: SqlServerConfig, password: str) -> str:
    for v in (cfg.host, cfg.database, cfg.username, cfg.application_name):
        if _ODBC_BAD.search(v):
            raise ConnectorError("connection setting contains a reserved character")
    pw = "{" + password.replace("}", "}}") + "}"
    return (
        f"DRIVER={{{cfg.odbc_driver}}};SERVER={cfg.host},{cfg.port};DATABASE={cfg.database};"
        f"UID={cfg.username};PWD={pw};ApplicationIntent=ReadOnly;APP={cfg.application_name};"
        f"Encrypt=yes;TrustServerCertificate={'yes' if cfg.trust_server_certificate else 'no'}"
    )


class OdbcDb:
    def __init__(
        self,
        cfg: SqlServerConfig,
        password: Secret,
        *,
        timeout_s: float,
        importer: Callable[[], Any] | None = None,
    ) -> None:
        try:
            pyodbc = importer() if importer else __import__("pyodbc")
        except ImportError as e:
            raise ConnectorError(
                "pyodbc is not installed; install the 'odbc' extra and an ODBC driver"
            ) from e
        self._pyodbc = pyodbc
        self._lock = threading.Lock()
        self._password = password
        try:
            self._conn = pyodbc.connect(
                odbc_connection_string(cfg, password.reveal()),
                autocommit=False,
                timeout=min(int(timeout_s), 15),
            )
            self._conn.timeout = int(timeout_s)  # statement timeout, seconds
            cur = self._conn.cursor()
            for stmt in _preamble(cfg):
                cur.execute(stmt)
            cur.close()
            self._conn.rollback()
        except Exception as e:
            raise ConnectorError(
                f"cannot connect: {type(e).__name__}: {password.scrub(str(e))[:200]}"
            ) from None

    def execute(
        self, sql: str, params: Sequence[Any], *, fetch: int
    ) -> tuple[list[str], list[tuple[Any, ...]]]:
        with self._lock:
            cur = self._conn.cursor()
            try:
                cur.execute(sql, *params)
                cols = [d[0] for d in cur.description or []]
                rows = [tuple(r) for r in cur.fetchmany(fetch)] if cols else []
                return cols, rows
            except self._pyodbc.Error as e:
                if "timeout" in str(e).lower() or "HYT00" in str(e):
                    raise SourceTimeout("query exceeded the time limit") from None
                raise ConnectorError(
                    f"database error: {type(e).__name__}: {self._password.scrub(str(e))[:200]}"
                ) from None
            finally:
                cur.close()
                self._conn.rollback()

    def close(self) -> None:
        self._conn.close()
