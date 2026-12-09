"""Repository functions for FinAlly (TEAM_CONTRACT §3 / §4).

All functions are synchronous and open one short-lived connection each. Tickers are
normalized with ``strip().upper()``; full validation is the service layer's job.
"""

from __future__ import annotations

import json
import math
import sqlite3
from typing import Any

from .connection import DEFAULT_USER_ID, connect, new_id, transaction, utc_now
from .errors import (
    AlreadyExistsError,
    InsufficientCashError,
    InsufficientSharesError,
    NotFoundError,
)

CASH_EPSILON = 1e-9
SHARES_EPSILON = 1e-9
DUST_QUANTITY = 1e-6
QUANTITY_DECIMALS = 4


def _norm(ticker: str) -> str:
    return ticker.strip().upper()


def _fmt_qty(qty: float) -> str:
    """10.0 -> '10', 2.5 -> '2.5', 0.1234 -> '0.1234'."""
    text = f"{qty:,.{QUANTITY_DECIMALS}f}".rstrip("0").rstrip(".")
    return text if text not in ("", "-0") else "0"


def _fetch_cash(conn: sqlite3.Connection, user_id: str) -> float:
    row = conn.execute(
        "SELECT cash_balance FROM users_profile WHERE id = ?", (user_id,)
    ).fetchone()
    if row is None:
        raise NotFoundError(f"User profile '{user_id}' not found")
    return float(row["cash_balance"])


# --------------------------------------------------------------------------- profile


def get_cash(db_path: str, user_id: str = DEFAULT_USER_ID) -> float:
    with connect(db_path) as conn:
        return _fetch_cash(conn, user_id)


# --------------------------------------------------------------------------- watchlist


