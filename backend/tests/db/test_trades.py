import math

import pytest

from app.db import (
    InsufficientCashError,
    InsufficientSharesError,
    NotFoundError,
    TradeRejectedError,
    apply_trade,
    connect,
    get_cash,
    get_position,
    list_positions,
    list_trades,
)


def snapshot_state(db):
    return get_cash(db), list_positions(db), list_trades(db)


def test_buy_opens_position(db):
    trade = apply_trade(db, "AAPL", "buy", 10, 190.0)
    assert set(trade) == {"id", "ticker", "side", "quantity", "price", "executed_at"}
    assert trade["ticker"] == "AAPL" and trade["side"] == "buy"
    assert trade["quantity"] == 10.0 and trade["price"] == 190.0
    assert get_cash(db) == pytest.approx(8100.0)
    pos = get_position(db, "AAPL")
    assert pos["quantity"] == 10.0 and pos["avg_cost"] == 190.0
    assert set(pos) == {"ticker", "quantity", "avg_cost", "updated_at"}


def test_buy_adds_with_weighted_average_cost(db):
    apply_trade(db, "AAPL", "buy", 10, 100.0)
    apply_trade(db, "AAPL", "buy", 30, 200.0)
    pos = get_position(db, "AAPL")
    assert pos["quantity"] == pytest.approx(40.0)
    assert pos["avg_cost"] == pytest.approx((10 * 100 + 30 * 200) / 40)  # 175
    assert get_cash(db) == pytest.approx(10000 - 1000 - 6000)
    assert len(list_positions(db)) == 1


def test_partial_sell_keeps_avg_cost(db):
    apply_trade(db, "AAPL", "buy", 10, 100.0)
    apply_trade(db, "AAPL", "buy", 10, 200.0)
    apply_trade(db, "AAPL", "sell", 5, 300.0)
    pos = get_position(db, "AAPL")
    assert pos["quantity"] == pytest.approx(15.0)
    assert pos["avg_cost"] == pytest.approx(150.0)
    assert get_cash(db) == pytest.approx(10000 - 3000 + 1500)


def test_full_sell_deletes_position(db):
    apply_trade(db, "AAPL", "buy", 10, 100.0)
    apply_trade(db, "AAPL", "sell", 10, 110.0)
    assert get_position(db, "AAPL") is None
    assert list_positions(db) == []
    assert get_cash(db) == pytest.approx(10100.0)


def test_fractional_full_sell_deletes_position_despite_float_noise(db):
    apply_trade(db, "AAPL", "buy", 0.1, 100.0)
    apply_trade(db, "AAPL", "buy", 0.2, 100.0)  # 0.1 + 0.2 = 0.30000000000000004
    apply_trade(db, "AAPL", "sell", 0.3, 100.0)
    assert get_position(db, "AAPL") is None


def test_sell_at_a_loss(db):
    apply_trade(db, "TSLA", "buy", 20, 250.0)
    apply_trade(db, "TSLA", "sell", 5, 200.0)
    pos = get_position(db, "TSLA")
    assert pos["quantity"] == pytest.approx(15.0)
    assert pos["avg_cost"] == pytest.approx(250.0)
    assert get_cash(db) == pytest.approx(10000 - 5000 + 1000)


def test_insufficient_cash_leaves_state_unchanged(db):
    apply_trade(db, "AAPL", "buy", 10, 100.0)
    before = snapshot_state(db)
    with pytest.raises(InsufficientCashError) as exc:
        apply_trade(db, "NVDA", "buy", 100, 1000.0)
    assert isinstance(exc.value, TradeRejectedError)
    assert str(exc.value) == "Insufficient cash: need $100,000.00, have $9,000.00"
    assert snapshot_state(db) == before


