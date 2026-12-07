"""The two proof-of-concept runs on the synthetic unmodelled bank, with the scripted model.

What these measure is the plumbing and the controls: the events a screen is drawn from, that
they carry nothing raw and nothing denied, and that the planted decision errors can be reached
with the queries the explorer allows. They say nothing about what a real model would find.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from ella_domain import MemoryAudit
from ella_explore import (
    Entitlements,
    ExploreLoop,
    ExploreResult,
    SchemaCache,
    Shared,
    SqliteExploreSource,
)
from ella_explore.demo import DemoBank, build_demo_bank, scripted_model
from ella_explore.testing import Call, ScriptedModel
from ella_explore.usecases import parse_use_case, use_cases
from ella_tools.query import HandleStore, PersistentTokenVault


@pytest.fixture(scope="module")
def bank(tmp_path_factory: pytest.TempPathFactory) -> DemoBank:
    return build_demo_bank(tmp_path_factory.mktemp("bank"))


def shared_for(bank: DemoBank, tmp: Path) -> Shared:
    audit = MemoryAudit()
    vault = PersistentTokenVault(tmp / "v.sqlite")
    return Shared(
        {"bank": SqliteExploreSource("bank", bank.db, audit=audit)},
        vault,
        HandleStore(tmp / "h.sqlite", vault),
        audit,
        SchemaCache(),
    )


def run(
    bank: DemoBank, tmp: Path, use_case: str, **ent: Any
) -> tuple[ExploreResult, Shared, ScriptedModel]:
    sh = shared_for(bank, tmp)
    u = use_cases()[use_case]
    model = scripted_model(use_case, "bank", bank.key)
    loop = ExploreLoop(
        model=model,
        shared=sh,
        entitlements=Entitlements("ann", tools=u.tools, **ent),
        config=u.config(),
    )
    return loop.run(u.question), sh, model


def raw_values(bank: DemoBank, sh: Shared) -> list[str]:
    import sqlite3

    db = sqlite3.connect(f"file:{bank.db}?mode=ro", uri=True)
    c, t = bank.key["columns"], bank.key["tables"]
    out = [
        str(r[0])
        for table, col in (
            (t["customers"], c["customers.name"]),
            (t["accounts"], c["accounts.account_id"]),
            ("adj_log", "al_ref"),
        )
        for r in db.execute(f'SELECT DISTINCT "{col}" FROM "{table}"')
    ]
    db.close()
    return out


def test_explore_emits_what_the_stage_draws(bank: DemoBank, tmp_path: Path) -> None:
    res, sh, model = run(bank, tmp_path, "explore")
    assert res.status == "done"
    kinds = [e["event"] for e in res.events]
    for kind in ("run_started", "plan", "schema", "schema_object", "query", "view", "finding",
                 "refusal", "budget", "tool_result", "run_finished"):  # fmt: skip
        assert kind in kinds, kind
    assert len(res.findings) == 2 and all(f.basis == "exploratory" for f in res.findings)
    assert all(f.concept_draft and not f.flags for f in res.findings)
    assert [e["basis"] for e in res.events if e["event"] == "query"] == ["exploratory"] * 4
    assert all(sh.handles.meta(h).assumption for h in res.handles)  # type: ignore[union-attr]
    refusal = next(e for e in res.events if e["event"] == "refusal")
    assert refusal["code"] == "pattern_on_identifier" and refusal["reason"]
    budget = [e for e in res.events if e["event"] == "budget"][-1]
    assert budget["used"]["queries"] == 5 and budget["limits"]["queries"] == 30
    blob = json.dumps(res.events) + model.all_text()
    assert [v for v in raw_values(bank, sh) if v in blob] == []


def test_events_leave_out_a_denied_column(bank: DemoBank, tmp_path: Path) -> None:
    t, c = bank.key["tables"], bank.key["columns"]
    denied = c["customers.expected_monthly_turnover"]
    res, _, model = run(
        bank,
        tmp_path,
        "explore",
        denied_columns=frozenset({f"bank.{t['customers']}.{denied}"}),
    )
    assert any(e["event"] == "schema_object" and e["object"] == t["customers"] for e in res.events)
    assert denied not in json.dumps(res.events) + model.all_text()


def test_qa_finds_the_planted_decision_errors_and_nothing_else(
    bank: DemoBank, tmp_path: Path
) -> None:
    res, sh, model = run(bank, tmp_path, "qa_review")
    assert res.status == "done" and not [s for s in res.record.steps if s.status != "ok"]
    flagged = set()
    for f in res.findings:
        assert f.handles and f.queries and not f.flags
        token = f.title.split()[-1]
        flagged.add(sh.vault.lookup(token))
    assert flagged == {p["al_ref"] for p in bank.key["planted_errors"]}
    blob = json.dumps(res.events) + model.all_text()
    assert [v for v in raw_values(bank, sh) if v in blob] == []
    assert "treated as a known supplier" not in blob  # the written rationale is withheld


def test_an_answer_with_no_finding_is_asked_for_one_once(bank: DemoBank, tmp_path: Path) -> None:
    sh = shared_for(bank, tmp_path)
    t = bank.key["tables"]
    model = ScriptedModel(
        [
            [
                Call(
                    "run_query",
                    {"source": "bank", "statement": f"SELECT COUNT(*) AS n FROM {t['accounts']}"},
                )
            ],
            "Nothing stands out.",
            "There is nothing to record.",
        ]
    )
    u = use_cases()["explore"]
    res = ExploreLoop(
        model=model, shared=sh, entitlements=Entitlements("ann", tools=u.tools), config=u.config()
    ).run("look")
    assert res.status == "done" and res.answer == "There is nothing to record."
    assert "record_finding" in model.requests[-1].messages[-1].content


def test_a_value_registered_after_the_model_wrote_it_is_scrubbed_before_sending(
    bank: DemoBank, tmp_path: Path
) -> None:
    sh = shared_for(bank, tmp_path)
    t, c = bank.key["tables"], bank.key["columns"]
    name = next(v for v in raw_values(bank, sh) if " " in v)
    ask_names = Call(
        "run_query",
        {"source": "bank", "statement": f"SELECT {c['customers.name']} FROM {t['customers']}"},
    )
    guess = Call("scratchpad", {"action": "list"})
    model = ScriptedModel(
        [[Call("scratchpad", {"action": "list", "id": name}), ask_names, guess], "done"]
    )
    res = ExploreLoop(model=model, shared=sh, entitlements=Entitlements("ann")).run("look")
    assert res.status == "done"
    assert name not in model.all_text()


def test_use_case_files_cannot_widen_anything() -> None:
    assert set(use_cases()) == {"explore", "qa_review"}
    base = {"id": "x", "title": "x", "question": "x", "tools": ["describe"]}
    for bad in (
        {**base, "tools": ["run_governed_query"]},
        {**base, "tools": []},
        {**base, "skip_checks": True},
        {**base, "budgets": {"max_everything": 1}},
    ):
        with pytest.raises(ValueError):
            parse_use_case(bad)
    assert "run_code" not in use_cases()["qa_review"].tools
