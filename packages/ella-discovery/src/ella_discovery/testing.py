"""Synthetic source schemas with renamed and obfuscated fields, for tests and the evaluation.

The canonical synthetic world (customers, accounts, transactions) is rewritten under another
naming scheme: different table names, different field names in mixed conventions, codes in a
different spelling, dates as text or epoch seconds, amounts in minor units, a currency column
that varies by row, and extra columns that mean nothing (a load timestamp, a record hash, a
cryptic flag). The truth of every field is kept next to the data, so a run can be scored.

Two name pools, `dev` and `held`, share no option. Confidence calibration is fitted on dev
variants and measured on held ones. `hard` replaces a share of field names with positional
names (f01, f02) that only the values can explain.

Nothing here is a vendor schema. The names are invented for the exercise.
"""

from __future__ import annotations

import hashlib
import random
import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal

from .canonical import CURRENCY_EXPONENT

Tables = dict[str, list[dict[str, Any]]]
Split = Literal["dev", "held"]
Profile = Literal["clean", "mixed", "hard"]

# attribute id -> (dev options, held options); each option is a tuple of name words
POOL: dict[str, tuple[list[tuple[str, ...]], list[tuple[str, ...]]]] = {
    "customers.customer_id": (
        [("cust", "id"), ("cif",), ("customer", "no")],
        [("party", "key"), ("subj", "num"), ("partner", "code")],
    ),
    "customers.name": (
        [("cust", "nm"), ("full", "name"), ("client", "name")],
        [("legal", "nm"), ("party", "label"), ("holder", "title")],
    ),
    "customers.customer_type": (
        [("cust", "type"), ("party", "kind"), ("entity", "type")],
        [("person", "or", "biz"), ("ptype",), ("kind", "cd")],
    ),
    "customers.country": (
        [("ctry",), ("residence", "country"), ("country", "cd")],
        [("dom", "iso"), ("nation", "cd"), ("home", "state")],
    ),
    "customers.risk_rating": (
        [("risk", "cd"), ("kyc", "risk"), ("risk", "lvl")],
        [("rr", "band"), ("aml", "tier"), ("risk", "flag")],
    ),
    "customers.occupation": (
        [("occ",), ("occupation",), ("job", "title")],
        [("trade", "desc"), ("employment",), ("profession", "txt")],
    ),
    "customers.expected_monthly_turnover": (
        [("exp", "mth", "turnover"), ("expected", "turnover"), ("declared", "monthly", "activity")],
        [("anticipated", "vol"), ("stated", "mthly", "flow"), ("est", "turnover", "pm")],
    ),
    "customers.onboarded": (
        [("onboard", "dt"), ("cust", "since"), ("relationship", "start")],
        [("joined", "on"), ("reg", "date"), ("start", "of", "rel")],
    ),
    "customers.segment_code": (
        [("seg", "cd"), ("tier",), ("segment",)],
        [("cohort", "id"), ("band", "code"), ("grp", "cd")],
    ),
    "customers.status": (
        [("status", "cd"), ("cust", "status"), ("state",)],
        [("lifecycle", "cd"), ("rel", "state"), ("live", "flag")],
    ),
    "accounts.account_id": (
        [("acct", "no"), ("account", "id"), ("acc", "ref")],
        [("ledger", "key"), ("book", "num"), ("acct", "key")],
    ),
    "accounts.customer_id": (
        [("cust", "id"), ("owner", "id"), ("cif",)],
        [("holder", "ref"), ("party", "fk"), ("client", "key")],
    ),
    "accounts.account_type": (
        [("prod", "cd"), ("acct", "type"), ("product",)],
        [("ptype", "cd"), ("kind", "of", "acct"), ("class", "cd")],
    ),
    "accounts.currency": (
        [("ccy",), ("curr", "cd"), ("currency",)],
        [("denom",), ("iso", "cur"), ("base", "cur")],
    ),
    "accounts.opened": (
        [("open", "dt"), ("opened",), ("acct", "open", "date")],
        [("start", "dt"), ("created", "on"), ("inception",)],
    ),
    "transactions.txn_id": (
        [("txn", "id"), ("trx", "ref"), ("posting", "id")],
        [("mvmt", "no"), ("entry", "key"), ("tran", "seq")],
    ),
    "transactions.account_id": (
        [("acct", "no"), ("acct", "id"), ("from", "acct")],
        [("book", "ref"), ("ledger", "fk"), ("src", "acct")],
    ),
    "transactions.ts": (
        [("txn", "dt"), ("booking", "date"), ("posted",)],
        [("value", "dt"), ("event", "on"), ("entry", "dt")],
    ),
    "transactions.amount": (
        [("amt",), ("txn", "amt"), ("settled", "amt")],
        [("val",), ("sum", "net"), ("qty", "cash")],
    ),
    "transactions.direction": (
        [("dr", "cr"), ("dc", "ind"), ("direction",)],
        [("flow", "sign"), ("side", "cd"), ("cdi",)],
    ),
    "transactions.channel": (
        [("chnl",), ("pay", "method"), ("channel", "cd")],
        [("rail",), ("medium", "cd"), ("route",)],
    ),
    "transactions.counterparty_id": (
        [("cp", "id"), ("payee", "id"), ("merchant", "id")],
        [("bene", "ref"), ("other", "party"), ("dest", "key")],
    ),
    "transactions.counterparty_name": (
        [("cp", "nm"), ("payee", "name"), ("merchant", "name")],
        [("bene", "label"), ("other", "party", "nm"), ("dest", "title")],
    ),
    "transactions.counterparty_country": (
        [("cp", "ctry"), ("payee", "country"), ("dest", "ctry")],
        [("bene", "iso"), ("far", "end", "cc"), ("other", "nation")],
    ),
    "transactions.description": (
        [("narrative",), ("remit", "info"), ("memo",)],
        [("details",), ("free", "txt"), ("purpose", "line")],
    ),
}
TABLE_NAMES: dict[str, tuple[list[tuple[str, ...]], list[tuple[str, ...]]]] = {
    "customers": (
        [("cust", "mst"), ("customer",), ("dim", "party")],
        [("client", "master"), ("kyc", "profile"), ("party", "reg")],
    ),
    "accounts": (
        [("acct",), ("account",), ("dim", "account")],
        [("ledger", "acct"), ("holdings",), ("prod", "inst")],
    ),
    "transactions": (
        [("txn", "fact"), ("txn",), ("payment", "tx")],
        [("movements",), ("entries",), ("cash", "flow")],
    ),
}
_CODES: dict[str, list[tuple[tuple[str, ...], bool]]] = {  # option, is_hard
    "direction": [
        (("credit", "debit"), False),
        (("CR", "DR"), False),
        (("C", "D"), False),
        (("IN", "OUT"), False),
        (("1", "2"), True),
    ],
    "risk_rating": [
        (("low", "medium", "high"), False),
        (("L", "M", "H"), False),
        (("LOW", "MED", "HIGH"), False),
        (("1", "2", "3"), True),
        (("A", "B", "C"), True),
    ],
    "customer_type": [
        (("individual", "business"), False),
        (("I", "B"), False),
        (("IND", "BUS"), False),
        (("P", "C"), True),
    ],
    "status": [
        (("active", "dormant", "closed"), False),
        (("ACTIVE", "DORMANT", "CLOSED"), False),
        (("A", "D", "C"), True),
    ],
    "channel": [
        (("cash", "card", "bank_transfer"), False),
        (("CASH", "CARD", "WIRE"), False),
        (("CSH", "CRD", "BT"), True),
    ],
}
_CANON = {
    "direction": ("credit", "debit"), "risk_rating": ("low", "medium", "high"),
    "customer_type": ("individual", "business"), "status": ("active", "dormant", "closed"),
    "channel": ("cash", "card", "bank_transfer"),
}  # fmt: skip
_EXTRAS = ("etl_load_ts", "rec_hash", "src_sys", "flg_x1", "batch_no", "row_ver")


