import pytest

POSITION_KEYS = {
    "ticker", "quantity", "avg_cost", "current_price", "market_value", "cost_basis",
    "unrealized_pnl", "unrealized_pnl_pct", "weight", "updated_at",
}  # fmt: skip
PORTFOLIO_KEYS = {
    "cash_balance", "positions_value", "total_value", "total_cost_basis",
    "total_unrealized_pnl", "total_unrealized_pnl_pct", "positions",
}  # fmt: skip
TRADE_KEYS = {"id", "ticker", "side", "quantity", "price", "executed_at"}


def buy(client, ticker="AAPL", quantity=10, side="buy"):
    return client.post(
        "/api/portfolio/trade", json={"ticker": ticker, "quantity": quantity, "side": side}
    )


def test_initial_portfolio(client):
    resp = client.get("/api/portfolio")
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == PORTFOLIO_KEYS
    assert body["cash_balance"] == 10000.0
    assert body["total_value"] == 10000.0
    assert body["positions_value"] == 0.0
    assert body["total_unrealized_pnl_pct"] == 0.0
    assert body["positions"] == []
    assert all(isinstance(body[k], float) for k in PORTFOLIO_KEYS - {"positions"})


def test_buy_then_price_move_matches_contract_example(client, set_price):
    resp = buy(client, "AAPL", 10)
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == {"trade", "portfolio"}
    trade = body["trade"]
    assert set(trade) == TRADE_KEYS
    assert trade["ticker"] == "AAPL"
    assert trade["side"] == "buy"
    assert trade["quantity"] == 10.0
    assert trade["price"] == 190.0

    set_price("AAPL", 190.5)
    p = client.get("/api/portfolio").json()
    assert p["cash_balance"] == 8100.0
    assert p["positions_value"] == 1905.0
    assert p["total_value"] == 10005.0
    assert p["total_cost_basis"] == 1900.0
    assert p["total_unrealized_pnl"] == 5.0
    assert p["total_unrealized_pnl_pct"] == 0.2632
    [pos] = p["positions"]
    assert set(pos) == POSITION_KEYS
    assert pos["current_price"] == 190.5
    assert pos["market_value"] == 1905.0
    assert pos["unrealized_pnl_pct"] == 0.2632
    assert pos["weight"] == 1.0


def test_positions_sorted_by_market_value_with_weights(client):
    buy(client, "AAPL", 1)  # 190
    buy(client, "NVDA", 2)  # 1600
    positions = client.get("/api/portfolio").json()["positions"]
    assert [p["ticker"] for p in positions] == ["NVDA", "AAPL"]
    assert sum(p["weight"] for p in positions) == pytest.approx(1.0, abs=1e-3)


def test_valuation_falls_back_to_avg_cost_without_price(client, ctx):
    buy(client, "AAPL", 10)
    ctx.price_cache.remove("AAPL")
    p = client.get("/api/portfolio").json()
    [pos] = p["positions"]
    assert pos["current_price"] is None
    assert pos["market_value"] == 1900.0
    assert p["total_value"] == 10000.0


def test_trade_ticker_and_side_are_normalized(client):
    resp = buy(client, " aapl ", 1, side=" BUY ")
    assert resp.status_code == 200
    assert resp.json()["trade"]["ticker"] == "AAPL"
    assert resp.json()["trade"]["side"] == "buy"


def test_buy_increases_avg_cost_weighted(client, set_price):
    buy(client, "AAPL", 10)
    set_price("AAPL", 200.0)
    buy(client, "AAPL", 10)
    [pos] = client.get("/api/portfolio").json()["positions"]
    assert pos["quantity"] == 20.0
    assert pos["avg_cost"] == 195.0


def test_sell_keeps_avg_cost_and_sell_to_zero_removes_position(client, set_price):
    buy(client, "AAPL", 10)
    set_price("AAPL", 200.0)
    resp = buy(client, "AAPL", 4, side="sell")
    assert resp.status_code == 200
    [pos] = resp.json()["portfolio"]["positions"]
    assert pos["quantity"] == 6.0
    assert pos["avg_cost"] == 190.0
    resp = buy(client, "AAPL", 6, side="sell")
    assert resp.status_code == 200
    portfolio = resp.json()["portfolio"]
    assert portfolio["positions"] == []
    assert portfolio["cash_balance"] == 10100.0


