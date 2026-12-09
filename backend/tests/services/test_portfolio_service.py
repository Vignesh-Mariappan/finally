import math

import pytest

from app import db
from app.services import portfolio as svc
from app.services.portfolio import ServiceError


async def test_execute_trade_returns_trade_and_portfolio(service_ctx):
    result = await svc.execute_trade(service_ctx, "aapl", "Buy", "2.5")
    assert result["trade"]["ticker"] == "AAPL"
    assert result["trade"]["quantity"] == 2.5
    assert result["portfolio"]["cash_balance"] == 10000.0 - 2.5 * 190.0


async def test_quantity_rounded_to_4_decimals(service_ctx):
    result = await svc.execute_trade(service_ctx, "AAPL", "buy", 1.123456)
    assert result["trade"]["quantity"] == 1.1235


@pytest.mark.parametrize(
    ("ticker", "side", "qty", "status"),
    [
        ("123", "buy", 1, 400),
        (None, "buy", 1, 400),
        ("AAPL", None, 1, 400),
        ("AAPL", "short", 1, 400),
        ("AAPL", "buy", math.nan, 400),
        ("AAPL", "buy", math.inf, 400),
        ("AAPL", "buy", True, 400),
        ("AAPL", "buy", "abc", 400),
        ("AAPL", "buy", 0.00004, 400),
        ("AAPL", "buy", 2_000_000, 400),
        ("ZZZZ", "buy", 1, 409),
    ],
)
async def test_trade_errors(service_ctx, ticker, side, qty, status):
    with pytest.raises(ServiceError) as info:
        await svc.execute_trade(service_ctx, ticker, side, qty)
    assert info.value.status_code == status
    assert info.value.detail == str(info.value)


async def test_buy_exact_cash_allowed(service_ctx):
    service_ctx.price_cache.update("AAPL", 1000.0)
    result = await svc.execute_trade(service_ctx, "AAPL", "buy", 10)
    assert result["portfolio"]["cash_balance"] == 0.0


async def test_insufficient_cash_message(service_ctx):
    with pytest.raises(ServiceError) as info:
        await svc.execute_trade(service_ctx, "NVDA", "buy", 13)
    assert info.value.status_code == 400
    assert info.value.detail.startswith("Insufficient cash")


async def test_trade_records_snapshot(service_ctx):
    await svc.execute_trade(service_ctx, "AAPL", "buy", 1)
    snaps = db.list_snapshots(service_ctx.db_path)
    assert len(snaps) == 1
    assert snaps[0]["total_value"] == 10000.0


async def test_sell_all_untracks_non_watchlist_ticker(service_ctx):
    service_ctx.price_cache.update("PYPL", 50.0)
    await svc.execute_trade(service_ctx, "PYPL", "buy", 3)
    assert "PYPL" in service_ctx.market_source.get_tickers()
    result = await svc.execute_trade(service_ctx, "PYPL", "sell", 3)
    assert result["portfolio"]["positions"] == []
    assert "PYPL" not in service_ctx.market_source.get_tickers()


async def test_add_and_remove_ticker(service_ctx):
    item = await svc.add_ticker(service_ctx, "pypl")
    assert item["ticker"] == "PYPL"
    assert "PYPL" in service_ctx.market_source.get_tickers()
    with pytest.raises(ServiceError) as info:
        await svc.add_ticker(service_ctx, "PYPL")
    assert info.value.status_code == 409
    await svc.remove_ticker(service_ctx, "PYPL")
    assert "PYPL" not in service_ctx.market_source.get_tickers()
    with pytest.raises(ServiceError) as info:
        await svc.remove_ticker(service_ctx, "PYPL")
    assert info.value.status_code == 404


async def test_remove_invalid_ticker_is_400(service_ctx):
    with pytest.raises(ServiceError) as info:
        await svc.remove_ticker(service_ctx, "bad ticker!")
    assert info.value.status_code == 400


async def test_sync_failure_does_not_fail_trade(service_ctx, monkeypatch):
    async def boom(*args, **kwargs):
        raise RuntimeError("source down")

    monkeypatch.setattr(svc, "sync_tracked_tickers", boom)
    result = await svc.execute_trade(service_ctx, "AAPL", "buy", 1)
    assert result["trade"]["ticker"] == "AAPL"


def test_get_watchlist_and_snapshot_sync(service_ctx):
    items = svc.get_watchlist(service_ctx)
    assert len(items) == 10
    assert items[0]["price"] == 190.0
    snap = svc.record_portfolio_snapshot(service_ctx)
    assert snap["total_value"] == 10000.0
    assert svc.get_portfolio_history(service_ctx) == [
        {"recorded_at": snap["recorded_at"], "total_value": 10000.0}
    ]
