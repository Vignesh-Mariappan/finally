"""Deterministic mock responses for ``LLM_MOCK=true`` (TEAM_CONTRACT §6)."""

from __future__ import annotations

import re

_QTY = r"(\d+(?:\.\d+)?|\.\d+)"
_TICKER = r"(\S+)"

_RULES = [
    (re.compile(rf"^buy\s+{_QTY}\s+{_TICKER}$"), "buy"),
    (re.compile(rf"^sell\s+{_QTY}\s+{_TICKER}$"), "sell"),
    (re.compile(rf"^(?:add|watch)\s+{_TICKER}$"), "add"),
    (re.compile(rf"^(?:remove|unwatch)\s+{_TICKER}$"), "remove"),
]


def mock_response(message: str, cash: float) -> dict:
    """Return a raw structured response dict for ``message``; first matching rule wins."""
    text = " ".join(message.strip().lower().split())
    for pattern, kind in _RULES:
        match = pattern.match(text)
        if not match:
            continue
        if kind in ("buy", "sell"):
            qty_text, ticker = match.group(1), match.group(2).upper()
            verb = "buying" if kind == "buy" else "selling"
            return {
                "message": f"Mock: {verb} {qty_text} {ticker}.",
                "trades": [{"ticker": ticker, "side": kind, "quantity": float(qty_text)}],
                "watchlist_changes": [],
            }
        ticker = match.group(1).upper()
        msg = (
            f"Mock: adding {ticker} to your watchlist."
            if kind == "add"
            else f"Mock: removing {ticker} from your watchlist."
        )
        return {
            "message": msg,
            "trades": [],
            "watchlist_changes": [{"ticker": ticker, "action": kind}],
        }
    return {
        "message": (
            f"Mock: I'm FinAlly, your AI trading assistant. You have ${cash:,.2f} in cash."
        ),
        "trades": [],
        "watchlist_changes": [],
    }