def test_insufficient_shares_leaves_state_unchanged(db):
    apply_trade(db, "AAPL", "buy", 2.5, 100.0)
    before = snapshot_state(db)
    with pytest.raises(InsufficientSharesError) as exc:
        apply_trade(db, "AAPL", "sell", 3, 100.0)
    assert isinstance(exc.value, TradeRejectedError)
    assert str(exc.value) == "Insufficient shares: have 2.5 AAPL"
    assert snapshot_state(db) == before


def test_sell_with_no_position(db):
    with pytest.raises(InsufficientSharesError, match="have 0 MSFT"):
        apply_trade(db, "MSFT", "sell", 1, 100.0)
    assert list_trades(db) == []


def test_buy_exactly_all_cash(db):
    apply_trade(db, "AAPL", "buy", 100, 100.0)
    assert get_cash(db) == 0.0


def test_cash_epsilon_allows_float_rounding(db):
    # Spend down to a cash amount, then buy for a cost that exceeds it by < 1e-9.
    with connect(db) as conn:
        conn.execute("UPDATE users_profile SET cash_balance = ?", (99.99999999995,))
    apply_trade(db, "AAPL", "buy", 1, 100.0)
    assert get_cash(db) == 0.0  # clamped, never negative


def test_cash_just_over_epsilon_rejected(db):
    with connect(db) as conn:
        conn.execute("UPDATE users_profile SET cash_balance = 99.999")
    with pytest.raises(InsufficientCashError):
        apply_trade(db, "AAPL", "buy", 1, 100.0)


def test_quantity_rounded_to_4_decimals(db):
    trade = apply_trade(db, "AAPL", "buy", 1.23456789, 100.0)
    assert trade["quantity"] == 1.2346
    assert get_position(db, "AAPL")["quantity"] == 1.2346
    assert list_trades(db)[0]["quantity"] == 1.2346
    assert get_cash(db) == pytest.approx(10000 - 123.46)


@pytest.mark.parametrize(
    ("side", "qty", "price"),
    [
        ("hold", 1, 100.0),
        ("buy", 0, 100.0),
        ("buy", -1, 100.0),
        ("buy", 0.00004, 100.0),  # rounds to 0
        ("buy", math.nan, 100.0),
        ("buy", math.inf, 100.0),
        ("buy", 1, 0.0),
        ("buy", 1, math.nan),
    ],
)
def test_invalid_input_raises_value_error(db, side, qty, price):
    with pytest.raises(ValueError):
        apply_trade(db, "AAPL", side, qty, price)
    assert list_trades(db) == []
    assert get_cash(db) == 10000.0


def test_side_and_ticker_normalized(db):
    trade = apply_trade(db, " aapl ", " BUY ", 1, 100.0)
    assert trade["ticker"] == "AAPL" and trade["side"] == "buy"
    apply_trade(db, "Aapl", "Sell", 1, 100.0)
    assert get_position(db, "AAPL") is None


def test_unknown_user_raises_not_found(db):
    with pytest.raises(NotFoundError):
        apply_trade(db, "AAPL", "buy", 1, 100.0, user_id="ghost")
    with pytest.raises(NotFoundError):
        get_cash(db, user_id="ghost")


def test_trade_not_on_watchlist_is_allowed(db):
    apply_trade(db, "PYPL", "buy", 1, 60.0)
    assert get_position(db, "PYPL")["quantity"] == 1.0


def test_list_trades_newest_first_and_limit(db):
    for i in range(5):
        apply_trade(db, "AAPL", "buy", 1, 100.0 + i)
    trades = list_trades(db)
    assert [t["price"] for t in trades] == [104.0, 103.0, 102.0, 101.0, 100.0]
    assert [t["price"] for t in list_trades(db, limit=2)] == [104.0, 103.0]
    assert set(trades[0]) == {"id", "ticker", "side", "quantity", "price", "executed_at"}


def test_list_positions_ordered_by_ticker(db):
    apply_trade(db, "MSFT", "buy", 1, 100.0)
    apply_trade(db, "AAPL", "buy", 1, 100.0)
    assert [p["ticker"] for p in list_positions(db)] == ["AAPL", "MSFT"]