def list_watchlist(db_path: str, user_id: str = DEFAULT_USER_ID) -> list[dict]:
    """[{ticker, added_at}] ordered by added_at, then insertion order."""
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT ticker, added_at FROM watchlist WHERE user_id = ? "
            "ORDER BY added_at, rowid",
            (user_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def add_watchlist(db_path: str, ticker: str, user_id: str = DEFAULT_USER_ID) -> dict:
    """Add a ticker; returns {ticker, added_at}. Raises AlreadyExistsError on duplicates."""
    ticker = _norm(ticker)
    added_at = utc_now()
    try:
        with connect(db_path) as conn:
            conn.execute(
                "INSERT INTO watchlist (id, user_id, ticker, added_at) VALUES (?, ?, ?, ?)",
                (new_id(), user_id, ticker, added_at),
            )
    except sqlite3.IntegrityError as exc:
        raise AlreadyExistsError(f"{ticker} is already in the watchlist") from exc
    return {"ticker": ticker, "added_at": added_at}


def remove_watchlist(db_path: str, ticker: str, user_id: str = DEFAULT_USER_ID) -> None:
    """Remove a ticker. Raises NotFoundError if it is not on the watchlist."""
    ticker = _norm(ticker)
    with connect(db_path) as conn:
        cur = conn.execute(
            "DELETE FROM watchlist WHERE user_id = ? AND ticker = ?", (user_id, ticker)
        )
    if cur.rowcount == 0:
        raise NotFoundError(f"{ticker} is not in the watchlist")


# --------------------------------------------------------------------------- positions


_POSITION_COLS = "ticker, quantity, avg_cost, updated_at"


def list_positions(db_path: str, user_id: str = DEFAULT_USER_ID) -> list[dict]:
    """[{ticker, quantity, avg_cost, updated_at}] ordered by ticker."""
    with connect(db_path) as conn:
        rows = conn.execute(
            f"SELECT {_POSITION_COLS} FROM positions WHERE user_id = ? ORDER BY ticker",
            (user_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def get_position(
    db_path: str, ticker: str, user_id: str = DEFAULT_USER_ID
) -> dict | None:
    with connect(db_path) as conn:
        row = conn.execute(
            f"SELECT {_POSITION_COLS} FROM positions WHERE user_id = ? AND ticker = ?",
            (user_id, _norm(ticker)),
        ).fetchone()
    return dict(row) if row else None


# --------------------------------------------------------------------------- trades


def apply_trade(
    db_path: str,
    ticker: str,
    side: str,
    quantity: float,
    price: float,
    user_id: str = DEFAULT_USER_ID,
) -> dict:
    """Execute a market order atomically (one BEGIN IMMEDIATE transaction).

    Updates cash, upserts/deletes the position, and appends the trade row. Returns the
    trade ``{id, ticker, side, quantity, price, executed_at}``.

    Raises:
        InsufficientCashError / InsufficientSharesError: rule violation; nothing changed.
        NotFoundError: the user profile does not exist.
        ValueError: malformed input (bad side, non-finite or non-positive quantity/price,
            or a quantity that rounds to 0). Services validate before calling, so this
            indicates a programming error.
    """
    ticker = _norm(ticker)
    side = side.strip().lower()
    if side not in ("buy", "sell"):
        raise ValueError(f"side must be 'buy' or 'sell', got {side!r}")
    quantity = float(quantity)
    price = float(price)
    if not math.isfinite(quantity) or not math.isfinite(price):
        raise ValueError("quantity and price must be finite numbers")
    if price <= 0:
        raise ValueError("price must be positive")
    quantity = round(quantity, QUANTITY_DECIMALS)
    if quantity <= 0:
        raise ValueError("quantity must be positive (after rounding to 4 decimals)")

    now = utc_now()
    trade = {
        "id": new_id(),
        "ticker": ticker,
        "side": side,
        "quantity": quantity,
        "price": price,
        "executed_at": now,
    }

    with transaction(db_path) as conn:
        cash = _fetch_cash(conn, user_id)
        pos = conn.execute(
            "SELECT quantity, avg_cost FROM positions WHERE user_id = ? AND ticker = ?",
            (user_id, ticker),
        ).fetchone()
        held = float(pos["quantity"]) if pos else 0.0
        notional = quantity * price

        if side == "buy":
            if notional > cash + CASH_EPSILON:
                raise InsufficientCashError(
                    f"Insufficient cash: need ${notional:,.2f}, have ${cash:,.2f}"
                )
            new_cash = max(cash - notional, 0.0)
            new_qty = held + quantity
            if pos:
                avg = (held * float(pos["avg_cost"]) + quantity * price) / new_qty
                conn.execute(
                    "UPDATE positions SET quantity = ?, avg_cost = ?, updated_at = ? "
                    "WHERE user_id = ? AND ticker = ?",
                    (new_qty, avg, now, user_id, ticker),
                )
            else:
                conn.execute(
                    "INSERT INTO positions (id, user_id, ticker, quantity, avg_cost, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (new_id(), user_id, ticker, quantity, price, now),
                )
        else:
            if quantity > held + SHARES_EPSILON:
                raise InsufficientSharesError(
                    f"Insufficient shares: have {_fmt_qty(held)} {ticker}"
                )
            new_cash = cash + notional
            remaining = held - quantity
            if remaining < DUST_QUANTITY:
                conn.execute(
                    "DELETE FROM positions WHERE user_id = ? AND ticker = ?", (user_id, ticker)
                )
            else:
                conn.execute(
                    "UPDATE positions SET quantity = ?, updated_at = ? "
                    "WHERE user_id = ? AND ticker = ?",
                    (round(remaining, 10), now, user_id, ticker),
                )

        conn.execute(
            "UPDATE users_profile SET cash_balance = ? WHERE id = ?", (new_cash, user_id)
        )
        conn.execute(
            "INSERT INTO trades (id, user_id, ticker, side, quantity, price, executed_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (trade["id"], user_id, ticker, side, quantity, price, now),
        )
    return trade


def list_trades(
    db_path: str, user_id: str = DEFAULT_USER_ID, limit: int = 100
) -> list[dict]:
    """Most recent `limit` trades, newest first: [{id, ticker, side, quantity, price, executed_at}]."""
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT id, ticker, side, quantity, price, executed_at FROM trades "
            "WHERE user_id = ? ORDER BY executed_at DESC, rowid DESC LIMIT ?",
            (user_id, max(int(limit), 0)),
        ).fetchall()
    return [dict(r) for r in rows]


# --------------------------------------------------------------------------- snapshots


def record_snapshot(
    db_path: str, total_value: float, user_id: str = DEFAULT_USER_ID
) -> dict:
    """Insert a snapshot; returns {id, total_value, recorded_at}."""
    snap = {"id": new_id(), "total_value": float(total_value), "recorded_at": utc_now()}
    with connect(db_path) as conn:
        conn.execute(
            "INSERT INTO portfolio_snapshots (id, user_id, total_value, recorded_at) "
            "VALUES (?, ?, ?, ?)",
            (snap["id"], user_id, snap["total_value"], snap["recorded_at"]),
        )
    return snap


def list_snapshots(
    db_path: str, user_id: str = DEFAULT_USER_ID, limit: int = 1000
) -> list[dict]:
    """The most recent `limit` snapshots, oldest -> newest: [{id, total_value, recorded_at}]."""
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT id, total_value, recorded_at FROM portfolio_snapshots "
            "WHERE user_id = ? ORDER BY recorded_at DESC, rowid DESC LIMIT ?",
            (user_id, max(int(limit), 0)),
        ).fetchall()
    return [dict(r) for r in reversed(rows)]


# --------------------------------------------------------------------------- chat


def _chat_row(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["actions"] = json.loads(d["actions"]) if d["actions"] is not None else None
    return d


def add_chat_message(
    db_path: str,
    role: str,
    content: str,
    actions: dict[str, Any] | None = None,
    user_id: str = DEFAULT_USER_ID,
) -> dict:
    """Insert a chat message; returns {id, role, content, actions, created_at}.

    ``role`` must be "user" or "assistant" (ValueError otherwise). ``actions`` is stored as
    JSON and returned decoded (None stays None).
    """
    if role not in ("user", "assistant"):
        raise ValueError(f"role must be 'user' or 'assistant', got {role!r}")
    msg = {
        "id": new_id(),
        "role": role,
        "content": content,
        "actions": actions,
        "created_at": utc_now(),
    }
    encoded = json.dumps(actions) if actions is not None else None
    with connect(db_path) as conn:
        conn.execute(
            "INSERT INTO chat_messages (id, user_id, role, content, actions, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (msg["id"], user_id, role, content, encoded, msg["created_at"]),
        )
    return msg


def list_chat_messages(
    db_path: str, user_id: str = DEFAULT_USER_ID, limit: int = 20
) -> list[dict]:
    """The most recent `limit` messages, oldest -> newest, with `actions` decoded."""
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT id, role, content, actions, created_at FROM chat_messages "
            "WHERE user_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (user_id, max(int(limit), 0)),
        ).fetchall()
    return [_chat_row(r) for r in reversed(rows)]