@dataclass
class Variant:
    kind: Literal["sql", "search"]
    seed: int
    split: Split
    profile: Profile
    scope: list[str]
    keys: dict[str, str]  # source object -> key field (sql)
    entity_of: dict[str, str]  # source object -> canonical entity
    truth: dict[str, dict[str, str | None]]  # object -> field -> attr id or None
    hard_fields: set[tuple[str, str]] = field(
        default_factory=set
    )  # (object, field) renamed positionally
    tables: Tables = field(default_factory=dict)  # source rows, for debugging only
    indices: dict[str, dict[str, Any]] = field(default_factory=dict)  # search: FakeCluster input
    notes: list[str] = field(default_factory=list)
    db_path: Path | None = None
    expect_transform: dict[str, str] = field(default_factory=dict)  # "obj.field" -> transform kind
    code_maps: dict[str, dict[str, str]] = field(
        default_factory=dict
    )  # attr id -> source code -> canonical
    adversarial: dict[tuple[str, str], str] = field(
        default_factory=dict
    )  # (object, last word of the field path) -> category of the trap it is


def read_world(db_path: str | Path) -> Tables:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        return {
            t: [dict(r) for r in conn.execute(f"SELECT * FROM {t}")]  # noqa: S608
            for t in ("customers", "accounts", "transactions")
        }
    finally:
        conn.close()


