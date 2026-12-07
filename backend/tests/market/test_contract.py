"""Contract tests run against BOTH MarketDataSource implementations.

Both sources must behave identically for: normalization, duplicate adds,
malformed symbols, removal clearing the cache, idempotent stop, and
``sync_tracked_tickers``.
"""

import json
from unittest.mock import patch

import pytest
from massive import RESTClient

from app.market import MarketDataSource, PriceCache, sync_tracked_tickers
from app.market.massive_client import MassiveDataSource
from app.market.simulator import SimulatorDataSource


class _Resp:
    headers: dict = {}
    status = 200

    def __init__(self, body):
        self.data = json.dumps(body).encode()


class _EchoHttp:
    """Returns a last-trade snapshot of $100 for every requested ticker."""

    def request(self, method, url, fields=None, headers=None, **kwargs):
        tickers = (fields or {}).get("tickers", "").split(",")
        return _Resp(
            {"tickers": [{"ticker": t, "lastTrade": {"p": 100.0, "t": 1}} for t in tickers if t]}
        )


@pytest.fixture(params=["simulator", "massive"])
async def started(request):
    """Yield ``(source, cache, refresh)``: ``refresh`` makes new tickers priced."""
    cache = PriceCache()
    if request.param == "simulator":
        source: MarketDataSource = SimulatorDataSource(price_cache=cache, update_interval=60)

        async def refresh():
            return None

        await source.start(["AAPL", "GOOGL"])
    else:
        source = MassiveDataSource(api_key="k", price_cache=cache, poll_interval=60)
        client = RESTClient(api_key="k", retries=0)
        client.client = _EchoHttp()
        with patch("app.market.massive_client.RESTClient", return_value=client):
            await source.start(["AAPL", "GOOGL"])

        async def refresh():
            await source._poll_once()

    yield source, cache, refresh
    await source.stop()


@pytest.mark.asyncio
class TestSourceContract:
    async def test_start_fills_cache(self, started):
        source, cache, _ = started
        assert set(source.get_tickers()) == {"AAPL", "GOOGL"}
        assert set(cache.get_all()) == {"AAPL", "GOOGL"}

    async def test_normalization_and_duplicates(self, started):
        source, cache, refresh = started
        await source.add_ticker(" tsla ")
        await source.add_ticker("TSLA")
        await source.add_ticker("aapl")
        await refresh()
        assert sorted(source.get_tickers()) == ["AAPL", "GOOGL", "TSLA"]
        assert cache.get_price("tsla") is not None

    async def test_malformed_rejected(self, started):
        source, _, _ = started
        with pytest.raises(ValueError):
            await source.add_ticker("NOT VALID")

    async def test_remove_clears_cache_and_stays_cleared(self, started):
        source, cache, refresh = started
        await source.remove_ticker("googl")
        await refresh()
        assert source.get_tickers() == ["AAPL"]
        assert "GOOGL" not in cache

    async def test_remove_unknown_is_noop(self, started):
        source, cache, _ = started
        await source.remove_ticker("ZZZZ")
        assert len(cache) == 2

    async def test_start_twice_raises(self, started):
        source, _, _ = started
        with pytest.raises(RuntimeError):
            await source.start(["MSFT"])

    async def test_status_shape(self, started):
        source, _, _ = started
        status = source.status()
        assert {"source", "running", "healthy"} <= set(status)
        assert status["running"] is True
        assert status["healthy"] is True

    async def test_stop_idempotent(self, started):
        source, _, _ = started
        await source.stop()
        await source.stop()
        assert source.status()["running"] is False

    async def test_sync_tracked_tickers(self, started):
        """Watchlist ∪ positions: tracked set becomes exactly `wanted`."""
        source, cache, refresh = started
        await sync_tracked_tickers(source, {"aapl", "MSFT", "bad ticker!"})
        await refresh()
        assert sorted(source.get_tickers()) == ["AAPL", "MSFT"]
        assert set(cache.get_all()) == {"AAPL", "MSFT"}

        await sync_tracked_tickers(source, [])
        assert source.get_tickers() == []
        assert len(cache) == 0


def test_base_status_default():
    class Dummy(MarketDataSource):
        async def start(self, tickers): ...
        async def stop(self): ...
        async def add_ticker(self, ticker): ...
        async def remove_ticker(self, ticker): ...
        def get_tickers(self):
            return []

    assert Dummy().status() == {"source": "Dummy", "running": False, "healthy": False}
