"""Model port and a deterministic fake. No provider adapters yet."""

from .ask_fake import ScriptedAskModel
from .fake import FakeChatModel, default_responder
from .openai_compat import OpenAICompatibleChatModel
from .port import ChatMessage, ChatModelPort, ChatRequest, ChatResponse

__all__ = [
    "ChatMessage",
    "ChatModelPort",
    "ChatRequest",
    "ChatResponse",
    "FakeChatModel",
    "OpenAICompatibleChatModel",
    "ScriptedAskModel",
    "default_responder",
]