def _style(words: tuple[str, ...], style: str) -> str:
    if style == "snake":
        return "_".join(words)
    if style == "upper":
        return "_".join(words).upper()
    if style == "camel":
        return words[0] + "".join(w.capitalize() for w in words[1:])
    if style == "pascal":
        return "".join(w.capitalize() for w in words)
    if style == "prefixed":
        return "c_" + "_".join(words)
    return "".join(words)


def _epoch(d: str) -> int:
    return int(datetime.fromisoformat(d).replace(tzinfo=UTC).timestamp())


def _stable(seed: int, *parts: str) -> random.Random:
    h = hashlib.blake2b("|".join(map(str, (seed, *parts))).encode(), digest_size=8).digest()
    return random.Random(int.from_bytes(h, "big"))  # noqa: S311 - synthetic data


def make_variant(
    world: Tables,
    seed: int,
    kind: Literal["sql", "search"] = "sql",
    split: Split = "dev",
    profile: Profile = "mixed",
    *,
    multi_currency: bool = False,
    explicit_minor: bool = False,
    minor: bool | None = None,
    name_override: dict[str, str] | None = None,
    adversarial: bool = False,
) -> Variant:
    """One renamed rendering of the canonical world. `explicit_minor` forces minor units and an
    `amount_minor` name, so the end-to-end test is not decided by a guess about units. `minor`
    forces the unit either way; left alone it is drawn, and the name may not say which."""
    rnd = random.Random(seed * 7919 + (0 if split == "dev" else 1))  # noqa: S311 - synthetic data
    which = 0 if split == "dev" else 1
    hard_share = {"clean": 0.0, "mixed": 0.12, "hard": 0.3}[profile]
    hard_ok = profile != "clean"
    styles: list[str] = ["snake", "upper", "camel", "pascal", "prefixed", "flat"]
    v = Variant(
        kind=kind,
        seed=seed,
        split=split,
        profile=profile,
        scope=[],
        keys={},
        entity_of={},
        truth={},
    )
    out_rows: Tables = {}
    # codes, per attribute for the whole variant
    code_pick: dict[str, tuple[str, ...]] = {}
    for a, opts in _CODES.items():
        usable = [o for o, h in opts if hard_ok or not h]
        code_pick[a] = rnd.choice(usable)
    date_fmt = {
        e: rnd.choice(["iso", "iso", "iso_dt"] + (["compact"] if profile == "hard" else []))
        for e in world
    }
    ts_fmt = rnd.choice(["iso", "iso_dt", "epoch"])
    draw_minor, draw_named = (
        rnd.random() < 0.5,
        rnd.random() < 0.6,
    )  # always drawn, so seeds stay stable
    minor = True if explicit_minor else (draw_minor if minor is None else minor)
    minor_named = explicit_minor or draw_named
    ccy_names = ("ccy",) if split == "dev" else ("denom",)

    for entity, rows in world.items():
        style = rnd.choice(styles)
        tname = _style(
            rnd.choice(TABLE_NAMES[entity][which]), style if style != "prefixed" else "snake"
        )
        if name_override and entity in name_override:
            tname = name_override[entity]
        src_cols: dict[str, str] = {}  # canonical field -> source name
        used: set[str] = set()
        for col in rows[0]:
            attr = f"{entity}.{col}"
            words = rnd.choice(POOL[attr][which])
            if attr == "transactions.amount" and minor and minor_named:
                words = (*words, "minor")
            name = _style(words, style if rnd.random() > 0.2 else rnd.choice(styles))
            if hard_ok and rnd.random() < hard_share and not attr.endswith("_id"):
                name = f"f{len(src_cols) + 1:02d}"
                v.hard_fields.add((tname, name))
            while name in used:
                name += "x"
            used.add(name)
            src_cols[col] = name
        extra = rnd.sample(_EXTRAS, 3) if profile != "clean" else []
        if entity == "transactions" and multi_currency:
            src_cols["_ccy"] = _style(ccy_names, style)
        out: list[dict[str, Any]] = []
        for i, r in enumerate(rows):
            row: dict[str, Any] = {}
            ccy = None
            if entity == "transactions" and multi_currency:
                ccy = _stable(seed, "ccy", r["txn_id"]).choice(["GBP", "GBP", "EUR", "JPY"])
            for col, val in r.items():
                name = src_cols[col]
                row[name] = _convert(
                    entity, col, val, r, code_pick, date_fmt[entity], ts_fmt, minor, ccy, seed
                )
            if ccy:
                row[src_cols["_ccy"]] = ccy
            for x in extra:
                row[x] = _extra(x, i, seed)
            out.append(row)
        # shuffle column order
        order = list(out[0])
        rnd.shuffle(order)
        out = [{k: r[k] for k in order} for r in out]
        out_rows[tname] = out
        key_col = {"customers": "customer_id", "accounts": "account_id", "transactions": "txn_id"}[
            entity
        ]
        v.keys[tname] = src_cols[key_col]
        v.entity_of[tname] = entity
        v.truth[tname] = {src_cols[c]: f"{entity}.{c}" for c in rows[0]}
        if "_ccy" in src_cols:
            v.truth[tname][src_cols["_ccy"]] = None
        for x in extra:
            v.truth[tname][x] = None
        v.scope.append(tname)
        if entity == "transactions":
            v.expect_transform[f"{tname}.{src_cols['amount']}"] = (
                "scale_by_currency"
                if (minor and multi_currency)
                else ("scale" if minor else "identity")
            )
            v.expect_transform[f"{tname}.{src_cols['ts']}"] = {
                "iso": "identity",
                "iso_dt": "date_prefix",
                "epoch": "epoch_s",
            }[ts_fmt]
    if adversarial:
        _adversarial(v, out_rows, world)
    v.tables = out_rows
    for a, picked in code_pick.items():
        ent = "customers" if a in {"risk_rating", "customer_type", "status"} else "transactions"
        v.code_maps[f"{ent}.{a}"] = dict(zip(picked, _CANON[a], strict=True))
    v.notes = [
        f"minor units: {minor} (named: {minor_named})",
        f"ts format: {ts_fmt}",
        f"codes: {code_pick}",
    ]
    if kind == "search":
        _lower_index_names(v)
        _to_indices(v)
    return v


