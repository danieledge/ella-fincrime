"""OpenAI-compatible adapter. NOT IMPLEMENTED.

This is a placeholder so the shape of a real adapter is visible. Phase 0 runs on the fake
model only. A real adapter needs: the gateway URL and key from the environment, the
outbound leak scan, retries with a budget, and an admission report before it can be enabled.
"""

from __future__ import annotations

from .port import ChatRequest, ChatResponse


class OpenAICompatibleChatModel:
    def __init__(self, base_url: str, model: str) -> None:
        self._base_url = base_url
        self._model = model

    @property
    def model_id(self) -> str:
        return self._model

    def complete(self, request: ChatRequest) -> ChatResponse:
        raise NotImplementedError("OpenAI-compatible adapter is not implemented in Phase 0")
