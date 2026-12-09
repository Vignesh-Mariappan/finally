"""The LiteLLM call is built per the cerebras-inference skill (litellm itself is stubbed)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from app.llm import LLMResponse, client, llm_status

from .conftest import REAL_COMPLETE_SYNC


def test_complete_sync_arguments(monkeypatch):
    import litellm

    captured = {}

    def fake_completion(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"message": "x"}'))])

    monkeypatch.setattr(litellm, "completion", fake_completion)
    out = REAL_COMPLETE_SYNC([{"role": "user", "content": "hi"}], "sk-x")
    assert out == '{"message": "x"}'
    assert captured["model"] == "openrouter/openai/gpt-oss-120b"
    assert captured["extra_body"] == {"provider": {"order": ["cerebras"]}}
    assert captured["reasoning_effort"] == "low"
    assert captured["response_format"] is LLMResponse
    assert captured["api_key"] == "sk-x"
    assert captured["timeout"] == client.TIMEOUT_SECONDS


async def test_call_llm_runs_in_thread(monkeypatch):
    import threading

    main_thread = threading.get_ident()
    seen = {}

    def fake(messages, api_key):
        seen["thread"] = threading.get_ident()
        return "out"

    monkeypatch.setattr(client, "_complete_sync", fake)
    assert await client.call_llm([], "k") == "out"
    assert seen["thread"] != main_thread


async def test_call_llm_overall_timeout(monkeypatch):
    import time

    monkeypatch.setattr(client, "TIMEOUT_SECONDS", -4.9)  # wait_for budget = 0.1s
    monkeypatch.setattr(client, "_complete_sync", lambda m, k: time.sleep(0.5))
    with pytest.raises(asyncio.TimeoutError):
        await client.call_llm([], "k")


def test_llm_status(monkeypatch):
    monkeypatch.setenv("LLM_MOCK", "TRUE")
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    assert llm_status() == {"mock": True, "configured": False}
    monkeypatch.setenv("LLM_MOCK", "false")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test")
    assert llm_status() == {"mock": False, "configured": True}
