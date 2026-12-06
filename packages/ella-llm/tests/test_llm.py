from __future__ import annotations

import json

import pytest
from ella_llm import ChatMessage, ChatRequest, FakeChatModel, OpenAICompatibleChatModel


def req(payload: dict[str, object]) -> ChatRequest:
    return ChatRequest(
        messages=(ChatMessage("system", "s"), ChatMessage("user", json.dumps(payload)))
    )


def payload() -> dict[str, object]:
    hit = {
        "indicator_id": "IND-STRUCT-01",
        "strength": "high",
        "hard": False,
        "polarity": "supports_suspicion",
        "evidence_ids": ["EV-1"],
        "metrics": {
            "count": 5,
            "total": 47000.0,
            "band_low": 9000.0,
            "threshold": 10000.0,
            "window_days": 14,
            "prior_count": 0,
            "prior_days": 90,
            "window_rate": 0.3,
            "prior_rate": 0.0,
        },
    }
    return {"alert": {"account_token": "ACCT_1"}, "indicator_hits": [hit]}


def test_fake_is_deterministic_and_records_requests() -> None:
    m = FakeChatModel()
    a, b = m.complete(req(payload())), m.complete(req(payload()))
    assert a.content == b.content and a.model_id == "fake-chat/1"
    assert len(m.requests) == 2 and "ACCT_1" in m.all_prompt_text()


def test_fake_default_claims_cite_the_hit_evidence() -> None:
    out = json.loads(FakeChatModel().complete(req(payload())).content)
    assert out["proposed_disposition"] == "ESCALATE"
    assert out["claims"][0]["evidence_ids"] == ["EV-1"]
    assert out["claims"][-1]["kind"] == "inference"


def test_real_adapter_is_a_stub() -> None:
    with pytest.raises(NotImplementedError):
        OpenAICompatibleChatModel("http://gateway.invalid", "m").complete(req(payload()))
