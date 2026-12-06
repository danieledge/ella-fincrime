"""The free-text gate in the API: configuration, the structured notice on every response, and the
canary paths (docs/adr/0040, 0080).

The canary is an uncommon two-word name that is in no list and matches no pattern. It is typed
into a question, written into an analyst note and planted in an alert narrative. With the default
gate no model prompt may contain it, and a viewer never sees it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from ella_api import Settings, create_app
from ella_api.freetext import FreeTextConfigError, build_free_text, notice_view
from ella_llm import FakeChatModel, ScriptedAskModel
from ella_synth import generate
from ella_vault import (
    CapsWordRedactor,
    FreeTextGate,
    PatternRedactor,
    RedactionPipeline,
    ReleaseGate,
    ScriptRedactor,
)
from ella_vault.freetext_eval import qualify
from fastapi.testclient import TestClient

from conftest import SPEC, hdr

CANARY = "Zyxwen Quorthal"
SURNAME = "Quorthal"
NARRATIVE = f"Rule STRUCT-CASH fired. The customer said the cash came from {CANARY}, a cousin."
PIPELINE = "patterns+script+caps"


class Cap(FakeChatModel):
    def prompts(self) -> str:
        return "\n".join(m.content for r in self.requests for m in r.messages)


def plant(synth: Path, text: str) -> str:
    f = synth / "feed" / "tm_alerts.json"
    doc = json.loads(f.read_text())
    aid = doc["records"][0]["alert_id"]
    doc["records"][0]["narrative"] = text
    f.chmod(0o644)
    f.write_text(json.dumps(doc))
    f.chmod(0o444)  # the feed is read-only; a writable file is a write-access finding
    return aid


def make(tmp: Path, **kw: Any) -> tuple[TestClient, Cap, ScriptedAskModel, str]:
    generate(tmp / "synth", 7)
    aid = plant(tmp / "synth", NARRATIVE)
    cap, ask = Cap(), ScriptedAskModel()
    app = create_app(Settings(data_dir=tmp, auth_tokens=SPEC, **kw), model=cap, ask_model=ask)
    return TestClient(app), cap, ask, aid


@pytest.fixture
def closed(tmp_path: Path) -> tuple[TestClient, Cap, ScriptedAskModel, str]:
    return make(tmp_path)


@pytest.fixture(scope="module")
def qual_file(tmp_path_factory: pytest.TempPathFactory) -> Path:
    pipe = RedactionPipeline([PatternRedactor(), ScriptRedactor(), CapsWordRedactor()])
    q = qualify(pipe, n=500)
    p = tmp_path_factory.mktemp("qual") / "qualification.json"
    q.save(p)
    return p


# ---- configuration ---------------------------------------------------------------------------
def test_nothing_configured_is_a_closed_gate(tmp_path: Path) -> None:
    setup = build_free_text(Settings(data_dir=tmp_path))
    ok, why = setup.gate.decision("T1")
    assert not ok and "no redaction pipeline" in why
    assert setup.route_policy.free_text is setup.gate


def test_a_qualification_file_that_cannot_be_read_stops_start_up(tmp_path: Path) -> None:
    bad = tmp_path / "q.json"
    for body in ("not json", "{}", '{"pipeline": 3}'):
        bad.write_text(body)
        with pytest.raises(FreeTextConfigError, match="cannot be used"):
            create_app(
                Settings(
                    data_dir=tmp_path / "d", auth_tokens=SPEC,
                    free_text_pipeline=PIPELINE, free_text_qualification=bad,
                )
            )  # fmt: skip
    with pytest.raises(FreeTextConfigError, match="cannot be used"):
        build_free_text(
            Settings(
                data_dir=tmp_path, free_text_pipeline=PIPELINE,
                free_text_qualification=tmp_path / "missing.json",
            )
        )  # fmt: skip


def test_a_file_without_a_pipeline_name_or_with_an_unknown_one_is_refused(
    tmp_path: Path, qual_file: Path
) -> None:
    with pytest.raises(FreeTextConfigError, match="PIPELINE is not"):
        build_free_text(Settings(data_dir=tmp_path, free_text_qualification=qual_file))
    with pytest.raises(FreeTextConfigError, match="not a known pipeline"):
        build_free_text(
            Settings(
                data_dir=tmp_path, free_text_pipeline="nope", free_text_qualification=qual_file
            )
        )
    with pytest.raises(FreeTextConfigError, match="BOUND"):
        build_free_text(Settings(data_dir=tmp_path, free_text_bound="whatever"))


def test_a_pipeline_that_differs_from_the_file_is_closed_not_an_error(
    tmp_path: Path, qual_file: Path
) -> None:
    s = build_free_text(
        Settings(
            data_dir=tmp_path, free_text_pipeline="patterns", free_text_qualification=qual_file,
            free_text_min_recall=0.5, free_text_min_samples=200,
        )
    )  # fmt: skip
    ok, why = s.gate.decision("T1")
    assert not ok and "changed since it was measured" in why


def test_the_environment_names_the_file_never_a_value(
    tmp_path: Path, qual_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ELLA_FREE_TEXT_PIPELINE", PIPELINE)
    monkeypatch.setenv("ELLA_FREE_TEXT_QUALIFICATION", str(qual_file))
    monkeypatch.setenv("ELLA_FREE_TEXT_MIN_RECALL", "0.5")
    monkeypatch.setenv("ELLA_FREE_TEXT_MIN_SAMPLES", "200")
    s = Settings.from_env()
    assert s.free_text_qualification == qual_file and s.free_text_min_recall == 0.5
    assert build_free_text(s).gate.is_open("T1")


# ---- default deployment: closed -----------------------------------------------------------------
def test_triage_never_sends_the_canary_and_the_response_says_so(
    closed: tuple[TestClient, Cap, ScriptedAskModel, str],
) -> None:
    c, cap, _ask, aid = closed
    out = c.post(f"/triage/{aid}", headers=hdr("ann")).json()
    assert SURNAME not in cap.prompts() and "Zyxwen" not in cap.prompts()
    n = out["free_text_notice"]
    assert n["state"] == "withheld" and n["qualified"] is False
    assert "no redaction pipeline" in n["gate_reason"]
    assert "alert.narrative" in {i["source"] for i in n["notices"]}
    assert {i["code"] for i in n["notices"]} == {"free_text_withheld"}
    assert CANARY not in json.dumps(out)
    # the stored record has the same report, and the run read-back carries the notice too
    got = c.get(f"/runs/{out['run_id']}", headers=hdr("ann")).json()
    assert got["output"]["free_text"]["notices"] and got["free_text_notice"] == n


def test_workspace_run_carries_the_notice_and_a_new_alert_shows_the_gate(
    closed: tuple[TestClient, Cap, ScriptedAskModel, str],
) -> None:
    c, _cap, _ask, aid = closed
    before = c.get(f"/triage/{aid}/workspace", headers=hdr("ann")).json()
    assert before["free_text_notice"]["state"] == "none"
    assert before["free_text_notice"]["qualified"] is False
    after = c.post(f"/triage/{aid}/run", headers=hdr("ann")).json()
    assert after["free_text_notice"]["state"] == "withheld"
    assert CANARY not in json.dumps(after)


def test_canary_in_an_analyst_note_stays_out_of_every_prompt_and_every_other_reader(
    closed: tuple[TestClient, Cap, ScriptedAskModel, str],
) -> None:
    c, cap, ask, aid = closed
    r = c.post(
        f"/triage/{aid}/notes", json={"text": f"Spoke to {CANARY} today"}, headers=hdr("ann")
    )
    assert r.status_code == 200
    c.post(f"/triage/{aid}/run", headers=hdr("ann"))
    c.post("/ask", json={"question": "show me 5 wholesale customers"}, headers=hdr("ann"))
    assert SURNAME not in cap.prompts() and SURNAME not in ask.all_prompt_text()
    # the note belongs to its author: another analyst's workspace does not have it
    other = c.get(f"/triage/{aid}/workspace", headers=hdr("bob")).json()
    assert CANARY not in json.dumps(other)
    assert c.get(f"/triage/{aid}/workspace", headers=hdr("viewer")).status_code == 403


def test_canary_in_the_question_is_tokenised_before_the_model_and_the_viewer_sees_no_raw(
    closed: tuple[TestClient, Cap, ScriptedAskModel, str],
) -> None:
    c, _cap, ask, _aid = closed
    q = f"show me 5 wholesale customers referred by {CANARY}"
    r = c.post("/ask", json={"question": q}, headers=hdr("viewer"))
    assert r.status_code == 200
    assert SURNAME not in ask.all_prompt_text() and "Zyxwen" not in ask.all_prompt_text()
    body = r.json()
    assert CANARY not in json.dumps(body)
    assert body["free_text_notice"]["state"] == "none"  # typed text is scrubbed, not withheld
    rid = body["run_id"]
    masked = c.get(f"/ask/{rid}", headers=hdr("viewer")).json()
    assert CANARY not in json.dumps(masked) and "free_text_notice" in masked
    assert c.get(f"/ask/{rid}?view=raw", headers=hdr("viewer")).status_code == 403


def test_the_instruction_gate_withholds_the_typed_question_and_says_so(tmp_path: Path) -> None:
    c, _cap, ask, _aid = make(tmp_path, free_text_instruction="gate")
    body = c.post(
        "/ask", json={"question": f"show me 5 wholesale customers near {CANARY}"},
        headers=hdr("ann"),
    ).json()  # fmt: skip
    assert SURNAME not in ask.all_prompt_text()
    assert body["free_text_notice"]["state"] == "withheld"
    assert "question" in {i["source"] for i in body["free_text_notice"]["notices"]}


def test_streamed_answer_closes_with_the_notice(
    closed: tuple[TestClient, Cap, ScriptedAskModel, str],
) -> None:
    c, _cap, _ask, _aid = closed
    with c.stream(
        "POST", "/ask",
        json={"question": f"show me 5 wholesale customers near {CANARY}", "stream": True},
        headers=hdr("ann"),
    ) as r:  # fmt: skip
        text = "".join(r.iter_text())
    assert CANARY not in text and SURNAME not in text
    finished = [
        json.loads(ln[6:]) for ln in text.splitlines() if ln.startswith("data: ")
        and '"run_finished"' in ln
    ]  # fmt: skip
    assert finished and finished[-1]["free_text_notice"]["state"] == "none"


def test_status_shows_the_gate_and_gives_the_detail_to_administrators_only(
    closed: tuple[TestClient, Cap, ScriptedAskModel, str],
) -> None:
    c, *_ = closed
    v = c.get("/status", headers=hdr("viewer")).json()["free_text"]
    assert v["qualified"] is False and "reason" in v and "gate" not in v
    a = c.get("/status", headers=hdr("root")).json()["free_text"]
    assert a["gate"]["min_recall"] == {"NAME": 0.95}


def test_viewers_get_no_narrative_in_any_alert_view(
    closed: tuple[TestClient, Cap, ScriptedAskModel, str],
) -> None:
    c, *_ = closed
    rows = c.get("/alerts", headers=hdr("viewer")).json()
    assert CANARY not in json.dumps(rows)
    assert c.get("/alerts?view=raw", headers=hdr("viewer")).status_code == 403
    assert CANARY in json.dumps(c.get("/alerts?view=raw", headers=hdr("ann")).json())


# ---- replay -------------------------------------------------------------------------------------
def test_replay_under_the_same_gate_matches_and_carries_the_notice(
    closed: tuple[TestClient, Cap, ScriptedAskModel, str],
) -> None:
    c, _cap, _ask, aid = closed
    run = c.post(f"/triage/{aid}", headers=hdr("ann")).json()
    rep = c.get(f"/runs/{run['run_id']}/replay", headers=hdr("ann"))
    assert rep.status_code == 200 and rep.json()["match"] is True
    assert rep.json()["free_text_notice"]["state"] == "withheld"
    a = c.post("/ask", json={"question": "show me 5 wholesale customers"}, headers=hdr("ann"))
    arep = c.get(f"/ask/{a.json()['run_id']}/replay", headers=hdr("ann"))
    assert arep.status_code == 200 and arep.json()["match"] is True


def test_replay_after_the_gate_changed_says_the_policy_is_not_the_one_the_run_used(
    tmp_path: Path, qual_file: Path
) -> None:
    c1, _cap, _ask, aid = make(tmp_path)
    run = c1.post(f"/triage/{aid}", headers=hdr("ann")).json()
    c2 = TestClient(
        create_app(
            Settings(
                data_dir=tmp_path, auth_tokens=SPEC, free_text_pipeline=PIPELINE,
                free_text_qualification=qual_file, free_text_min_recall=0.5,
                free_text_min_samples=200,
            ),
            model=Cap(),
        )
    )  # fmt: skip
    st = c2.get("/status", headers=hdr("root")).json()["free_text"]
    assert st["qualified"] is True
    rep = c2.get(f"/runs/{run['run_id']}/replay", headers=hdr("ann"))
    assert rep.status_code == 409
    d = rep.json()["detail"]
    assert d["code"] == "free_text_policy_changed" and "pipeline" in d["why"]


# ---- an open gate -------------------------------------------------------------------------------
def test_an_open_gate_redacts_the_canary_and_labels_the_notice_redacted(
    tmp_path: Path, qual_file: Path
) -> None:
    c, cap, _ask, aid = make(
        tmp_path, free_text_pipeline=PIPELINE, free_text_qualification=qual_file,
        free_text_min_recall=0.5, free_text_min_samples=200,
    )  # fmt: skip
    out = c.post(f"/triage/{aid}", headers=hdr("ann")).json()
    assert SURNAME not in cap.prompts() and "Zyxwen" not in cap.prompts()
    n = out["free_text_notice"]
    assert n["state"] == "redacted" and n["qualified"] is True and n["pipeline"]
    assert {i["code"] for i in n["notices"]} == {"free_text_redacted"}
    assert {r.label for r in cap.requests} == {"freetext_scrubbed"}
    assert sum(sum(i.get("replaced", {}).values()) for i in n["notices"]) >= 1


# ---- the notice itself -------------------------------------------------------------------------
def test_notice_view_picks_the_worst_state_and_holds_no_text() -> None:
    gate = FreeTextGate.closed(ReleaseGate())
    report = {
        "status": gate.status(),
        "notices": [
            {"code": "free_text_redacted", "source": "a", "chars": 5, "reason": "r",
             "occurrences": 2, "replaced": {"NAME": 1}},
            {"code": "free_text_redactor_failed", "source": "b", "chars": 9, "reason": "r2"},
            {"code": "free_text_withheld", "source": "c", "chars": 1, "reason": "r3",
             "detail": "secret detail"},
        ],
    }  # fmt: skip
    v = notice_view(report)
    assert v["state"] == "redactor_failed"
    assert [i["source"] for i in v["notices"]] == ["b", "c", "a"]
    assert "secret detail" not in json.dumps(v)
    assert notice_view(None)["state"] == "none"
