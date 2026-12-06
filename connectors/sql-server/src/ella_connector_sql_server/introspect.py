"""Schema introspection output, shaped for the self-discovery profiler.

Built from INFORMATION_SCHEMA and sys.* views through fixed catalogue queries. Row counts
are estimates from sys.partitions, not COUNT(*).
"""

from __future__ import annotations

import re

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
    selectable: bool = True  # False: listed in the catalogue, but this account may not read it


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
    hidden_columns: list[str] = []  # in the catalogue but not selectable by this account
    indexed_columns: list[str] | None = None  # columns leading an index; None for a view


class SchemaProfileInput(_M):
    source: str = "sql-server"
    database: str
    product_version: str
    tables: list[TableInfo]


_ONE_PART = re.compile(r"^\[([^\]]+)\]\.\[([^\]]+)\]$")


def resolve_synonym(
    session: ReadOnlySqlServerSession, schema: str, name: str
) -> tuple[str, str] | None:
    """The table or view a synonym points at, when it is in this database. None otherwise."""
    _, rows = session.catalogue("synonym_base", [f"[{schema}].[{name}]"])
    if not rows or rows[0][0] is None:
        return None
    m = _ONE_PART.match(
        str(rows[0][0])
    )  # a three or four part target is another database or server
    return (m.group(1), m.group(2)) if m else None


def read_columns(session: ReadOnlySqlServerSession, schema: str, table: str) -> list[ColumnInfo]:
    _, rows = session.catalogue("columns", [schema, table])
    if not rows:  # a synonym has no INFORMATION_SCHEMA rows of its own: read its target's
        target = resolve_synonym(session, schema, table)
        if target is not None:
            _, rows = session.catalogue("columns", list(target))
    return [
        ColumnInfo(
            name=str(r[0]),
            type=str(r[1]),
            nullable=str(r[2]).upper() == "YES",
            max_length=None if r[3] is None else int(r[3]),
            precision=None if r[4] is None else int(r[4]),
            scale=None if r[5] is None else int(r[5]),
            position=int(r[6]),
            selectable=not (len(r) > 7 and r[7] == 0),  # NULL means the server could not say
        )
        for r in rows
    ]


def read_schema(session: ReadOnlySqlServerSession, cfg: SqlServerConfig) -> SchemaProfileInput:
    _, info = session.catalogue("server_info")
    tables: list[TableInfo] = []
    for name, spec in cfg.datasets.items():
        schema, table = spec.schema_name, spec.table
        target = resolve_synonym(session, schema, table)
        if target is not None:  # keys and sizes live on what the synonym points at
            schema, table = target
        _, pk = session.catalogue("primary_key", [schema, table])
        _, fk_rows = session.catalogue("foreign_keys", [schema, table])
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
        _, ix = session.catalogue("indexed_columns", [f"[{schema}].[{table}]"])
        _, est = session.catalogue("row_estimate", [f"[{schema}].[{table}]"])
        n = est[0][0] if est and est[0][0] is not None else None
        all_cols = read_columns(session, spec.schema_name, spec.table)
        tables.append(
            TableInfo(
                dataset=name,
                schema_name=spec.schema_name,
                table=spec.table,
                columns=[c for c in all_cols if c.selectable],
                hidden_columns=[c.name for c in all_cols if not c.selectable],
                primary_key=[str(r[0]) for r in pk],
                foreign_keys=list(fks.values()),
                row_estimate=None if n is None else int(n),
                indexed_columns=[str(r[0]) for r in ix] if ix else None,
            )
        )
    return SchemaProfileInput(
        database=str(info[0][1]) if info else cfg.database,
        product_version=str(info[0][0]) if info else "",
        tables=tables,
    )