def test_insufficient_cash(client):
    resp = buy(client, "NVDA", 100)  # $80,000
    assert resp.status_code == 400
    assert resp.json()["detail"].startswith("Insufficient cash")


def test_insufficient_shares(client):
    buy(client, "AAPL", 1)
    resp = buy(client, "AAPL", 2, side="sell")
    assert resp.status_code == 400
    assert resp.json()["detail"].startswith("Insufficient shares")


def test_sell_without_position(client):
    resp = buy(client, "AAPL", 1, side="sell")
    assert resp.status_code == 400
    assert resp.json()["detail"].startswith("Insufficient shares")


def test_no_price_is_409(client):
    resp = buy(client, "PYPL", 1)
    assert resp.status_code == 409
    assert resp.json() == {"detail": "No price available yet for PYPL; try again in a moment"}


@pytest.mark.parametrize(
    "payload",
    [
        {"ticker": "!!bad", "quantity": 1, "side": "buy"},
        {"ticker": "AAPL", "quantity": 1, "side": "hold"},
        {"ticker": "AAPL", "quantity": 0, "side": "buy"},
        {"ticker": "AAPL", "quantity": -1, "side": "buy"},
        {"ticker": "AAPL", "quantity": 0.00001, "side": "buy"},
        {"ticker": "AAPL", "quantity": 1_000_001, "side": "buy"},
    ],
)
def test_trade_validation_errors_are_400(client, payload):
    resp = client.post("/api/portfolio/trade", json=payload)
    assert resp.status_code == 400
    assert isinstance(resp.json()["detail"], str)


@pytest.mark.parametrize(
    "payload",
    [
        {"ticker": "AAPL", "side": "buy"},
        {"ticker": "AAPL", "quantity": "lots", "side": "buy"},
        {},
    ],
)
def test_malformed_trade_body_is_422(client, payload):
    assert client.post("/api/portfolio/trade", json=payload).status_code == 422


def test_trade_records_snapshot_and_tracks_ticker(client, ctx, source, set_price):
    set_price("PYPL", 60.0)
    resp = buy(client, "PYPL", 5)
    assert resp.status_code == 200
    assert "PYPL" in source.get_tickers()  # tracked via positions, not on watchlist
    snaps = client.get("/api/portfolio/history").json()["snapshots"]
    assert len(snaps) == 2  # startup + post-trade
    # Selling out of a non-watchlist ticker stops tracking it
    buy(client, "PYPL", 5, side="sell")
    assert "PYPL" not in source.get_tickers()


def test_history_shape_and_limit(client, ctx):
    from app.services.portfolio import record_portfolio_snapshot

    for _ in range(5):
        record_portfolio_snapshot(ctx)
    snaps = client.get("/api/portfolio/history").json()["snapshots"]
    assert len(snaps) == 6
    assert set(snaps[0]) == {"recorded_at", "total_value"}
    assert [s["recorded_at"] for s in snaps] == sorted(s["recorded_at"] for s in snaps)
    limited = client.get("/api/portfolio/history?limit=2").json()["snapshots"]
    assert limited == snaps[-2:]


@pytest.mark.parametrize("limit", [0, 5001, "x"])
def test_history_limit_out_of_range(client, limit):
    assert client.get(f"/api/portfolio/history?limit={limit}").status_code == 422


def test_untracked_ticker_is_priced_on_demand(client, source):
    """Simulator-like source: an untracked ticker gets a price instantly and trades."""
    source.auto_prices["IBM"] = 150.0
    resp = buy(client, "IBM", 2)
    assert resp.status_code == 200
    assert resp.json()["trade"]["price"] == 150.0
    assert "IBM" in source.get_tickers()  # held now


def test_untracked_ticker_409_then_retry_succeeds(client, source, set_price):
    """Massive-like source: first call 409 but the ticker stays tracked for the retry."""
    resp = buy(client, "IBM", 2)
    assert resp.status_code == 409
    assert "IBM" in source.get_tickers()
    set_price("IBM", 150.0)  # next poll arrives
    assert buy(client, "IBM", 2).status_code == 200


def test_failed_trade_on_untracked_ticker_stops_tracking(client, source):
    source.auto_prices["IBM"] = 150.0
    resp = buy(client, "IBM", 1000)  # $150,000 > cash
    assert resp.status_code == 400
    assert "IBM" not in source.get_tickers()
