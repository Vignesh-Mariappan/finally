"""handle_chat end-to-end against real services on a temp DB (LLM stubbed)."""

from __future__ import annotations

import json

import pytest

from app import db
from app.llm import LLMNotConfiguredError, handle_chat
from app.llm.chat import LLM_ERROR_MESSAGE, PARSE_ERROR_MESSAGE
from app.services import portfolio as services

from .conftest import make_settings


def _reply(message="ok", trades=(), changes=()):
    return json.dumps({"message": message, "trades": list(trades), "watchlist_changes": list(changes)})


class TestMockMode:
    async def test_buy(self, service_ctx, mock_settings):
        r = await handle_chat(service_ctx, "buy 5 aapl", mock_settings)
        assert r["role"] == "assistant" and r["id"] and r["created_at"]
        assert r["message"] == "Mock: buying 5 AAPL."
        assert r["actions"] == {
            "trades": [{"ticker": "AAPL", "side": "buy", "quantity": 5.0, "status": "executed",
                        "price": 190.0, "error": None}],
            "watchlist_changes": [],
        }
        assert db.get_cash(service_ctx.db_path) == pytest.approx(10000 - 950)

    async def test_sell_without_shares_fails(self, service_ctx, mock_settings):
        r = await handle_chat(service_ctx, "sell 3 tsla", mock_settings)
        [t] = r["actions"]["trades"]
        assert t["status"] == "failed" and t["price"] is None
        assert "Insufficient shares" in t["error"]

    async def test_watchlist_add_existing_fails_and_new_succeeds(self, service_ctx, mock_settings):
        r = await handle_chat(service_ctx, "add aapl", mock_settings)
        assert r["actions"]["watchlist_changes"] == [
            {"ticker": "AAPL", "action": "add", "status": "failed",
             "error": "AAPL is already in the watchlist"}
        ]
        r = await handle_chat(service_ctx, "watch pypl", mock_settings)
        assert r["actions"]["watchlist_changes"][0]["status"] == "executed"
        assert "PYPL" in [w["ticker"] for w in services.get_watchlist(service_ctx)]
        assert "PYPL" in service_ctx.market_source.get_tickers()

    async def test_remove(self, service_ctx, mock_settings):
        r = await handle_chat(service_ctx, "unwatch nflx", mock_settings)
        assert r["actions"]["watchlist_changes"][0]["status"] == "executed"
        r = await handle_chat(service_ctx, "remove nflx", mock_settings)
        assert r["actions"]["watchlist_changes"][0]["error"] == "NFLX is not in the watchlist"

    async def test_invalid_ticker_reported(self, service_ctx, mock_settings):
        r = await handle_chat(service_ctx, "add $$$", mock_settings)
        [c] = r["actions"]["watchlist_changes"]
        assert c["status"] == "failed" and "Invalid ticker" in c["error"]

    async def test_fallback_uses_live_cash(self, service_ctx, mock_settings):
        r = await handle_chat(service_ctx, "hello there", mock_settings)
        assert r["message"] == (
            "Mock: I'm FinAlly, your AI trading assistant. You have $10,000.00 in cash."
        )
        assert r["actions"] == {"trades": [], "watchlist_changes": []}

    async def test_persists_both_messages(self, service_ctx, mock_settings):
        await handle_chat(service_ctx, "  buy 1 aapl  ", mock_settings)
        rows = db.list_chat_messages(service_ctx.db_path)
        assert [(m["role"], m["content"]) for m in rows] == [
            ("user", "buy 1 aapl"), ("assistant", "Mock: buying 1 AAPL."),
        ]
        assert rows[0]["actions"] is None
        assert rows[1]["actions"]["trades"][0]["status"] == "executed"


class TestNotConfigured:
    async def test_raises_and_persists_nothing(self, service_ctx):
        with pytest.raises(LLMNotConfiguredError):
            await handle_chat(service_ctx, "hi", make_settings(mock=False, key=None))
        assert db.list_chat_messages(service_ctx.db_path) == []

    async def test_mock_works_without_key(self, service_ctx):
        r = await handle_chat(service_ctx, "hi", make_settings(mock=True, key=None))
        assert r["message"].startswith("Mock:")


