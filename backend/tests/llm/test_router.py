"""POST /api/chat and GET /api/chat/history through a minimal FastAPI app."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.llm import create_chat_router
from app.llm.chat import LLM_ERROR_MESSAGE

from .conftest import make_settings


@pytest.fixture
def make_client(service_ctx):
    def _make(settings):
        app = FastAPI()
        app.state.settings = settings
        app.state.ctx = service_ctx
        app.include_router(create_chat_router())  # default get_ctx reads app.state.ctx
        return TestClient(app)

    return _make


def test_post_chat_mock_shape(make_client):
    client = make_client(make_settings(mock=True, key=None))
    r = client.post("/api/chat", json={"message": "buy 5 aapl"})
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"id", "role", "created_at", "message", "actions"}
    assert body["role"] == "assistant"
    assert body["message"] == "Mock: buying 5 AAPL."
    assert body["actions"]["trades"][0]["status"] == "executed"
    assert body["actions"]["watchlist_changes"] == []


@pytest.mark.parametrize(
    "payload", [{}, {"message": ""}, {"message": "   "}, {"message": "x" * 2001}, {"msg": "hi"}]
)
def test_post_chat_validation_422(make_client, payload):
    client = make_client(make_settings(mock=True, key=None))
    assert client.post("/api/chat", json=payload).status_code == 422


def test_post_chat_503_without_key(make_client):
    client = make_client(make_settings(mock=False, key=None))
    r = client.post("/api/chat", json={"message": "hi"})
    assert r.status_code == 503
    assert r.json() == {"detail": "AI assistant is not configured (OPENROUTER_API_KEY missing)"}
    assert client.get("/api/chat/history").json() == {"messages": []}


def test_post_chat_llm_failure_is_200(make_client, fake_llm):
    fake_llm.error = ConnectionError("network down")
    client = make_client(make_settings(mock=False, key="k"))
    r = client.post("/api/chat", json={"message": "hi"})
    assert r.status_code == 200
    assert r.json()["message"] == LLM_ERROR_MESSAGE


def test_post_chat_live_structured(make_client, fake_llm):
    fake_llm.reply = (
        'Here: {"message": "Adding PYPL.", "watchlist_changes": [{"ticker": "PYPL", "action": "add"}]}'
    )
    client = make_client(make_settings(mock=False, key="k"))
    body = client.post("/api/chat", json={"message": "watch paypal"}).json()
    assert body["message"] == "Adding PYPL."
    assert body["actions"] == {
        "trades": [],
        "watchlist_changes": [{"ticker": "PYPL", "action": "add", "status": "executed", "error": None}],
    }


def test_history(make_client):
    client = make_client(make_settings(mock=True, key=None))
    client.post("/api/chat", json={"message": "hello"})
    client.post("/api/chat", json={"message": "add pypl"})
    msgs = client.get("/api/chat/history").json()["messages"]
    assert [(m["role"], m["content"]) for m in msgs] == [
        ("user", "hello"),
        ("assistant", "Mock: I'm FinAlly, your AI trading assistant. You have $10,000.00 in cash."),
        ("user", "add pypl"),
        ("assistant", "Mock: adding PYPL to your watchlist."),
    ]
    for m in msgs:
        assert set(m) == {"id", "role", "content", "actions", "created_at"}
    assert msgs[0]["actions"] is None
    assert msgs[3]["actions"]["watchlist_changes"][0]["status"] == "executed"

    limited = client.get("/api/chat/history", params={"limit": 2}).json()["messages"]
    assert [m["content"] for m in limited] == [msgs[2]["content"], msgs[3]["content"]]


@pytest.mark.parametrize("limit", [0, 501, "abc"])
def test_history_bad_limit(make_client, limit):
    client = make_client(make_settings(mock=True, key=None))
    assert client.get("/api/chat/history", params={"limit": limit}).status_code == 422


def test_custom_get_ctx_dependency(service_ctx):
    app = FastAPI()
    app.state.settings = make_settings(mock=True, key=None)
    app.include_router(create_chat_router(get_ctx=lambda: service_ctx))
    r = TestClient(app).post("/api/chat", json={"message": "hi"})
    assert r.status_code == 200


def test_wired_into_main_app(client):
    """Through the real create_app (shared conftest: LLM_MOCK settings, fake market source)."""
    r = client.post("/api/chat", json={"message": "buy 1 msft"})
    assert r.status_code == 200
    assert r.json()["actions"]["trades"][0]["status"] == "executed"
    assert client.get("/api/portfolio").json()["positions"][0]["ticker"] == "MSFT"
    assert len(client.get("/api/chat/history").json()["messages"]) == 2
