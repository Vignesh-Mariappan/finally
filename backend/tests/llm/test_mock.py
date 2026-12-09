"""Deterministic mock rule table (TEAM_CONTRACT §6)."""

from __future__ import annotations

import pytest

from app.llm.mock import mock_response


@pytest.mark.parametrize(
    "text, message, trades, changes",
    [
        ("buy 5 aapl", "Mock: buying 5 AAPL.", [{"ticker": "AAPL", "side": "buy", "quantity": 5.0}], []),
        ("  BUY   2.5   Msft ", "Mock: buying 2.5 MSFT.", [{"ticker": "MSFT", "side": "buy", "quantity": 2.5}], []),
        ("sell 3 tsla", "Mock: selling 3 TSLA.", [{"ticker": "TSLA", "side": "sell", "quantity": 3.0}], []),
        ("add pypl", "Mock: adding PYPL to your watchlist.", [], [{"ticker": "PYPL", "action": "add"}]),
        ("watch pypl", "Mock: adding PYPL to your watchlist.", [], [{"ticker": "PYPL", "action": "add"}]),
        ("remove nflx", "Mock: removing NFLX from your watchlist.", [], [{"ticker": "NFLX", "action": "remove"}]),
        ("Unwatch NFLX", "Mock: removing NFLX from your watchlist.", [], [{"ticker": "NFLX", "action": "remove"}]),
    ],
)
def test_action_rules(text, message, trades, changes):
    r = mock_response(text, cash=10000.0)
    assert r == {"message": message, "trades": trades, "watchlist_changes": changes}


@pytest.mark.parametrize(
    "text",
    ["hello", "buy aapl", "buy -5 aapl", "buy 5 aapl now", "what should I buy 5 aapl", "add", "sell"],
)
def test_fallback(text):
    r = mock_response(text, cash=12345.678)
    assert r == {
        "message": "Mock: I'm FinAlly, your AI trading assistant. You have $12,345.68 in cash.",
        "trades": [],
        "watchlist_changes": [],
    }


def test_invalid_ticker_still_matches_so_execution_reports_failure():
    r = mock_response("add $$$", cash=0)
    assert r["watchlist_changes"] == [{"ticker": "$$$", "action": "add"}]
