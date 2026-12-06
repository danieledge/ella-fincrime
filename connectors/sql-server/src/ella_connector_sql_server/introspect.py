"""Schema introspection output, shaped for the self-discovery profiler.

Built from INFORMATION_SCHEMA and sys.* views through fixed catalogue queries. Row counts
are estimates from sys.partitions, not COUNT(*).
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from .config import SqlServerConfig
from .session import ReadOnlySqlServerSession


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ColumnInfo(_M):
    name: str
    type: str
    nullable: bool
    max_length: int | None = None
    precision: int | None = None
    scale: int | None = None
    position: int


class ForeignKey(_M):
    name: str
    columns: list[str]
    ref_schema: str
    ref_table: str
    ref_columns: list[str]


class TableInfo(_M):
    dataset: str
    schema_name: str
    table: str
    columns: list[ColumnInfo]
    primary_key: list[str]
    foreign_keys: list[ForeignKey]
    row_estimate: int | None = None


class SchemaProfileInput(_M):
    source: str = "sql-server"
    database: str
    product_version: str
    tables: list[TableInfo]


def read_columns(session: ReadOnlySqlServerSession, schema: str, table: str) -> list[ColumnInfo]:
    _, rows = session.catalogue("columns", [schema, table])
    return [
        ColumnInfo(
            name=str(r[0]),
            type=str(r[1]),
            nullable=str(r[2]).upper() == "YES",
            max_length=None if r[3] is None else int(r[3]),
            precision=None if r[4] is None else int(r[4]),
            scale=None if r[5] is None else int(r[5]),
            position=int(r[6]),
        )
        for r in rows
    ]


def read_schema(session: ReadOnlySqlServerSession, cfg: SqlServerConfig) -> SchemaProfileInput:
    _, info = session.catalogue("server_info")
    tables: list[TableInfo] = []
    for name, spec in cfg.datasets.items():
        _, pk = session.catalogue("primary_key", [spec.schema_name, spec.table])
        _, fk_rows = session.catalogue("foreign_keys", [spec.schema_name, spec.table])
        fks: dict[str, ForeignKey] = {}
        for fname, col, rschema, rtable, rcol in fk_rows:
            fk = fks.setdefault(
                str(fname),
                ForeignKey(
                    name=str(fname),
                    columns=[],
                    ref_schema=str(rschema),
                    ref_table=str(rtable),
                    ref_columns=[],
                ),
            )
            fk.columns.append(str(col))
            fk.ref_columns.append(str(rcol))
        _, est = session.catalogue("row_estimate", [f"[{spec.schema_name}].[{spec.table}]"])
        n = est[0][0] if est and est[0][0] is not None else None
        tables.append(
            TableInfo(
                dataset=name,
                schema_name=spec.schema_name,
                table=spec.table,
                columns=read_columns(session, spec.schema_name, spec.table),
                primary_key=[str(r[0]) for r in pk],
                foreign_keys=list(fks.values()),
                row_estimate=None if n is None else int(n),
            )
        )
    return SchemaProfileInput(
        database=str(info[0][1]) if info else cfg.database,
        product_version=str(info[0][0]) if info else "",
        tables=tables,
    )
