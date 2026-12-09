from app.services.portfolio import MAX_WATCHLIST_SIZE

ITEM_KEYS = {
    "ticker", "added_at", "price", "previous_price", "change", "change_percent",
    "direction", "reference_price", "day_change", "day_change_percent",
}  # fmt: skip
DEFAULT_ORDER = ["AAPL", "GOOGL", "MSFT", "AMZN", "TSLA", "NVDA", "META", "JPM", "V", "NFLX"]


def test_get_watchlist_shape_and_order(client, set_price):
    set_price("AAPL", 190.5)  # previous 190.0, reference 190.0
    resp = client.get("/api/watchlist")
    assert resp.status_code == 200
    tickers = resp.json()["tickers"]
    assert [t["ticker"] for t in tickers] == DEFAULT_ORDER
    aapl = tickers[0]
    assert set(aapl) == ITEM_KEYS
    assert aapl["price"] == 190.5
    assert aapl["previous_price"] == 190.0
    assert aapl["direction"] == "up"
    assert aapl["reference_price"] == 190.0
    assert aapl["day_change_percent"] == 0.2632


def test_unpriced_ticker_has_null_fields(client, ctx):
    ctx.price_cache.remove("AAPL")
    aapl = client.get("/api/watchlist").json()["tickers"][0]
    assert set(aapl) == ITEM_KEYS
    assert all(aapl[k] is None for k in ITEM_KEYS - {"ticker", "added_at"})


def test_add_ticker(client, source):
    resp = client.post("/api/watchlist", json={"ticker": " pypl "})
    assert resp.status_code == 201
    item = resp.json()
    assert set(item) == ITEM_KEYS
    assert item["ticker"] == "PYPL"
    assert item["price"] is None  # fake source does not price it
    assert "PYPL" in source.get_tickers()
    tickers = [t["ticker"] for t in client.get("/api/watchlist").json()["tickers"]]
    assert tickers[-1] == "PYPL"


def test_add_duplicate_is_409(client):
    resp = client.post("/api/watchlist", json={"ticker": "aapl"})
    assert resp.status_code == 409
    assert resp.json() == {"detail": "AAPL is already in the watchlist"}


def test_add_invalid_is_400(client):
    resp = client.post("/api/watchlist", json={"ticker": "not a ticker"})
    assert resp.status_code == 400


def test_add_malformed_body_is_422(client):
    assert client.post("/api/watchlist", json={}).status_code == 422


def test_watchlist_full_is_400(client):
    for i in range(MAX_WATCHLIST_SIZE - len(DEFAULT_ORDER)):
        assert client.post("/api/watchlist", json={"ticker": f"T{i:02d}"}).status_code == 201
    resp = client.post("/api/watchlist", json={"ticker": "PYPL"})
    assert resp.status_code == 400
    assert "full" in resp.json()["detail"]


def test_remove_ticker(client, source, ctx):
    resp = client.delete("/api/watchlist/tsla")
    assert resp.status_code == 204
    assert resp.content == b""
    tickers = [t["ticker"] for t in client.get("/api/watchlist").json()["tickers"]]
    assert "TSLA" not in tickers
    assert "TSLA" not in source.get_tickers()
    assert ctx.price_cache.get_price("TSLA") is None


def test_remove_missing_is_404(client):
    resp = client.delete("/api/watchlist/PYPL")
    assert resp.status_code == 404
    assert resp.json() == {"detail": "PYPL is not in the watchlist"}


def test_held_position_stays_tracked_after_removal(client, source, ctx):
    assert client.post(
        "/api/portfolio/trade", json={"ticker": "AAPL", "quantity": 1, "side": "buy"}
    ).status_code == 200
    assert client.delete("/api/watchlist/AAPL").status_code == 204
    assert "AAPL" in source.get_tickers()
    assert ctx.price_cache.get_price("AAPL") == 190.0
    [pos] = client.get("/api/portfolio").json()["positions"]
    assert pos["current_price"] == 190.0
