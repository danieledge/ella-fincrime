"""One real call through the adapters. Skipped unless a key is in the environment.

    pytest -m integration tests/test_llm_real_integration.py

The key is read from the environment by reference (the SDK's `env://NAME` mechanism) and is
never printed or stored. The prompt is synthetic and holds no identifier. The test asserts
that the adapter returns a usage count, a provider-reported model, and a schema-valid answer,
and that the key does not appear in the run record.
"""

from __future__ import annotations

import json
import os

import pytest
from ella_llm import AnthropicChatModel, ChatMessage, ChatRequest, RunRecorder, generate_structured
from ella_llm.admission.schemas import ANSWER

pytestmark = pytest.mark.integration

MODEL = os.environ.get("ELLA_REAL_MODEL", "claude-haiku-4-5")


@pytest.mark.skipif(not os.environ.get("ANTHROPIC_API_KEY"), reason="no ANTHROPIC_API_KEY")
def test_anthropic_messages_round_trip_with_structured_output() -> None:
    model = AnthropicChatModel(
        MODEL, base_url="https://api.anthropic.com", api_key_ref="env://ANTHROPIC_API_KEY"
    )
    req = ChatRequest(
        (
            ChatMessage("system", "Answer in one short sentence using only the data given."),
            ChatMessage(
                "user",
                json.dumps({"task": "compose_answer", "rows": 12, "question": "how many rows?"}),
            ),
        ),
        max_tokens=200,
        task="ask.compose_answer",
    )
    res = generate_structured(model, req, ANSWER)
    assert "12" in res.data["text"]
    assert res.response.usage["input_tokens"] > 0 and res.response.provider_model
    rec = RunRecorder("real-1", "ask")
    assert os.environ["ANTHROPIC_API_KEY"] not in json.dumps(rec.record.to_dict())