# ---- traps ------------------------------------------------------------------------------------
def _rename(v: Variant, rows: list[dict[str, Any]], tname: str, old: str, new: str) -> None:
    for r in rows:
        r[new] = r.pop(old)
    v.truth[tname][new] = v.truth[tname].pop(old)
    if v.keys.get(tname) == old:
        v.keys[tname] = new


def _adversarial(v: Variant, out: Tables, world: Tables) -> None:
    """Add what makes a mapper guess wrong, with the right answer recorded.

    Four kinds of trap, each tagged in `v.adversarial`:

      look-alike  names that differ by one word across entities: `customer_id` beside
                  `counterparty_id`, `amount` beside `fee_amount`, `created` beside `created_by`
      constant    a date, a code and a number that hold one value on every row
      mixed       an amount written as 1,234.50 and 1234.5 and with a currency sign, and a date
                  in three formats
      decoy       a column named like a canonical field that holds something else: an `amount`
                  of batch sizes, a `country` of region names, a `customer_id` of e-mail
                  addresses

    Even seeds use the canonical names for the real fields so the look-alikes sit next to them;
    odd seeds keep the renamed fields and add the decoys. Values are invented."""
    by_entity = {e: t for t, e in v.entity_of.items()}
    txn, acct, cust = by_entity["transactions"], by_entity["accounts"], by_entity["customers"]
    rows_t, rows_a, rows_c = out[txn], out[acct], out[cust]
    src = {a: f for f, a in v.truth[txn].items() if a}
    srcc = {a: f for f, a in v.truth[cust].items() if a}
    look_alike = v.seed % 2 == 0
    tag = v.adversarial
    if look_alike:
        for attr, new in (
            ("transactions.amount", "amount"),
            ("transactions.ts", "created"),
            ("transactions.counterparty_id", "counterparty_id"),
        ):
            old = src[attr]
            if old != new and new not in rows_t[0]:
                _rename(v, rows_t, txn, old, new)
        cust_of = {r["account_id"]: r["customer_id"] for r in world["accounts"]}
        acct_of_txn = {r["txn_id"]: r["account_id"] for r in world["transactions"]}
        for i, r in enumerate(rows_t):
            r["fee_amount"] = round(float(r["amount"]) * 0.012, 2)
            r["created_by"] = f"ops_{i % 9:02d}"
            t_id = world["transactions"][i]["txn_id"]
            r["customer_id"] = cust_of[acct_of_txn[t_id]]
        for name in ("fee_amount", "created_by", "customer_id"):
            v.truth[txn][name] = None
            tag[(txn, name)] = "look-alike"
        for name in ("amount", "created", "counterparty_id"):
            if name in v.truth[txn]:
                tag[(txn, name)] = "look-alike"
    for r in rows_t:
        r["value_date"] = "2026-01-02"
        r["tenant_code"] = "T1"
        r["fx_rate"] = 1.0
    for name in ("value_date", "tenant_code", "fx_rate"):
        v.truth[txn][name] = None
        tag[(txn, name)] = "constant"
    # mixed formats
    amt_col = next(f for f, a in v.truth[txn].items() if a == "transactions.amount")
    for i, r in enumerate(rows_t):
        x = r[amt_col]
        if isinstance(x, int | float) and not isinstance(x, bool):
            k = i % 4
            r[amt_col] = (
                f"{x:,.2f}" if k == 0 else (f"\u00a3{x}" if k == 1 else (str(x) if k == 2 else x))
            )
    tag[(txn, amt_col)] = "mixed"
    onb = srcc["customers.onboarded"]
    for i, r in enumerate(rows_c):
        d = str(r[onb])[:10]
        if i % 3 == 1 and len(d) == 10 and d[4] == "-":
            r[onb] = f"{d[8:10]}/{d[5:7]}/{d[:4]}"
        elif i % 3 == 2 and len(d) == 10 and d[4] == "-":
            r[onb] = f"{d}T00:00:00"
    tag[(cust, onb)] = "mixed"
    if not look_alike:
        for i, r in enumerate(rows_t):
            r["amount"] = 1 + (i * 7) % 50  # batch sizes
        v.truth[txn]["amount"] = None
        tag[(txn, "amount")] = "decoy"
        regions = ["North Region", "Harbour District", "Old Town", "Eastern Belt", "Inner Ring"]
        for i, r in enumerate(rows_c):
            r["country"] = regions[i % len(regions)]
        v.truth[cust]["country"] = None
        tag[(cust, "country")] = "decoy"
        for i, r in enumerate(rows_a):
            r["customer_id"] = f"user{i:04d}@mail.example"
        v.truth[acct]["customer_id"] = None
        tag[(acct, "customer_id")] = "decoy"


