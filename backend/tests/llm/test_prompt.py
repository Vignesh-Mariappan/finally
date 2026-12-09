"""Portfolio context, action summaries, and history construction."""

from __future__ import annotations

from app.llm.prompt import (
    SYSTEM_PROMPT,
    build_messages,
    build_portfolio_context,
    history_to_messages,
    summarize_actions,
)

PORTFOLIO = {
    "cash_balance": 8095.0,
    "positions_value": 1905.0,
    "total_value": 10000.0,
    "total_cost_basis": 1900.0,
    "total_unrealized_pnl": 5.0,
    "total_unrealized_pnl_pct": 0.2632,
    "positions": [
        {"ticker": "AAPL", "quantity": 10.0, "avg_cost": 190.0, "current_price": 190.5,
         "market_value": 1905.0, "cost_basis": 1900.0, "unrealized_pnl": 5.0,
         "unrealized_pnl_pct": 0.2632, "weight": 1.0, "updated_at": "x"},
        {"ticker": "TSLA", "quantity": 0.5, "avg_cost": 250.0, "current_price": None,
         "market_value": 125.0, "cost_basis": 125.0, "unrealized_pnl": 0.0,
         "unrealized_pnl_pct": 0.0, "weight": 0.0, "updated_at": "x"},
    ],
}
WATCHLIST = [
    {"ticker": "AAPL", "price": 190.5, "day_change_percent": 0.2632},
    {"ticker": "PYPL", "price": None, "day_change_percent": None},
]


def test_system_prompt_identity_and_schema():
    assert "FinAlly, an AI trading assistant" in SYSTEM_PROMPT
    assert '"watchlist_changes"' in SYSTEM_PROMPT


def test_context_contains_key_figures():
    text = build_portfolio_context(PORTFOLIO, WATCHLIST)
    assert "Cash: $8,095.00" in text
    assert "Total value: $10,000.00" in text
    assert "Unrealized P&L: +$5.00 (+0.26%)" in text
    assert "- AAPL: 10 sh, avg cost $190.00, price $190.50, value $1,905.00, 19.1% of total" in text
    assert "TSLA: 0.5 sh" in text and "no live price" in text
    assert "- AAPL: $190.50 (day +0.26%)" in text
    assert "- PYPL: no price yet" in text


def test_context_empty_portfolio():
    text = build_portfolio_context(
        {"cash_balance": 10000.0, "positions_value": 0.0, "total_value": 10000.0,
         "total_cost_basis": 0.0, "total_unrealized_pnl": 0.0, "total_unrealized_pnl_pct": 0.0,
         "positions": []},
        [],
    )
    assert "Positions: none" in text and "Watchlist: empty." in text
    assert "Cash is 100.0% of total value." in text


def test_summarize_actions():
    actions = {
        "trades": [
            {"ticker": "AAPL", "side": "buy", "quantity": 5.0, "status": "executed", "price": 190.5, "error": None},
            {"ticker": "TSLA", "side": "sell", "quantity": 10.0, "status": "failed", "price": None,
             "error": "Insufficient shares: have 0 TSLA"},
        ],
        "watchlist_changes": [
            {"ticker": "PYPL", "action": "add", "status": "failed", "error": "PYPL is already in the watchlist"},
            {"ticker": "NFLX", "action": "remove", "status": "executed", "error": None},
        ],
    }
    assert summarize_actions(actions) == (
        "[Action results: BUY 5 AAPL executed @ $190.50; "
        "SELL 10 TSLA FAILED (Insufficient shares: have 0 TSLA); "
        "watchlist add PYPL FAILED (PYPL is already in the watchlist); "
        "watchlist remove NFLX done]"
    )
    assert summarize_actions(None) == ""
    assert summarize_actions({"trades": [], "watchlist_changes": []}) == ""


def test_history_annotates_assistant_turns_and_limits_to_20():
    rows = []
    for i in range(30):
        rows.append({"role": "user", "content": f"u{i}", "actions": None})
    rows.append({
        "role": "assistant", "content": "Buying.",
        "actions": {"trades": [{"ticker": "AAPL", "side": "buy", "quantity": 1, "status": "executed",
                                "price": 100.0, "error": None}], "watchlist_changes": []},
    })
    msgs = history_to_messages(rows)
    assert len(msgs) == 20
    assert msgs[0]["content"] == "u11"
    assert msgs[-1] == {
        "role": "assistant",
        "content": "Buying.\n[Action results: BUY 1 AAPL executed @ $100.00]",
    }


def test_history_skips_unknown_roles():
    assert history_to_messages([{"role": "system", "content": "x"}]) == []


def test_build_messages_order():
    msgs = build_messages("CTX", [{"role": "user", "content": "earlier", "actions": None}], "now")
    assert msgs == [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "earlier"},
        {"role": "system", "content": "CTX"},
        {"role": "user", "content": "now"},
    ]
