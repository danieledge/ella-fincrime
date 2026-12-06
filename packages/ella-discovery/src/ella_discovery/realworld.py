# ruff: noqa: S608  # test-server helper: SQL is built from names this module invented
"""The synthetic world rendered awkwardly for a real OpenSearch and a real SQL Server.

`testing.make_variant` renames fields and recodes values. This module adds what a real estate
tends to have on top of that, so the integration tests meet the things a fake never shows:

OpenSearch
  * transactions in time-based generations (`<name>-2026.05`, `<name>-2026.06`), read as a pattern;
  * accounts behind an alias, the backing index having another name;
  * customers as nested documents, one group as the `nested` mapping type;
  * a denormalised copy of the customer inside every transaction document.

SQL Server
  * customers behind a view over a base table with other column names, in another schema;
  * accounts behind a synonym that points at a table in a third schema;
  * minor-unit amounts, `date`/`datetime2`/epoch columns, a `datetimeoffset` and `money` table;
  * a wide table of 120 columns that mean nothing, and a table in the same database that is
    out of the discovery scope.

Names are invented. Nothing here is a vendor schema.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from .realsources import MssqlServer, OpenSearchServer, Shaped, load_table, rename_objects
from .testing import CopyStyle, Tables, add_customer_copy, make_variant

# ---------------------------------------------------------------------------------------------
# OpenSearch
# ---------------------------------------------------------------------------------------------


def _month_of(v: Any) -> str:
    if isinstance(v, int | float):
        return datetime.fromtimestamp(float(v), UTC).strftime("%Y.%m")
    return str(v)[:7].replace("-", ".")


def shape_opensearch(
    world: Tables, seed: int = 3, *, split: str = "dev", profile: str = "clean",
    copy_style: CopyStyle = "ref", copy_group: str | None = None, **variant: Any,
) -> Shaped:  # fmt: skip
    """`copy_style` is the shape of the customer copy in every transaction (testing.py); the
    default `ref` under `cust_ref` is the one the first real-server evaluation used, so its
    numbers stay comparable."""
    variant.setdefault("explicit_minor", True)  # the end-to-end test must not hang on a guess
    v0 = make_variant(world, seed, "search", split, profile, **variant)  # type: ignore[arg-type]
    group = add_customer_copy(
        v0, copy_style, copy_group or ("cust_ref" if copy_style == "ref" else None)
    )
    txn = next(t for t, e in v0.entity_of.items() if e == "transactions")
    acct = next(t for t, e in v0.entity_of.items() if e == "accounts")
    cust = next(t for t, e in v0.entity_of.items() if e == "customers")
    ts_src = next(f for f, a in v0.truth[txn].items() if a == "transactions.ts")
    pattern = f"{txn}-*"
    alias_name = acct
    backing = f"{acct}-v1"
    notes = [
        f"transactions {txn!r} are read as the pattern {pattern!r}, one index per month",
        f"accounts {acct!r} is an alias over {backing!r}",
        f"customers {cust!r} are nested; the group 'kyc' uses the nested mapping type",
        f"each transaction carries a denormalised copy of its customer ({copy_style}, {group!r})",
    ]

    mixed = {k for k, cat in v0.adversarial.items() if cat == "mixed"}

    def maps(index: str, props: dict[str, Any]) -> dict[str, Any]:
        """A column that holds several formats cannot keep a date or number mapping on a real
        server (it rejects the odd values), so it is mapped as keyword, as a careless index
        would have it."""

        def walk(m: dict[str, Any]) -> dict[str, Any]:
            out: dict[str, Any] = {}
            for k, x in m.items():
                x = dict(x)
                if "properties" in x:
                    x["properties"] = walk(x["properties"])
                elif (index, k) in mixed or (index.split("-v")[0], k) in mixed:
                    x = {"type": "keyword"}
                out[k] = x
            return out

        return walk(props)

    def load(srv: OpenSearchServer) -> None:
        # customers: object groups, one of them nested
        spec = v0.indices[cust]
        props = maps(cust, spec["mappings"])
        if "kyc" in props:
            props["kyc"] = {"type": "nested", **props["kyc"]}
        srv.create_index(cust, props)
        srv.bulk(cust, spec["docs"])
        # accounts behind an alias
        spec = v0.indices[acct]
        srv.create_index(backing, maps(acct, spec["mappings"]), alias=alias_name)
        srv.bulk(backing, spec["docs"])
        # transactions by month; the customer copy is already in each document
        spec = v0.indices[txn]
        months: dict[str, list[dict[str, Any]]] = {}
        for d in spec["docs"]:
            months.setdefault(_month_of(d[ts_src]), []).append(d)
        for m, docs in sorted(months.items()):
            name = f"{txn}-{m}"
            srv.create_index(name, maps(txn, spec["mappings"]))
            srv.bulk(name, docs)

    shaped = rename_objects(v0, {txn: pattern})
    return Shaped(
        variant=shaped,
        scope=[cust, alias_name, pattern],
        notes=notes,
        load=load,
        index_scope=[cust, alias_name, pattern],
        kinds={alias_name: "alias"},
    )


def huge_index_docs(n: int) -> list[dict[str, Any]]:
    """Plain, quick documents for an index too big to read: no real data, only volume."""
    out = []
    for i in range(n):
        month = 1 + i % 6
        out.append(
            {
                "_id": f"h{i:07d}",
                "ref": f"R{i:07d}",
                "booked": f"2026-{month:02d}-{1 + i % 28:02d}T{i % 24:02d}:{i % 60:02d}:00",
                "amt_minor": 100 + (i * 37) % 250_000,
                "party": f"P{i % 5000:05d}",
                "note": f"synthetic movement {i} on batch {i // 1000}",
            }
        )
    return out


HUGE_MAPPING = {
    "ref": {"type": "keyword"},
    "booked": {"type": "date"},
    "amt_minor": {"type": "long"},
    "party": {"type": "keyword"},
    "note": {"type": "text", "fields": {"keyword": {"type": "keyword", "ignore_above": 256}}},
}

# ---------------------------------------------------------------------------------------------
# SQL Server
# ---------------------------------------------------------------------------------------------
DB = "ella_disc"


def shape_mssql(
    world: Tables, seed: int = 3, *, split: str = "dev", profile: str = "clean", **variant: Any
) -> Shaped:
    variant.setdefault("explicit_minor", True)
    v0 = make_variant(world, seed, "sql", split, profile, **variant)  # type: ignore[arg-type]
    txn = next(t for t, e in v0.entity_of.items() if e == "transactions")
    acct = next(t for t, e in v0.entity_of.items() if e == "accounts")
    cust = next(t for t, e in v0.entity_of.items() if e == "customers")
    ts_src = next(f for f, a in v0.truth[txn].items() if a == "transactions.ts")
    notes = [
        f"customers {cust!r} is a view in schema dbo over a base table with other column names in schema crm",
        f"accounts {acct!r} is a synonym in schema dbo for a table in schema ledger",
        f"transactions {txn!r} is a table in schema core with amounts in minor units and an index on {ts_src!r}",
        "wide_extract has 120 columns that mean nothing; typed_edge holds datetimeoffset, money, uniqueidentifier",
    ]

    def text_types(table: str) -> dict[str, str]:
        """A column that holds several formats is text on a real server: it takes no number."""
        return {leaf: "NVARCHAR(64)" for (t, leaf), cat in v0.adversarial.items()
                if t == table and cat == "mixed"}  # fmt: skip

    def load(srv: MssqlServer) -> None:
        srv.run("master", [f"CREATE DATABASE {DB}"])
        srv.run(DB, ["CREATE SCHEMA crm", "CREATE SCHEMA ledger", "CREATE SCHEMA core"])
        # customers behind a view: base columns are c01..cNN, the view gives them their names
        rows = v0.tables[cust]
        cols = list(rows[0])
        base_rows = [{f"c{i + 1:02d}": r[c] for i, c in enumerate(cols)} for r in rows]
        key_i = cols.index(v0.keys[cust])
        tys = load_table(srv, DB, "crm", f"{cust}_base", base_rows, key=f"c{key_i + 1:02d}",
            types={f"c{cols.index(k) + 1:02d}": t for k, t in text_types(cust).items() if k in cols},
        )  # fmt: skip
        sel = ", ".join(f"[c{i + 1:02d}] AS [{c}]" for i, c in enumerate(cols))
        srv.run(DB, [f"CREATE VIEW [dbo].[{cust}] AS SELECT {sel} FROM [crm].[{cust}_base]"])
        del tys
        # accounts behind a synonym
        load_table(
            srv, DB, "ledger", f"{acct}_t", v0.tables[acct], key=v0.keys[acct],
            types=text_types(acct),
        )  # fmt: skip
        srv.run(DB, [f"CREATE SYNONYM [dbo].[{acct}] FOR [ledger].[{acct}_t]"])
        # transactions: a plain table with an index on the time field and on the account
        acct_src = next(f for f, a in v0.truth[txn].items() if a == "transactions.account_id")
        load_table(
            srv, DB, "core", txn, v0.tables[txn], key=v0.keys[txn], indexes=[ts_src, acct_src],
            types=text_types(txn),
        )  # fmt: skip
        # a wide table
        wide = [
            {"row_id": f"W{i:05d}", **{f"m{j:03d}": (i * j) % 97 for j in range(1, 121)}}
            for i in range(300)
        ]
        load_table(srv, DB, "dbo", "wide_extract", wide, key="row_id")
        # types a connector has to carry without losing the plot
        srv.run(
            DB,
            [
                "CREATE TABLE dbo.typed_edge (edge_id varchar(12) NOT NULL PRIMARY KEY, "
                "seen_at datetimeoffset(3) NULL, local_at datetime2(3) NULL, price money NULL, "
                "fee decimal(38,10) NULL, ref uniqueidentifier NULL, flag bit NULL, ratio float NULL)",
                "INSERT INTO dbo.typed_edge VALUES "
                "('E1','2026-06-29 23:30:00.000 +02:00','2026-06-29 23:30:00.000',1234.5678,"
                "12345678901234567890.1234567891,NEWID(),1,0.1), "
                "('E2','2026-06-30 00:15:00.000 -05:00','2026-06-30 00:15:00.000',0.0001,"
                "0.0000000001,NEWID(),0,1e-9), "
                "('E3',NULL,NULL,NULL,NULL,NULL,NULL,NULL)",
                "CREATE TABLE dbo.not_in_scope (x int)",
            ],
        )

    return Shaped(
        variant=v0,
        scope=[cust, acct, txn],
        notes=notes,
        load=load,
        kinds={cust: "view", acct: "synonym"},
    )


def mssql_dataset_config(shaped: Shaped) -> dict[str, dict[str, str]]:
    """Connector `datasets` for the shaped SQL Server world."""
    v = shaped.variant
    schema = {"customers": "dbo", "accounts": "dbo", "transactions": "core"}
    return {
        t: {"schema": schema[v.entity_of[t]], "table": t, "key": v.keys[t]} for t in shaped.scope
    }