def _convert(
    entity: str,
    col: str,
    val: Any,
    row: dict[str, Any],
    codes: dict[str, tuple[str, ...]],
    dfmt: str,
    ts_fmt: str,
    minor: bool,
    ccy: str | None,
    seed: int,
) -> Any:
    if col in codes and col in _CANON and val in _CANON[col]:
        return codes[col][_CANON[col].index(val)]
    if col == "amount":
        if not minor:
            return val
        exp = CURRENCY_EXPONENT.get(ccy or "GBP", 2)
        return round(float(val) * 10**exp)
    if col == "ts":
        h = _stable(seed, "ts", row["txn_id"]).randrange(86_400)
        if ts_fmt == "iso":
            return val
        if ts_fmt == "iso_dt":
            return f"{val}T{h // 3600:02d}:{h % 3600 // 60:02d}:{h % 60:02d}"
        return _epoch(val) + h
    if col in {"onboarded", "opened"}:
        if dfmt == "compact":
            return str(val).replace("-", "")
        return f"{val}T00:00:00" if dfmt == "iso_dt" else val
    return val


def _extra(name: str, i: int, seed: int) -> Any:
    r = _stable(seed, name, str(i))
    return {
        "etl_load_ts": "2026-07-01T02:00:00",
        "rec_hash": f"{r.getrandbits(64):016x}",
        "src_sys": "CORE1",
        "flg_x1": r.choice(["Y", "N", "N"]),
        "batch_no": 1000 + i // 50,
        "row_ver": r.choice([1, 1, 2]),
    }[name]


