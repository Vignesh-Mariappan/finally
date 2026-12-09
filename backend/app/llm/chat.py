"""Chat orchestration: persist → LLM (or mock) → execute actions → persist → respond."""

from __future__ import annotations

import logging

from app import db
from app.config import Settings, get_settings
from app.context import AppContext
from app.services import portfolio as services

from . import client
from .mock import mock_response
from .prompt import HISTORY_LIMIT, build_messages, build_portfolio_context
from .schemas import (
    MAX_ACTIONS_PER_KIND,
    InvalidActionError,
    ParsedResponse,
    normalize_trade,
    normalize_watchlist_change,
    parse_llm_output,
)

logger = logging.getLogger(__name__)

LLM_ERROR_MESSAGE = (
    "Sorry, I couldn't reach my analysis engine just now. Please try again in a moment."
)
PARSE_ERROR_MESSAGE = (
    "Sorry, I had trouble understanding my own response there. Could you rephrase or try again?"
)


async def _get_response(ctx: AppContext, message: str, history: list[dict], mock: bool,
                        api_key: str | None) -> ParsedResponse:
    """Mock or real LLM response. Never raises: failures become a friendly message."""
    if mock:
        cash = services.get_portfolio(ctx)["cash_balance"]
        raw = mock_response(message, cash)
        return ParsedResponse(raw["message"], raw["trades"], raw["watchlist_changes"])
    try:
        context = build_portfolio_context(services.get_portfolio(ctx), services.get_watchlist(ctx))
        messages = build_messages(context, history, message)
        text = await client.call_llm(messages, api_key or "")
    except Exception as exc:
        logger.error("LLM call failed: %s: %s", type(exc).__name__, exc)
        return ParsedResponse(LLM_ERROR_MESSAGE)
    try:
        return parse_llm_output(text)
    except ValueError as exc:
        logger.error("LLM response could not be parsed: %s", exc)
        return ParsedResponse(PARSE_ERROR_MESSAGE)


async def _execute_trades(ctx: AppContext, items: list) -> list[dict]:
    results = []
    for index, item in enumerate(items):
        try:
            if index >= MAX_ACTIONS_PER_KIND:
                raise InvalidActionError(
                    f"Too many trades in one response (max {MAX_ACTIONS_PER_KIND})",
                    _best_effort_trade(item),
                )
            trade = normalize_trade(item)
        except InvalidActionError as exc:
            results.append({**exc.partial, "status": "failed", "price": None, "error": str(exc)})
            continue
        try:
            done = (await services.execute_trade(ctx, trade["ticker"], trade["side"],
                                                 trade["quantity"]))["trade"]
            results.append({
                "ticker": done["ticker"], "side": done["side"], "quantity": done["quantity"],
                "status": "executed", "price": done["price"], "error": None,
            })
        except services.ServiceError as exc:
            results.append({**trade, "status": "failed", "price": None, "error": exc.detail})
        except Exception:
            logger.exception("Unexpected error executing chat trade %s", trade)
            results.append({**trade, "status": "failed", "price": None,
                            "error": "Unexpected error executing trade"})
    return results


def _best_effort_trade(item: object) -> dict:
    try:
        return normalize_trade(item)
    except InvalidActionError as exc:
        return exc.partial


def _best_effort_change(item: object) -> dict:
    try:
        return normalize_watchlist_change(item)
    except InvalidActionError as exc:
        return exc.partial


async def _execute_watchlist_changes(ctx: AppContext, items: list) -> list[dict]:
    results = []
    for index, item in enumerate(items):
        try:
            if index >= MAX_ACTIONS_PER_KIND:
                raise InvalidActionError(
                    f"Too many watchlist changes in one response (max {MAX_ACTIONS_PER_KIND})",
                    _best_effort_change(item),
                )
            change = normalize_watchlist_change(item)
        except InvalidActionError as exc:
            results.append({**exc.partial, "status": "failed", "error": str(exc)})
            continue
        try:
            if change["action"] == "add":
                await services.add_ticker(ctx, change["ticker"])
            else:
                await services.remove_ticker(ctx, change["ticker"])
            results.append({**change, "status": "executed", "error": None})
        except services.ServiceError as exc:
            results.append({**change, "status": "failed", "error": exc.detail})
        except Exception:
            logger.exception("Unexpected error applying watchlist change %s", change)
            results.append({**change, "status": "failed",
                            "error": "Unexpected error updating the watchlist"})
    return results


def _fallback_message(actions: dict) -> str:
    n_ok = sum(1 for a in actions["trades"] + actions["watchlist_changes"]
               if a["status"] == "executed")
    n_all = len(actions["trades"]) + len(actions["watchlist_changes"])
    if not n_all:
        return "I'm not sure how to help with that. Could you rephrase?"
    return f"Processed your request: {n_ok} of {n_all} action(s) succeeded."


async def handle_chat(ctx: AppContext, message: str, settings: Settings | None = None) -> dict:
    """Handle one user chat message and return the §5 ``POST /api/chat`` response.

    Raises ``client.LLMNotConfiguredError`` if there is no API key and mock mode is off
    (nothing is persisted in that case). LLM failures never raise. ``settings`` defaults to
    ``get_settings()`` (the environment); the router passes ``app.state.settings`` if set.
    """
    message = message.strip()
    settings = settings or get_settings()
    if not settings.llm_mock and not settings.llm_configured:
        raise client.LLMNotConfiguredError()

    history = db.list_chat_messages(ctx.db_path, ctx.user_id, limit=HISTORY_LIMIT)
    db.add_chat_message(ctx.db_path, "user", message, user_id=ctx.user_id)

    parsed = await _get_response(ctx, message, history, settings.llm_mock,
                                 settings.openrouter_api_key)

    actions = {
        "trades": await _execute_trades(ctx, parsed.trades),
        "watchlist_changes": await _execute_watchlist_changes(ctx, parsed.watchlist_changes),
    }
    reply = parsed.message or _fallback_message(actions)

    saved = db.add_chat_message(ctx.db_path, "assistant", reply, actions, user_id=ctx.user_id)
    return {
        "id": saved["id"],
        "role": "assistant",
        "created_at": saved["created_at"],
        "message": reply,
        "actions": actions,
    }
