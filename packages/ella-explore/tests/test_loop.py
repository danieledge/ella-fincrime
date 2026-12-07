"""The loop on an unmodelled database with obfuscated names, driven by a scripted model.

The model here is a script. These tests are about the plumbing and the controls around it: that
discovery tools give a model enough to work out an unknown schema, that a refusal can be
corrected, and that every step is recorded and replayable.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ella_audit import AuditLog
from ella_explore import (
    ExploreConfig,
    ExploreLoop,
    RunStore,
    replay_queries,
    what_the_model_saw,
)
from ella_explore.testing import CANARY_EMAILS, Call, Env, ScriptedModel, tool_json


def run(
    env: Env, steps: list[Any], task: str = "figure out this database", **kw: Any
) -> tuple[Any, ScriptedModel]:
    model = ScriptedModel(steps)
    loop = ExploreLoop(
        model=model,
        shared=env.shared,
        entitlements=env.entitlements(),
        config=kw.pop("config", ExploreConfig()),
        **kw,
    )
    return loop.run(task), model


def test_orientation_on_an_unmodelled_schema(env: Env) -> None:
    cust, txn, acct = env.obj["customers"], env.obj["transactions"], env.obj["accounts"]
    seen: dict[str, Any] = {}

    res, model = run(
        env,
        [
            [Call("list_sources")],
            lambda m: [
                Call("describe", {"source": "wh", "object": cust}),
                Call("describe", {"source": "wh", "object": acct}),
                Call("describe", {"source": "wh", "object": txn}),
            ],
            lambda m: (
                seen.update(customer=tool_json(m[-3]), txn=tool_json(m[-1]))
                or [
                    Call(
                        "scratchpad",
                        {
                            "action": "add",
                            "kind": "note",
                            "text": "second table is postings; account column joins to the accounts table",
                        },
                    )
                ]
            ),
            "It looks like customers, accounts and postings.",
        ],
    )
    assert res.status == "done"
    cols = {c["name"]: c for c in seen["customer"]["columns"]}
    classes = {c["class"] for c in cols.values()}
    assert {"token", "category", "number", "date"} <= classes
    # the name column is found from its values although its name says nothing
    name_cols = [
        c for c in cols.values() if c["class"] == "token" and c.get("token_type") == "NAME"
    ]
    assert name_cols
    # joins between the tables are inferred from value overlap, as names and ratios only
    joins = seen["txn"]["likely_joins"]
    assert joins and all(set(j) == {"left", "right", "overlap"} for j in joins)
    assert not [n for n in env.canaries if n in model.all_text()]
    assert res.record.notes and res.record.notes[0].kind == "note"


def test_self_correction_after_an_error(env: Env) -> None:
    txn = env.obj["transactions"]
    res, _model = run(
        env,
        [
            [
                Call("run_query", {"source": "wh", "statement": f"SELECT amount FROM {txn}"})
            ],  # no such column
            [Call("run_query", {"source": "wh", "statement": "SELEKT 1"})],
            [Call("describe", {"source": "wh", "object": txn})],
            [Call("run_query", {"source": "wh", "statement": f"SELECT COUNT(*) AS n FROM {txn}"})],
            "Counted.",
        ],
    )
    codes = [(s.tool, s.status, s.code) for s in res.record.steps]
    assert codes[0][1:] == ("error", "source_error")
    assert "unknown column amount" in res.record.steps[0].model_saw
    assert codes[1][1] == "refused" or codes[1][1] == "error"
    assert codes[3][1] == "ok"
    assert res.status == "done"


def test_a_token_in_a_literal_resolves_to_the_value(env: Env) -> None:
    txn = env.obj["transactions"]
    cp_col = next(c for c, t in env.source.columns(txn) if c == "cpid")
    holder: dict[str, str] = {}

    def pick(msgs: list[Any]) -> list[Call]:
        holder["tok"] = tool_json(msgs[-1])["summary"]["sample"][0][cp_col]
        return [
            Call(
                "run_query",
                {
                    "source": "wh",
                    "statement": f"SELECT COUNT(*) AS n FROM {txn} WHERE {cp_col} = '{holder['tok']}'",
                },
            )
        ]

    res, model = run(
        env,
        [
            [
                Call(
                    "run_query",
                    {"source": "wh", "statement": f"SELECT {cp_col} FROM {txn} LIMIT 3"},
                )
            ],
            pick,
            "ok",
        ],
    )
    last = tool_json([m for m in model.requests[-1].messages if m.role == "tool"][-1])
    assert last["tokens_resolved_in_statement"] == 1
    assert last["summary"]["sample"][0]["n"] >= 1
    # the recorded statement shows the token, not the value
    assert holder["tok"] in res.record.queries[-1].text


def test_events_are_structured_for_the_stream(env: Env) -> None:
    events: list[tuple[str, dict[str, Any]]] = []
    res, _ = run(
        env,
        [[Call("run_query", {"source": "wh", "statement": "SELECT cd FROM codes"})], "done"],
        emit=lambda k, d: events.append((k, d)),
    )
    kinds = [k for k, _ in events]
    assert kinds[0] == "run_started" and kinds[-1] == "run_finished"
    assert {"tool_call", "tool_result", "query"} <= set(kinds)
    assert [d["seq"] for _, d in events] == list(range(len(events)))
    assert all(d["run_id"] == res.run_id for _, d in events)
    q = next(d for k, d in events if k == "query")
    assert q["basis"] == "exploratory" and q["language"] == "sql"


def test_every_tool_call_is_in_the_hash_chained_audit_log(
    tmp_path: Path, world: Any, sandbox: Any
) -> None:
    from ella_explore.testing import make_env

    log = AuditLog(tmp_path / "audit.sqlite")
    env = make_env(tmp_path, world, audit=log, runner=sandbox)
    _res, _ = run(
        env,
        [
            [
                Call("list_sources"),
                Call("run_query", {"source": "wh", "statement": "SELECT cd FROM codes"}),
            ],
            "done",
        ],
        store=RunStore(tmp_path / "runs"),
    )
    assert log.verify().ok
    kinds = [e["kind"] for e in log.events()]
    assert kinds.count("explore.tool_call") == 2
    assert {"explore.run_started", "explore.run_finished", "explore.record_saved"} <= set(kinds)
    assert not any(c in str(log.events()) for c in env.canaries)


def test_run_record_replays_and_shows_what_the_model_saw(tmp_path: Path, env: Env) -> None:
    store = RunStore(tmp_path / "runs")
    res, model = run(
        env,
        [
            [
                Call(
                    "run_query",
                    {"source": "wh", "statement": "SELECT cd, label FROM codes"},
                )
            ],
            "done",
        ],
        store=store,
    )
    rec = store.load(res.run_id)
    saw = what_the_model_saw(rec)
    assert saw[0]["model_saw"] in model.requests[1].messages[-1].content
    out = replay_queries(rec, env.shared.sources)
    assert [(r.ok, r.same_content) for r in out] == [(True, True)]
    # the record holds no raw identifying value
    assert not any(c in store.path(res.run_id).read_text() for c in env.canaries)


def test_a_value_the_model_writes_is_tokenised_in_the_history_not_a_block(env: Env) -> None:
    """A short code can be a tokenised value in one table and a plain category in another. If the
    model writes it, the run goes on and the conversation carries the token."""
    env.vault.register("VAL", ["XB"])
    res, model = run(
        env,
        [
            [
                Call(
                    "run_query",
                    {"source": "wh", "statement": "SELECT cd FROM codes WHERE cd = 'XB'"},
                )
            ],
            "I looked at XB.",
        ],
    )
    assert res.status == "done"
    sent = model.all_text()
    assert "XB" not in sent
    assert res.record.steps[0].status == "ok"


def test_a_withheld_answer_gets_one_chance_to_restate(env: Env) -> None:
    res, model = run(env, [f"Contact is {CANARY_EMAILS[0]}", "Restated: nothing personal."])
    assert res.status == "done" and res.answer == "Restated: nothing personal."
    assert CANARY_EMAILS[0] not in model.all_text()
    res2, _ = run(env, [f"Contact is {CANARY_EMAILS[0]}", f"Still {CANARY_EMAILS[1]}"])
    assert res2.status == "blocked"


def test_plan_estimates_and_queries_share_the_connection_without_deadlock(env: Env) -> None:
    """A query installs a progress handler on the shared SQLite connection. An estimate on
    another thread used to run on that connection unlocked, and the two hung each other."""
    import threading

    table = next(iter(env.obj.values()))
    sql = f'SELECT * FROM "{table}"'
    stop = threading.Event()

    def estimates() -> None:
        while not stop.is_set():
            env.source._estimate(sql)

    t = threading.Thread(target=estimates, daemon=True)
    t.start()
    runner = threading.Thread(
        target=lambda: [env.source._session.query(sql) for _ in range(300)], daemon=True
    )
    runner.start()
    runner.join(timeout=30)
    stop.set()
    t.join(timeout=5)
    assert not runner.is_alive(), "queries hung while estimates ran on the same connection"
    assert not t.is_alive()