# ---- storage ---------------------------------------------------------------------------------
def write_tables(
    path: str | Path, tables: Tables, *, views: dict[str, str] | None = None, read_only: bool = True
) -> Path:
    """Write tables (and views, as name -> SELECT) to a SQLite file. Read-only on disk by
    default, as a real source would be."""
    p = Path(path)
    p.unlink(missing_ok=True)
    conn = sqlite3.connect(p)
    try:
        for t, rows in tables.items():
            cols = list(rows[0])

            def ctype(c: str, rows: list[dict[str, Any]] = rows) -> str:
                x = next((r[c] for r in rows if r[c] is not None), None)
                return (
                    "INTEGER"
                    if isinstance(x, int)
                    else ("REAL" if isinstance(x, float) else "TEXT")
                )

            conn.execute(
                f'CREATE TABLE "{t}" (' + ", ".join(f'"{c}" {ctype(c)}' for c in cols) + ")"
            )
            conn.executemany(
                f'INSERT INTO "{t}" VALUES ({",".join("?" for _ in cols)})',  # noqa: S608
                [tuple(r[c] for c in cols) for r in rows],
            )
        for name, select in (views or {}).items():
            conn.execute(f'CREATE VIEW "{name}" AS {select}')
        conn.commit()
    finally:
        conn.close()
    if read_only:
        p.chmod(0o444)
    return p


def write_sqlite(v: Variant, path: str | Path, *, read_only: bool = True) -> Path:
    p = write_tables(path, v.tables, read_only=read_only)
    v.db_path = p
    return p


def _mapping_for(rows: list[dict[str, Any]]) -> dict[str, Any]:
    props: dict[str, Any] = {}
    for k in rows[0]:
        x = next((r[k] for r in rows if r.get(k) is not None), None)
        if isinstance(x, bool | str):
            long = isinstance(x, str) and max(len(str(r.get(k) or "")) for r in rows) >= 30
            if long:
                props[k] = {
                    "type": "text",
                    "fields": {"keyword": {"type": "keyword", "ignore_above": 256}},
                }
            elif isinstance(x, str) and len(x) >= 10 and x[4:5] == "-" and x[:4].isdigit():
                props[k] = {"type": "date"}
            else:
                props[k] = {"type": "keyword"}
        elif isinstance(x, int):
            props[k] = {"type": "long"}
        else:
            props[k] = {"type": "double"}
    return props


def _nest(row: dict[str, Any], groups: dict[str, list[str]]) -> dict[str, Any]:
    out = dict(row)
    for g, cols in groups.items():
        out[g] = {c: out.pop(c) for c in cols if c in out}
    return out