class TestLiveMode:
    async def test_multi_action_partial_failures_in_order(self, service_ctx, live_settings, fake_llm):
        fake_llm.reply = "```json\n" + _reply(
            "Rebalancing.",
            trades=[
                {"ticker": "aapl", "side": "buy", "quantity": 10},          # ok
                {"ticker": "AAPL", "side": "sell", "quantity": 4},          # ok (after buy)
                {"ticker": "ZZZZ", "side": "buy", "quantity": 1},           # no price → 409
                {"ticker": "MSFT", "side": "buy", "quantity": 1000},        # insufficient cash
                {"ticker": "bad ticker", "side": "buy", "quantity": 1},     # junk ticker
                {"ticker": "MSFT", "side": "hold", "quantity": 1},          # junk side
                "garbage",                                                  # junk item
            ],
            changes=[
                {"ticker": "PYPL", "action": "add"},
                {"ticker": "PYPL", "action": "add"},
                {"ticker": "XYZ", "action": "remove"},
                {"ticker": "PYPL", "action": "explode"},
            ],
        ) + "\n```"
        r = await handle_chat(service_ctx, "rebalance please", live_settings)
        trades = r["actions"]["trades"]
        assert [t["status"] for t in trades] == [
            "executed", "executed", "failed", "failed", "failed", "failed", "failed",
        ]
        assert trades[0] == {"ticker": "AAPL", "side": "buy", "quantity": 10.0,
                             "status": "executed", "price": 190.0, "error": None}
        assert trades[2]["error"].startswith("No price available yet for ZZZZ")
        assert trades[3]["error"].startswith("Insufficient cash")
        assert "Invalid ticker" in trades[4]["error"]
        assert "Invalid side" in trades[5]["error"]
        assert trades[6] == {"ticker": "", "side": "", "quantity": 0.0, "status": "failed",
                             "price": None, "error": "Malformed trade instruction"}
        for t in trades:
            assert set(t) == {"ticker", "side", "quantity", "status", "price", "error"}

        changes = r["actions"]["watchlist_changes"]
        assert [c["status"] for c in changes] == ["executed", "failed", "failed", "failed"]
        assert changes[1]["error"] == "PYPL is already in the watchlist"
        assert changes[2]["error"] == "XYZ is not in the watchlist"
        assert "Invalid watchlist action" in changes[3]["error"]
        for c in changes:
            assert set(c) == {"ticker", "action", "status", "error"}

        assert db.get_position(service_ctx.db_path, "AAPL")["quantity"] == pytest.approx(6.0)
        assert r["message"] == "Rebalancing."

    async def test_too_many_actions_capped(self, service_ctx, live_settings, fake_llm):
        fake_llm.reply = _reply(
            "Many.", trades=[{"ticker": "AAPL", "side": "buy", "quantity": 1}] * 12
        )
        r = await handle_chat(service_ctx, "go", live_settings)
        statuses = [t["status"] for t in r["actions"]["trades"]]
        assert statuses == ["executed"] * 10 + ["failed"] * 2
        assert "Too many trades" in r["actions"]["trades"][-1]["error"]
        assert r["actions"]["trades"][-1]["ticker"] == "AAPL"

    async def test_llm_exception_gives_friendly_200(self, service_ctx, live_settings, fake_llm):
        fake_llm.error = RuntimeError("boom")
        r = await handle_chat(service_ctx, "hi", live_settings)
        assert r["message"] == LLM_ERROR_MESSAGE
        assert r["actions"] == {"trades": [], "watchlist_changes": []}
        assert [m["role"] for m in db.list_chat_messages(service_ctx.db_path)] == ["user", "assistant"]

    async def test_timeout_gives_friendly_200(self, service_ctx, live_settings, fake_llm):
        fake_llm.error = TimeoutError()
        r = await handle_chat(service_ctx, "hi", live_settings)
        assert r["message"] == LLM_ERROR_MESSAGE

    @pytest.mark.parametrize("reply", [None, "", '{"message": "unterminated'])
    async def test_unparseable_gives_friendly_200(self, service_ctx, live_settings, fake_llm, reply):
        fake_llm.reply = reply
        r = await handle_chat(service_ctx, "hi", live_settings)
        assert r["message"] == PARSE_ERROR_MESSAGE
        assert r["actions"] == {"trades": [], "watchlist_changes": []}

    async def test_plain_text_reply_is_used(self, service_ctx, live_settings, fake_llm):
        fake_llm.reply = "You are 100% cash."
        r = await handle_chat(service_ctx, "hi", live_settings)
        assert r["message"] == "You are 100% cash."

    async def test_empty_message_with_actions_gets_fallback(self, service_ctx, live_settings, fake_llm):
        fake_llm.reply = _reply("", trades=[{"ticker": "AAPL", "side": "buy", "quantity": 1}])
        r = await handle_chat(service_ctx, "buy one apple", live_settings)
        assert r["message"] == "Processed your request: 1 of 1 action(s) succeeded."

    async def test_prompt_contains_context_history_and_new_message(
        self, service_ctx, live_settings, fake_llm
    ):
        await services.execute_trade(service_ctx, "AAPL", "buy", 2)
        fake_llm.reply = _reply("Sold.", trades=[{"ticker": "TSLA", "side": "sell", "quantity": 1}])
        await handle_chat(service_ctx, "sell 1 tsla", live_settings)
        fake_llm.reply = _reply("Noted.")
        await handle_chat(service_ctx, "what happened?", live_settings)

        messages = fake_llm.calls[-1]
        assert messages[0]["role"] == "system" and "FinAlly" in messages[0]["content"]
        context = messages[-2]
        assert context["role"] == "system"
        assert "- AAPL: 2 sh" in context["content"]
        assert "Cash: $9,620.00" in context["content"]
        assert "- NFLX: $600.00" in context["content"]
        assert messages[1:-2] == [
            {"role": "user", "content": "sell 1 tsla"},
            {"role": "assistant",
             "content": "Sold.\n[Action results: SELL 1 TSLA FAILED (Insufficient shares: have 0 TSLA)]"},
        ]
        assert messages[-1] == {"role": "user", "content": "what happened?"}

    async def test_history_is_capped_at_20(self, service_ctx, live_settings, fake_llm):
        for i in range(15):
            db.add_chat_message(service_ctx.db_path, "user", f"q{i}")
            db.add_chat_message(service_ctx.db_path, "assistant", f"a{i}")
        await handle_chat(service_ctx, "latest", live_settings)
        messages = fake_llm.calls[-1]
        assert len(messages) == 1 + 20 + 2
        assert messages[1]["content"] == "q5"
        assert messages[-1]["content"] == "latest"

    async def test_api_key_passed_to_client(self, service_ctx, fake_llm, monkeypatch):
        seen = {}

        def _capture(messages, api_key):
            seen["key"] = api_key
            return _reply()

        monkeypatch.setattr("app.llm.client._complete_sync", _capture)
        await handle_chat(service_ctx, "hi", make_settings(key="sk-test"))
        assert seen["key"] == "sk-test"
