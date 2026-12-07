"""Model prose that the scan stops is not sent on, and does not end the run.

Found in a real-model run: the national-ID detector reads "tin" inside an ordinary word followed
by a number ("distinct 1524 rows") as a tax number. The scan is unchanged; the finding is refused
with advice and its text is left out of the history.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from ella_discovery.testing import write_tables
from ella_domain import MemoryAudit
from ella_explore import (
    Entitlements,
    ExploreLoop,
    SchemaCache,
    Shared,
    SqliteExploreSource,
)
from ella_explore.testing import Call, ScriptedModel, tool_json
from ella_tools.query import HandleStore, PersistentTokenVault

BAD = "There are distinct 1524 rows here"


def run(tmp_path: Path, first_statement: str):  # type: ignore[no-untyped-def]
    db = write_tables(tmp_path / "d.sqlite", {"t": [{"k": i, "v": i % 3} for i in range(60)]})
    audit = MemoryAudit()
    vault = PersistentTokenVault(tmp_path / "v.sqlite")
    shared = Shared(
        {"d": SqliteExploreSource("d", db, audit=audit)},
        vault,
        HandleStore(tmp_path / "h.sqlite", vault),
        audit,
        SchemaCache(),
    )

    def finding(statement: str):  # type: ignore[no-untyped-def]
        def step(messages):  # type: ignore[no-untyped-def]
            q = next(
                r for m in messages if m.role == "tool" for r in [tool_json(m)] if "handle" in r
            )
            return [
                Call(
                    "record_finding",
                    {"title": "Rows", "statement": statement, "handles": [q["handle"]]},
                )
            ]

        return step

    model = ScriptedModel(
        [
            [Call("run_query", {"source": "d", "statement": "SELECT COUNT(*) AS n FROM t"})],
            finding(first_statement),
            finding("The table has 60 rows"),
            "Done.",
        ]
    )
    res = ExploreLoop(model=model, shared=shared, entitlements=Entitlements("ann")).run("look")
    return res, model, audit


def test_a_blocked_finding_is_refused_dropped_and_can_be_restated(tmp_path: Path) -> None:
    res, model, audit = run(tmp_path, BAD)
    assert res.status == "done", res.detail
    assert [f.statement for f in res.findings] == ["The table has 60 rows"]
    refusal = next(e for e in res.events if e["event"] == "refusal")
    assert refusal["code"] == "outbound_check" and "tin" in refusal["reason"]
    assert BAD not in model.all_text()
    assert any(kind == "explore.leak_blocked" for kind, _ in audit.events)


@pytest.mark.parametrize(
    "statement",
    [
        "Write to zelda.canary@example.com about it",
        "distinct 1524 rows, write to zelda.canary@example.com",
    ],
)
def test_any_other_block_still_ends_the_run(tmp_path: Path, statement: str) -> None:
    res, model, _ = run(tmp_path, statement)
    assert res.status == "blocked" and not res.findings
    assert "zelda.canary" not in model.all_text()