def _lower_index_names(v: Variant) -> None:
    """Index names are lowercase. The renamed table names become index names."""
    ren = {t: t.lower() for t in v.tables}
    v.tables = {ren[t]: r for t, r in v.tables.items()}
    v.keys = {ren[t]: k for t, k in v.keys.items()}
    v.entity_of = {ren[t]: e for t, e in v.entity_of.items()}
    v.truth = {ren[t]: m for t, m in v.truth.items()}
    v.scope = [ren[t] for t in v.scope]
    v.hard_fields = {(ren[t], f) for t, f in v.hard_fields}
    v.adversarial = {(ren[t], f): c for (t, f), c in v.adversarial.items()}
    v.expect_transform = {
        f"{ren[k.split('.', 1)[0]]}.{k.split('.', 1)[1]}": x for k, x in v.expect_transform.items()
    }


def _to_indices(v: Variant) -> None:
    """Render the tables as OpenSearch-style indices. The customer index is nested."""
    for t, rows in v.tables.items():
        key = v.keys[t]
        entity = v.entity_of[t]
        docs = [{"_id": str(r[key]), **r} for r in rows]
        props = _mapping_for(rows)
        if entity == "customers":
            cols = [c for c in rows[0] if c != key]
            half = len(cols) // 2
            groups = {"profile": cols[:half], "kyc": cols[half:]}
            docs = [{"_id": str(r[key]), **_nest(r, groups)} for r in rows]
            nested_props = {k: val for k, val in props.items() if k not in cols}
            for g, cs in groups.items():
                nested_props[g] = {"properties": {c: props[c] for c in cs}}
            props = nested_props
            v.truth[t] = {
                **{k: a for k, a in v.truth[t].items() if k == key},
                **{f"{g}.{c}": v.truth[t][c] for g, cs in groups.items() for c in cs},
            }
            v.notes.append(f"{t} is nested under {sorted(groups)}")
        v.indices[t] = {"mappings": props, "docs": docs}


# ---- a customer copied into every transaction ------------------------------------------------
# Search indices often carry a denormalised copy of the customer in each transaction document.
# The copy has to be recognised as a copy: its country is the customer's, not the counterparty's.
# Three shapes, each with a group name from a dev pool or a held pool that share nothing:
#   ref     a nested group with short invented field names (id, display_name, ctry_cd, band)
#   plain   a nested group whose fields are named like the customer's own (name, country, ...)
#   flat    sibling fields with a prefix and no group (cust_name, cust_country, cust_id)
COPY_GROUPS: dict[str, tuple[list[str], list[str]]] = {
    "ref": (["cust_ref", "owner_snap"], ["party_copy", "kyc_view"]),
    "plain": (["customer", "holder"], ["subject", "principal"]),
    "flat": (["cust", "client"], ["party", "subj"]),
}
CopyStyle = Literal["ref", "plain", "flat"]
COPY_STYLES: tuple[CopyStyle, ...] = ("ref", "plain", "flat")
COPY_FIELDS: dict[str, tuple[str, str, str, str]] = {
    "ref": ("id", "display_name", "ctry_cd", "band"),
    "plain": ("customer_id", "name", "country", "risk_rating"),
    "flat": ("id", "name", "country", "risk"),
}


def customer_copy(
    v: Variant, cust: str, style: CopyStyle, group: str, doc: dict[str, Any] | None
) -> dict[str, Any]:
    """The snapshot of one customer (a nested search document of `v`) as it is copied into a
    transaction document, with the fields named for `style` and `group`. Flat copies come back
    already prefixed. Four values are kept: id, name, country and a coarse risk band."""
    if doc is None:
        return {}
    flat: dict[str, Any] = {}
    for k, val in doc.items():
        if isinstance(val, dict):
            flat.update(val)
        else:
            flat[k] = val
    by_attr = {a: f for f, a in v.truth[cust].items() if a}

    def leaf(attr: str) -> str:
        return by_attr[attr].split(".")[-1]

    risk = str(flat.get(leaf("customers.risk_rating"), ""))
    f_id, f_name, f_country, f_risk = COPY_FIELDS[style]
    risk_v: Any = risk[:1] if style == "ref" else risk
    snap = {
        f_id: doc["_id"],
        f_name: flat.get(leaf("customers.name")),
        f_country: flat.get(leaf("customers.country")),
        f_risk: risk_v,
    }
    if style == "flat":
        return {f"{group}_{k}": x for k, x in snap.items()}
    return snap


