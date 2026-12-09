"""LiteLLM → OpenRouter → Cerebras client (see the cerebras-inference skill)."""

from __future__ import annotations

import asyncio
import logging
import os

from app.config import get_settings

from .schemas import LLMResponse

logger = logging.getLogger(__name__)

MODEL = "openrouter/openai/gpt-oss-120b"
EXTRA_BODY = {"provider": {"order": ["cerebras"]}}
TIMEOUT_SECONDS = 30.0


class LLMNotConfiguredError(RuntimeError):
    """No OPENROUTER_API_KEY and mock mode is off."""

    detail = "AI assistant is not configured (OPENROUTER_API_KEY missing)"

    def __init__(self) -> None:
        super().__init__(self.detail)


def llm_status() -> dict:
    """``{"mock": bool, "configured": bool}`` for ``/api/health``."""
    settings = get_settings()
    return {"mock": settings.llm_mock, "configured": settings.llm_configured}


def _complete_sync(messages: list[dict], api_key: str) -> str | None:
    """Blocking LiteLLM call; returns the raw message content."""
    # Use litellm's bundled model-cost map instead of fetching it from GitHub on import.
    os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    import litellm  # heavy import; deferred until the first real call

    litellm.suppress_debug_info = True
    response = litellm.completion(
        model=MODEL,
        messages=messages,
        response_format=LLMResponse,
        reasoning_effort="low",
        extra_body=EXTRA_BODY,
        api_key=api_key,
        timeout=TIMEOUT_SECONDS,
    )
    return response.choices[0].message.content


async def call_llm(messages: list[dict], api_key: str) -> str | None:
    """Run the blocking completion in a worker thread with an overall timeout."""
    return await asyncio.wait_for(
        asyncio.to_thread(_complete_sync, messages, api_key),
        timeout=TIMEOUT_SECONDS + 5,
    )
