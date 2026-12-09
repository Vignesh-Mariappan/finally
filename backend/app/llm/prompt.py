"""System prompt, portfolio context, and conversation-history construction."""

from __future__ import annotations

from typing import Any

HISTORY_LIMIT = 20

SYSTEM_PROMPT = """\
You are FinAlly, an AI trading assistant inside a simulated trading workstation. \
The user trades with virtual money (no real funds at risk), using market orders that \
fill instantly at the current price.

What you do:
- Analyze the user's portfolio: composition, concentration risk, cash level, and P&L.
- Suggest trades with brief, concrete reasoning grounded in the portfolio data below.
- Execute trades when the user asks for them or agrees to a suggestion you made. Do NOT \
place trades the user has not asked for or agreed to.
- Manage the watchlist: add or remove tickers when asked, or when it clearly helps \
(e.g. adding a ticker the user is asking about).
- Be concise and data-driven: use the actual numbers, keep replies to a few short sentences \
or a short list.

Rules for actions:
- Quantities are in shares (fractional shares allowed, up to 4 decimals). If the user asks \
for a dollar amount, convert it using the current price and round down.
- The "Current portfolio" system message (placed just before the latest user message) is live and authoritative: it ALREADY includes the \
effects of every action earlier in the conversation. Use it for holdings, cash and values; \
never add up past trades yourself.
- Only buy what the available cash covers; only sell shares the user holds.
- Tickers are US symbols in upper case (e.g. AAPL, BRK.B).
- Your message is shown before the actions finish executing, and each action's result is \
shown to the user next to your message. Phrase actions as being placed ("Buying 5 AAPL at \
about $190"), never invent fill prices or confirmations.
- Earlier assistant turns may end with a line like "[Action results: ...]". That is a \
system annotation of what actually happened (including failures); use it to inform the \
user, but never write such annotations yourself.

Respond ONLY with a JSON object of this exact shape (no markdown, no extra text):
{"message": "<your reply to the user>", \
"trades": [{"ticker": "AAPL", "side": "buy", "quantity": 5}], \
"watchlist_changes": [{"ticker": "PYPL", "action": "add"}]}
"side" is "buy" or "sell"; "action" is "add" or "remove". Use empty arrays when there is \
nothing to do.\
"""


def _money(value: Any) -> str:
    if not isinstance(value, (int, float)):
        return "n/a"
    sign = "-" if value < 0 else ""
    return f"{sign}${abs(value):,.2f}"


def _signed_money(value: Any) -> str:
    if not isinstance(value, (int, float)):
        return "n/a"
    return ("+" if value >= 0 else "-") + f"${abs(value):,.2f}"


def _pct(value: Any) -> str:
    if not isinstance(value, (int, float)):
        return "n/a"
    return f"{value:+.2f}%"


def _qty(value: Any) -> str:
    if not isinstance(value, (int, float)):
        return "?"
    return f"{value:,.4f}".rstrip("0").rstrip(".")


def build_portfolio_context(portfolio: dict, watchlist: list[dict]) -> str:
    """Render the live portfolio + watchlist as compact text for the model."""
    total = portfolio.get("total_value") or 0.0
    cash = portfolio.get("cash_balance")
    lines = [
        "Current portfolio (live data as of right now; already reflects all actions above):",
        f"Cash: {_money(cash)} | Positions value: {_money(portfolio.get('positions_value'))} "
        f"| Total value: {_money(total)}",
        f"Unrealized P&L: {_signed_money(portfolio.get('total_unrealized_pnl'))} "
        f"({_pct(portfolio.get('total_unrealized_pnl_pct'))}) on cost basis "
        f"{_money(portfolio.get('total_cost_basis'))}",
    ]
    if isinstance(cash, (int, float)) and total:
        lines.append(f"Cash is {cash / total * 100:.1f}% of total value.")

    positions = portfolio.get("positions") or []
    if positions:
        lines.append("Positions (largest first):")
        for p in positions:
            price = p.get("current_price")
            price_txt = _money(price) if price is not None else "no live price (valued at cost)"
            value = p.get("market_value")
            share_of_total = (
                f", {value / total * 100:.1f}% of total"
                if isinstance(value, (int, float)) and total
                else ""
            )
            lines.append(
                f"- {p.get('ticker')}: {_qty(p.get('quantity'))} sh, avg cost "
                f"{_money(p.get('avg_cost'))}, price {price_txt}, value {_money(value)}"
                f"{share_of_total}, P&L {_signed_money(p.get('unrealized_pnl'))} "
                f"({_pct(p.get('unrealized_pnl_pct'))})"
            )
    else:
        lines.append("Positions: none (all cash).")

    if watchlist:
        lines.append("Watchlist:")
        for w in watchlist:
            price = w.get("price")
            if price is None:
                lines.append(f"- {w.get('ticker')}: no price yet")
            else:
                lines.append(
                    f"- {w.get('ticker')}: {_money(price)} (day {_pct(w.get('day_change_percent'))})"
                )
    else:
        lines.append("Watchlist: empty.")
    return "\n".join(lines)


def summarize_actions(actions: dict | None) -> str:
    """Compact one-line summary of executed/failed actions, for chat history."""
    if not isinstance(actions, dict):
        return ""
    parts: list[str] = []
    for t in actions.get("trades") or []:
        head = f"{str(t.get('side', '')).upper()} {_qty(t.get('quantity'))} {t.get('ticker')}"
        if t.get("status") == "executed":
            parts.append(f"{head} executed @ {_money(t.get('price'))}")
        else:
            parts.append(f"{head} FAILED ({t.get('error')})")
    for w in actions.get("watchlist_changes") or []:
        head = f"watchlist {w.get('action')} {w.get('ticker')}"
        if w.get("status") == "executed":
            parts.append(f"{head} done")
        else:
            parts.append(f"{head} FAILED ({w.get('error')})")
    return f"[Action results: {'; '.join(parts)}]" if parts else ""


def history_to_messages(history: list[dict]) -> list[dict]:
    """Convert stored chat rows (oldest→newest) to LLM chat messages."""
    messages: list[dict] = []
    for row in history[-HISTORY_LIMIT:]:
        role = row.get("role")
        if role not in ("user", "assistant"):
            continue
        content = str(row.get("content") or "")
        if role == "assistant":
            summary = summarize_actions(row.get("actions"))
            if summary:
                content = f"{content}\n{summary}" if content else summary
        messages.append({"role": role, "content": content})
    return messages


def build_messages(context: str, history: list[dict], user_message: str) -> list[dict]:
    """Full message list: system prompt, history, live context, then the new user turn.

    The live snapshot goes right before the newest user turn (not in the first system
    message) so the model treats it as the current state rather than re-adding past trades
    from the history.
    """
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        *history_to_messages(history),
        {"role": "system", "content": context},
        {"role": "user", "content": user_message},
    ]