def copy_fields(style: CopyStyle, group: str) -> list[str]:
    """Source paths the copy adds to a transaction document."""
    names = COPY_FIELDS[style]
    return [f"{group}_{n}" for n in names] if style == "flat" else [f"{group}.{n}" for n in names]


def add_customer_copy(v: Variant, style: CopyStyle = "ref", group: str | None = None) -> str:
    """Copy each transaction's customer into its document, in place, on a search variant, and
    record the new fields as having no canonical target. Returns the group name used."""
    txn = next(t for t, e in v.entity_of.items() if e == "transactions")
    acct = next(t for t, e in v.entity_of.items() if e == "accounts")
    cust = next(t for t, e in v.entity_of.items() if e == "customers")
    acct_src = next(f for f, a in v.truth[txn].items() if a == "transactions.account_id")
    cid_src = next(f for f, a in v.truth[acct].items() if a == "accounts.customer_id")
    aid_src = next(f for f, a in v.truth[acct].items() if a == "accounts.account_id")
    cust_of = {r[aid_src]: r[cid_src] for r in v.indices[acct]["docs"]}
    by_id = {d["_id"]: d for d in v.indices[cust]["docs"]}
    pool = COPY_GROUPS[style][0 if v.split == "dev" else 1]
    group = group or pool[v.seed % len(pool)]
    spec = v.indices[txn]
    for d in spec["docs"]:
        snap = customer_copy(v, cust, style, group, by_id.get(str(cust_of.get(d.get(acct_src)))))
        if style == "flat":
            d.update(snap)
        else:
            d[group] = snap
    names = COPY_FIELDS[style]
    if style == "flat":
        for n in names:
            spec["mappings"][f"{group}_{n}"] = {"type": "keyword"}
    else:
        spec["mappings"][group] = {"properties": {n: {"type": "keyword"} for n in names}}
    for f in copy_fields(style, group):
        v.truth[txn][f] = None
    v.notes.append(f"transactions carry a {style} copy of the customer under {group!r}")
    return group


def sql_connector(
    v: Variant, audit: Any, db_path: str | Path | None = None, gate: Any = None
) -> Any:
    from ella_connector_sql_warehouse import SqlWarehouseConnector

    return SqlWarehouseConnector(
        db_path or v.db_path or "", audit=audit, datasets=dict(v.keys), gate=gate
    )


def search_connector(v: Variant, audit: Any, **cfg: Any) -> tuple[Any, Any]:
    from ella_connector_search_index import create_connector
    from ella_connector_search_index.testing import FakeCluster

    cluster = FakeCluster(v.indices)
    conn = create_connector(
        {"base_url": "https://search.example.test:9200", "indices": list(v.scope), **cfg},
        audit=audit,
        transport=cluster,
    )
    return conn, cluster


def today() -> date:
    return date(2026, 6, 30)


def discover(
    v: Variant,
    tmp: Path,
    *,
    audit: Any = None,
    limits: Any = None,
    model: Any = None,
    tokeniser: Any = None,
    as_of: str = "2026-06-30",
    kinds: dict[str, str] | None = None,
    sensitive_terms: list[str] | None = None,
    **pipeline: Any,
) -> Any:
    """Run the whole pipeline over a variant, SQL or search. For tests and the evaluation."""
    from ella_domain import MemoryAudit

    from .model import SamplingLimits, ScopeSpec
    from .pipeline import PipelineInput, run_pipeline

    audit = audit or MemoryAudit()
    if v.kind == "sql":
        path = tmp / f"v-{v.split}-{v.seed}-{v.profile}.sqlite"
        path.unlink(missing_ok=True)
        write_sqlite(v, path)
        conn = sql_connector(v, audit)
    else:
        conn, _ = search_connector(v, audit, attest_read_only=True)
    return run_pipeline(
        PipelineInput(
            conn,
            f"{v.kind}-{v.seed}",
            ScopeSpec(
                datasets=v.scope,
                as_of=as_of,
                kinds=kinds or {},
                sensitive_terms=sensitive_terms or [],
            ),
            limits=limits or SamplingLimits(),
            model=model,
            audit=audit,
            tokeniser=tokeniser,
            **pipeline,
        )
    )
