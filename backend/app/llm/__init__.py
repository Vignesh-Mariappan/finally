"""FinAlly AI chat assistant (LiteLLM → OpenRouter → Cerebras, with a deterministic mock).

Public API:
    create_chat_router   - APIRouter with POST /api/chat and GET /api/chat/history
    handle_chat          - async (ctx, message) -> §5 chat response dict
    llm_status           - {"mock": bool, "configured": bool} for /api/health
    LLMNotConfiguredError - raised by handle_chat when no key and not mock (router → 503)
    LLMResponse          - structured-output schema sent to the model
"""

from .chat import handle_chat
from .client import LLMNotConfiguredError, llm_status
from .router import create_chat_router
from .schemas import LLMResponse

__all__ = [
    "LLMNotConfiguredError",
    "LLMResponse",
    "create_chat_router",
    "handle_chat",
    "llm_status",
]
