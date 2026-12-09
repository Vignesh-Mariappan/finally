"""LLM-test fixtures. Shared ``service_ctx`` (tmp DB, fake source, priced cache) comes
from ``tests/conftest.py``. Nothing here ever touches the network."""

from __future__ import annotations

import pytest

from app.config import Settings
from app.llm import client

# The real (blocking) LiteLLM call, saved before the autouse guard replaces it.
REAL_COMPLETE_SYNC = client._complete_sync


def make_settings(*, mock: bool = False, key: str | None = "test-key") -> Settings:
    return Settings(
        db_path="unused",
        static_dir="unused",
        openrouter_api_key=key,
        llm_mock=mock,
        snapshot_interval_seconds=3600,
    )


@pytest.fixture
def mock_settings() -> Settings:
    return make_settings(mock=True, key=None)


@pytest.fixture
def live_settings() -> Settings:
    return make_settings(mock=False, key="test-key")


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    """Any un-stubbed real LLM call fails loudly instead of hitting OpenRouter."""

    def _blocked(messages, api_key):
        raise AssertionError("tests must stub the LLM call")

    monkeypatch.setattr(client, "_complete_sync", _blocked)


@pytest.fixture
def fake_llm(monkeypatch):
    """Stub the model: set ``fake_llm.reply`` (str) or ``fake_llm.error`` (Exception)."""

    class FakeLLM:
        reply: str | None = '{"message": "ok", "trades": [], "watchlist_changes": []}'
        error: Exception | None = None
        calls: list[list[dict]] = []

        def __call__(self, messages, api_key):
            self.calls.append(messages)
            if self.error is not None:
                raise self.error
            return self.reply

    fake = FakeLLM()
    fake.calls = []
    monkeypatch.setattr(client, "_complete_sync", fake)
    return fake
