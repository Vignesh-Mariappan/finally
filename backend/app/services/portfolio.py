"""Portfolio, trading and watchlist services.

The REST routers and the LLM chat layer both go through these functions; nothing
else writes trades or watchlist rows. Failures raise ``ServiceError`` with the
HTTP status and the user-facing message (rules in TEAM_CONTRACT §4).
"""

from __future__ import annotations

import logging
import math
from typing import Any

from app import db
from app.context import AppContext
from app.db.errors import AlreadyExistsError, NotFoundError, TradeRejectedError
from app.market import sync_tracked_tickers, validate_ticker

logger = logging.getLogger(__name__)

MAX_TRADE_QUANTITY = 1_000_000
MAX_WATCHLIST_SIZE = 50
QUANTITY_DECIMALS = 4
EMPTY_POSITION_EPSILON = 1e-6

_PRICE_FIELDS = (
    "price",
    "previous_price",
    "change",
    "change_percent",
    "direction",
    "reference_price",
    "day_change",
    "day_change_percent",
)


class ServiceError(Exception):
    """A request the service refused. ``detail`` is safe to show to the user."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


# --- Validation -------------------------------------------------------------


def _clean_ticker(ticker: Any) -> str:
    try:
        return validate_ticker(ticker)
    except ValueError as exc:
        raise ServiceError(400, str(exc)) from None


def _clean_side(side: Any) -> str:
    cleaned = side.strip().lower() if isinstance(side, str) else None
    if cleaned not in ("buy", "sell"):
        raise ServiceError(400, f"Side must be 'buy' or 'sell', got {side!r}")
    return cleaned


def _clean_quantity(quantity: Any) -> float:
    if isinstance(quantity, bool):
        raise ServiceError(400, "Quantity must be a number")
    try:
        value = float(quantity)
    except (TypeError, ValueError):
        raise ServiceError(400, f"Quantity must be a number, got {quantity!r}") from None
    if not math.isfinite(value) or value <= 0:
        raise ServiceError(400, "Quantity must be a positive number")
    value = round(value, QUANTITY_DECIMALS)
    if value <= 0:
        raise ServiceError(400, "Quantity is too small (minimum 0.0001)")
    if value > MAX_TRADE_QUANTITY:
        raise ServiceError(400, f"Quantity exceeds the maximum of {MAX_TRADE_QUANTITY:,}")
    return value


# --- Tracking ---------------------------------------------------------------


def tracked_tickers(ctx: AppContext) -> set[str]:
    """Watchlist ∪ held positions — the set the market source must price."""
    watch = {row["ticker"] for row in db.list_watchlist(ctx.db_path, ctx.user_id)}
    held = {row["ticker"] for row in db.list_positions(ctx.db_path, ctx.user_id)}
    return watch | held


async def sync_tracking(ctx: AppContext) -> None:
    """Make the market source track watchlist ∪ held. Never raises."""
    try:
        await sync_tracked_tickers(ctx.market_source, tracked_tickers(ctx))
    except Exception:
        logger.exception("Failed to sync tracked tickers")


# --- Portfolio --------------------------------------------------------------


def get_portfolio(ctx: AppContext) -> dict:
    """Cash, positions valued at live prices (avg-cost fallback), totals and P&L."""
    cash = db.get_cash(ctx.db_path, ctx.user_id)
    positions = []
    for row in db.list_positions(ctx.db_path, ctx.user_id):
        quantity = float(row["quantity"])
        avg_cost = float(row["avg_cost"])
        current_price = ctx.price_cache.get_price(row["ticker"])
        mark = current_price if current_price is not None else avg_cost
        market_value = quantity * mark
        cost_basis = quantity * avg_cost
        pnl = market_value - cost_basis
        positions.append(
            {
                "ticker": row["ticker"],
                "quantity": quantity,
                "avg_cost": round(avg_cost, 4),
                "current_price": current_price,
                "market_value": market_value,
                "cost_basis": cost_basis,
                "unrealized_pnl": pnl,
                "unrealized_pnl_pct": _pct(pnl, cost_basis),
                "updated_at": row["updated_at"],
            }
        )

    positions_value = sum((p["market_value"] for p in positions), 0.0)
    total_cost_basis = sum((p["cost_basis"] for p in positions), 0.0)
    total_pnl = positions_value - total_cost_basis
    positions.sort(key=lambda p: p["market_value"], reverse=True)
    for p in positions:
        p["weight"] = round(p["market_value"] / positions_value, 4) if positions_value else 0.0
        for key in ("market_value", "cost_basis", "unrealized_pnl"):
            p[key] = round(p[key], 2)

    return {
        "cash_balance": round(cash, 2),
        "positions_value": round(positions_value, 2),
        "total_value": round(cash + positions_value, 2),
        "total_cost_basis": round(total_cost_basis, 2),
        "total_unrealized_pnl": round(total_pnl, 2),
        "total_unrealized_pnl_pct": _pct(total_pnl, total_cost_basis),
        "positions": [_order_position(p) for p in positions],
    }


def _pct(value: float, base: float) -> float:
    return round(value / base * 100, 4) if base else 0.0


def _order_position(p: dict) -> dict:
    keys = (
        "ticker", "quantity", "avg_cost", "current_price", "market_value", "cost_basis",
        "unrealized_pnl", "unrealized_pnl_pct", "weight", "updated_at",
    )  # fmt: skip
    return {k: p[k] for k in keys}


def record_portfolio_snapshot(ctx: AppContext) -> dict:
    """Store the current total portfolio value; returns the snapshot row."""
    total = get_portfolio(ctx)["total_value"]
    return db.record_snapshot(ctx.db_path, total, ctx.user_id)


def get_portfolio_history(ctx: AppContext, limit: int = 1000) -> list[dict]:
    """Snapshots oldest → newest as ``{recorded_at, total_value}``."""
    return [
        {"recorded_at": s["recorded_at"], "total_value": s["total_value"]}
        for s in db.list_snapshots(ctx.db_path, ctx.user_id, limit=limit)
    ]


# --- Trading ----------------------------------------------------------------


async def execute_trade(ctx: AppContext, ticker: Any, side: Any, quantity: Any) -> dict:
    """Validate and execute a market order at the cached price.

    Returns ``{"trade": {...}, "portfolio": <get_portfolio shape>}``.
    Raises ``ServiceError`` 400 (validation, insufficient cash/shares) or 409 (no price).
    """
    ticker = _clean_ticker(ticker)
    side = _clean_side(side)
    quantity = _clean_quantity(quantity)

    price = ctx.price_cache.get_price(ticker)
    started_tracking = False
    if price is None and ticker not in ctx.market_source.get_tickers():
        # Untracked ticker (neither watchlist nor held): start pricing it so the
        # trade can go through now (simulator seeds instantly) or on a retry
        # (Massive prices it on the next poll). The next sync drops it if unused.
        try:
            await ctx.market_source.add_ticker(ticker)
            started_tracking = True
        except Exception:
            logger.exception("Failed to start tracking %s", ticker)
        price = ctx.price_cache.get_price(ticker)
    if price is None:
        raise ServiceError(409, f"No price available yet for {ticker}; try again in a moment")

    try:
        trade = db.apply_trade(ctx.db_path, ticker, side, quantity, price, ctx.user_id)
    except TradeRejectedError as exc:
        if started_tracking:
            await sync_tracking(ctx)  # trade failed: stop pricing the ad-hoc ticker
        raise ServiceError(400, str(exc)) from None

    await sync_tracking(ctx)
    try:
        record_portfolio_snapshot(ctx)
    except Exception:
        logger.exception("Failed to record post-trade snapshot")
    return {"trade": trade, "portfolio": get_portfolio(ctx)}


# --- Watchlist --------------------------------------------------------------


def _watchlist_item(ctx: AppContext, row: dict) -> dict:
    item = {"ticker": row["ticker"], "added_at": row["added_at"]}
    update = ctx.price_cache.get(row["ticker"])
    data = update.to_dict() if update is not None else {}
    for key in _PRICE_FIELDS:
        item[key] = data.get(key)
    return item


def get_watchlist(ctx: AppContext) -> list[dict]:
    """Watchlist rows in watchlist order, with live price fields (``None`` if unpriced)."""
    return [_watchlist_item(ctx, row) for row in db.list_watchlist(ctx.db_path, ctx.user_id)]


async def add_ticker(ctx: AppContext, ticker: Any) -> dict:
    """Add a ticker to the watchlist and start pricing it. Returns the watchlist item."""
    ticker = _clean_ticker(ticker)
    current = db.list_watchlist(ctx.db_path, ctx.user_id)
    if any(row["ticker"] == ticker for row in current):
        raise ServiceError(409, f"{ticker} is already in the watchlist")
    if len(current) >= MAX_WATCHLIST_SIZE:
        raise ServiceError(400, f"Watchlist is full (max {MAX_WATCHLIST_SIZE} tickers)")
    try:
        row = db.add_watchlist(ctx.db_path, ticker, ctx.user_id)
    except AlreadyExistsError:
        raise ServiceError(409, f"{ticker} is already in the watchlist") from None
    await sync_tracking(ctx)
    return _watchlist_item(ctx, row)


async def remove_ticker(ctx: AppContext, ticker: Any) -> None:
    """Remove a ticker from the watchlist. A held position keeps being priced."""
    ticker = _clean_ticker(ticker)
    try:
        db.remove_watchlist(ctx.db_path, ticker, ctx.user_id)
    except NotFoundError:
        raise ServiceError(404, f"{ticker} is not in the watchlist") from None
    await sync_tracking(ctx)
