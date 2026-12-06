"""Entity scope, the uniqueness constraint, the name-only cap and the disagreement guard.

The failure these cover: a transaction document that carries a copy of its customer (a nested
`cust_ref` group, or `cust_name` and `cust_country` fields) had the copy's country mapped onto
the transaction's counterparty country at 0.99 confidence, sometimes with no review flag. On a
real OpenSearch the evaluation counted 4 false auto-accepts in 37 (docs/adr/0094).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from ella_discovery import entities as entities_mod
from ella_discovery import pipeline as pipeline_mod
from ella_discovery.canonical import BY_ID
from ella_discovery.matching import NAME_ONLY_CEILING, Col, ObjCtx, score_pair
from ella_discovery.model import FieldProposal, PiiFinding, RunResult
from ella_discovery.profile import profile_column
from ella_discovery.testing import (
    COPY_STYLES,
    Tables,
    Variant,
    add_customer_copy,
    copy_fields,
    discover,
    make_variant,
)

BULK_FLOOR = 0.9


def eligible(p: FieldProposal) -> bool:
    """What a bulk accept would take."""
    return bool(
        p.target
        and not p.critical
        and not p.needs_you
        and p.confidence >= BULK_FLOOR
        and (p.validation is None or p.validation.ok)
    )


def truth_of(v: Variant, p: FieldProposal) -> str | None:
    return v.truth[p.object].get(p.source_field)


def primary(v: Variant, res: RunResult) -> list[FieldProposal]:
    return [p for p in res.proposals if "@" not in p.key]


def copy_variant(tables: Tables, seed: int, split: str, style: str) -> tuple[Variant, str]:
    v = make_variant(tables, seed, "search", split, ["clean", "mixed", "hard"][seed % 3])  # type: ignore[arg-type]
    group = add_customer_copy(v, style)  # type: ignore[arg-type]
    return v, group


SEEDS = [(100, "dev"), (101, "dev"), (500, "held"), (501, "held"), (502, "held")]


@pytest.mark.parametrize("style", COPY_STYLES)
@pytest.mark.parametrize(("seed", "split"), SEEDS)
def test_a_customer_copy_is_never_mapped_silently_onto_the_transaction(
    tmp_path: Path, tables: Tables, style: str, seed: int, split: str
) -> None:
    v, group = copy_variant(tables, seed, split, style)
    res = discover(v, tmp_path)
    txn = next(o for o, e in v.entity_of.items() if e == "transactions")
    mine = set(copy_fields(style, group))  # type: ignore[arg-type]
    seen = 0
    for p in primary(v, res):
        if p.object == txn and p.source_field in mine:
            seen += 1
            assert not eligible(p), (p.source_field, p.target, p.confidence)
            assert p.target is None or p.needs_you, (p.source_field, p.target, p.flags)
    assert seen == len(mine)
    # the object says what is going on, and the real fields are still found
    obj = next(o for o in res.entities if o.object == txn)
    assert obj.denormalised and obj.needs_you
    ts = next(f for f, a in v.truth[txn].items() if a == "transactions.counterparty_country")
    p = next(p for p in primary(v, res) if p.object == txn and p.source_field == ts)
    assert p.target == "transactions.counterparty_country"


@pytest.mark.parametrize("style", COPY_STYLES)
def test_a_named_copy_is_recognised_as_a_copy_and_left_unmapped(
    tmp_path: Path, tables: Tables, style: str
) -> None:
    v, group = copy_variant(
        tables, 100, "dev", style
    )  # the group is called cust_ref, customer, cust
    res = discover(v, tmp_path)
    txn = next(o for o, e in v.entity_of.items() if e == "transactions")
    for p in primary(v, res):
        if p.object == txn and p.source_field in copy_fields(style, group):  # type: ignore[arg-type]
            assert p.target is None and p.needs_you
            assert any(f.startswith("copy of customers") for f in p.flags), p.flags


def test_the_failure_is_real_without_the_new_checks(
    tmp_path: Path, tables: Tables, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Turn the scope analysis and the rival check off and the old behaviour comes back: the
    copy's country takes the counterparty country at high confidence, with no flag."""
    monkeypatch.setattr(pipeline_mod, "analyse", lambda *_a, **_k: [])
    monkeypatch.setattr(entities_mod, "is_alias", lambda *_a, **_k: True)
    v, group = copy_variant(tables, 100, "dev", "ref")
    res = discover(v, tmp_path)
    txn = next(o for o, e in v.entity_of.items() if e == "transactions")
    hit = next(
        p for p in primary(v, res) if p.object == txn and p.source_field == f"{group}.ctry_cd"
    )
    assert hit.target == "transactions.counterparty_country"
    assert hit.confidence >= BULK_FLOOR and not hit.needs_you and not hit.flags


def test_a_customers_own_nested_groups_are_not_taken_for_copies(
    tmp_path: Path, tables: Tables
) -> None:
    """The customer index is nested into profile and kyc. Those groups are the customer's own."""
    v = make_variant(tables, 500, "search", "held", "clean")
    res = discover(v, tmp_path)
    cust = next(o for o, e in v.entity_of.items() if e == "customers")
    ps = [p for p in primary(v, res) if p.object == cust and truth_of(v, p)]
    assert ps and not any(f.startswith(("copy of", "scope unclear")) for p in ps for f in p.flags)
    ok = sum(p.target == truth_of(v, p) for p in ps)
    assert ok / len(ps) >= 0.85


# ---- the uniqueness constraint ---------------------------------------------------------------
def _flags_for(res: RunResult, v: Variant, obj: str, source: str) -> list[str]:
    for p in primary(v, res):
        if p.object == obj and p.source_field == source:
            return p.flags
    raise KeyError(source)


def test_two_fields_for_one_attribute_are_both_flagged(tmp_path: Path, tables: Tables) -> None:
    v = make_variant(tables, 7, "sql", "dev", "clean")
    txn = next(o for o, e in v.entity_of.items() if e == "transactions")
    src = next(f for f, a in v.truth[txn].items() if a == "transactions.counterparty_country")
    other = [r[src] for r in v.tables[txn]]
    other = other[7:] + other[:7]  # same codes, another row order: a second country, not a copy
    for r, x in zip(v.tables[txn], other, strict=True):
        r["dest_country_code"] = x
    v.truth[txn]["dest_country_code"] = None
    res = discover(v, tmp_path)
    got = {p.source_field: p for p in primary(v, res) if p.object == txn}
    a, b = got[src], got["dest_country_code"]
    named = {a.target, b.target} - {None}
    assert "transactions.counterparty_country" in named
    assert a.needs_you and b.needs_you
    assert any("competes with" in f or "went to" in f or "almost as well" in f for f in a.flags)
    assert not eligible(a) and not eligible(b)


def test_an_exact_duplicate_column_is_an_alias_not_a_rival(tmp_path: Path, tables: Tables) -> None:
    v = make_variant(tables, 7, "sql", "dev", "clean")
    txn = next(o for o, e in v.entity_of.items() if e == "transactions")
    src = next(f for f, a in v.truth[txn].items() if a == "transactions.counterparty_country")
    for r in v.tables[txn]:
        r["dest_country_code"] = r[src]
    v.truth[txn]["dest_country_code"] = None
    res = discover(v, tmp_path)
    a = next(p for p in primary(v, res) if p.object == txn and p.source_field == src)
    assert not any("competes with dest_country_code" in f for f in a.flags)
    assert a.target == "transactions.counterparty_country"


# ---- name similarity alone ---------------------------------------------------------------------
def _col(name: str, values: list[Any], declared: str = "TEXT") -> tuple[Col, ObjCtx]:
    rows = [{name: x} for x in values]
    prof, data = profile_column(name, declared, rows)
    col = Col("t", name, prof, data, PiiFinding(path=name, data_class="category", source="default"))
    return col, ObjCtx("t", {name: col})


def test_a_name_with_nothing_behind_it_is_capped_below_the_bulk_floor(
    tmp_path: Path, tables: Tables
) -> None:
    col, ctx = _col("txn_amount", [(i * 37) % 9 + 1 for i in range(60)], "INTEGER")
    s = score_pair(col, BY_ID["transactions.amount"], ctx)
    assert "evidence is the name only" in s.flags
    v = make_variant(tables, 3, "sql", "dev", "clean")
    res = discover(v, tmp_path)
    capped = [p for p in res.proposals if "evidence is the name only" in p.flags and p.target]
    assert capped, "the clean variant has fields whose only support is the name"
    assert all(p.confidence <= NAME_ONLY_CEILING and not eligible(p) for p in capped)


def test_values_behind_the_name_lift_the_cap() -> None:
    codes = ["GB", "FR", "DE", "ES", "IT", "NL"] * 10
    col, ctx = _col("counterparty_country", codes)
    s = score_pair(col, BY_ID["transactions.counterparty_country"], ctx)
    assert "evidence is the name only" not in s.flags


# ---- signals that disagree -----------------------------------------------------------------------
def test_a_name_that_fits_over_values_that_do_not_is_forced_to_review() -> None:
    col, ctx = _col("country", ["North Region", "Old Town", "Inner Ring", "Harbour District"] * 15)
    s = score_pair(col, BY_ID["customers.country"], ctx)
    assert any(f.startswith("signals disagree") for f in s.flags), s.flags


# ---- the adversarial set ----------------------------------------------------------------------
@pytest.mark.parametrize("kind", ["sql", "search"])
@pytest.mark.parametrize(
    ("seed", "split"), [(100, "dev"), (101, "dev"), (500, "held"), (501, "held")]
)
def test_no_trap_is_accepted_without_a_person(
    tmp_path: Path, tables: Tables, kind: str, seed: int, split: str
) -> None:
    v = make_variant(tables, seed, kind, split, "mixed", adversarial=True)  # type: ignore[arg-type]
    res = discover(v, tmp_path)
    traps = 0
    for p in primary(v, res):
        leaf = p.source_field.rsplit(".", 1)[-1]
        cat = v.adversarial.get((p.object, leaf))
        if cat:
            traps += 1
        if truth_of(v, p) != p.target and p.target:
            assert p.needs_you, (cat, p.object, p.source_field, p.target, p.flags)
        assert not (eligible(p) and truth_of(v, p) != p.target)
    assert traps >= 4


def test_trap_fields_hold_what_the_truth_says(tables: Tables) -> None:
    v = make_variant(tables, 500, "sql", "held", "mixed", adversarial=True)
    cats = set(v.adversarial.values())
    assert cats == {"look-alike", "constant", "mixed"}
    d = make_variant(tables, 501, "sql", "held", "mixed", adversarial=True)
    assert set(d.adversarial.values()) == {"constant", "mixed", "decoy"}
    # a decoy is recorded as having no canonical target
    for (obj, leaf), cat in d.adversarial.items():
        if cat == "decoy":
            assert d.truth[obj][leaf] is None
