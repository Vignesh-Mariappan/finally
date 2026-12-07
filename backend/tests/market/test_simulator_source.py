"""Integration tests for SimulatorDataSource."""

import asyncio

import pytest

from app.market.cache import PriceCache
from app.market.simulator import SimulatorDataSource


@pytest.mark.asyncio
class TestSimulatorDataSource:
    """Integration tests for the SimulatorDataSource."""

    async def test_start_populates_cache(self):
        """Test that start() immediately populates the cache."""
        cache = PriceCache()
        source = SimulatorDataSource(price_cache=cache, update_interval=0.1)
        await source.start(["AAPL", "GOOGL"])

        # Cache should have seed prices immediately (before first loop tick)
        assert cache.get("AAPL") is not None
        assert cache.get("GOOGL") is not None

        await source.stop()

    async def test_prices_update_over_time(self):
        """Test that prices are updated periodically."""
        cache = PriceCache()
        source = SimulatorDataSource(price_cache=cache, update_interval=0.05)
        await source.start(["AAPL"])

        initial_version = cache.version
        await asyncio.sleep(0.3)  # Several update cycles

        # Version should have incremented (prices updated)
        assert cache.version > initial_version

        await source.stop()

    async def test_stop_is_clean(self):
        """Test that stop() is clean and idempotent."""
        cache = PriceCache()
        source = SimulatorDataSource(price_cache=cache, update_interval=0.1)
        await source.start(["AAPL"])
        await source.stop()
        # Double stop should not raise
        await source.stop()

    async def test_add_ticker(self):
        """Test adding a ticker dynamically."""
        cache = PriceCache()
        source = SimulatorDataSource(price_cache=cache, update_interval=0.1)
        await source.start(["AAPL"])

        await source.add_ticker("TSLA")
        assert "TSLA" in source.get_tickers()
        assert cache.get("TSLA") is not None

        await source.stop()

    async def test_remove_ticker(self):
        """Test removing a ticker."""
        cache = PriceCache()
        source = SimulatorDataSource(price_cache=cache, update_interval=0.1)
        await source.start(["AAPL", "TSLA"])

        await source.remove_ticker("TSLA")
        assert "TSLA" not in source.get_tickers()
        assert cache.get("TSLA") is None

        await source.stop()

    async def test_get_tickers(self):
        """Test getting the list of active tickers."""
        cache = PriceCache()
        source = SimulatorDataSource(price_cache=cache, update_interval=0.1)
        await source.start(["AAPL", "GOOGL"])

        tickers = source.get_tickers()
        assert set(tickers) == {"AAPL", "GOOGL"}

        await source.stop()

    async def test_empty_start(self):
        """Test starting with no tickers."""
        cache = PriceCache()
        source = SimulatorDataSource(price_cache=cache, update_interval=0.1)
        await source.start([])

        assert len(cache) == 0
        assert source.get_tickers() == []

        await source.stop()

    async def test_exception_resilience(self):
        """Test that simulator continues running after errors."""
        cache = PriceCache()
        source = SimulatorDataSource(price_cache=cache, update_interval=0.05)

        # Start with a valid ticker
        await source.start(["AAPL"])

        # Wait for some updates
        await asyncio.sleep(0.15)

        # Task should still be running
        assert source._task is not None
        assert not source._task.done()

        await source.stop()

    async def test_custom_update_interval(self):
        """Test using a custom update interval."""
        cache = PriceCache()
        source = SimulatorDataSource(price_cache=cache, update_interval=0.01)
        await source.start(["AAPL"])

        initial_version = cache.version
        await asyncio.sleep(0.05)  # Should get ~5 updates

        # Should have multiple updates with fast interval
        assert cache.version > initial_version + 2

        await source.stop()

    async def test_custom_event_probability(self):
        """Test creating source with custom event probability."""
        cache = PriceCache()
        # Very high event probability for testing
        source = SimulatorDataSource(price_cache=cache, update_interval=0.1, event_probability=1.0)
        await source.start(["AAPL"])

        # Just verify it starts and stops cleanly
        await asyncio.sleep(0.2)
        await source.stop()


@pytest.mark.asyncio
class TestSimulatorDataSourceReviewFixes:
    """Regression tests for review items H3 and M7."""

    async def test_start_normalizes_and_skips_malformed(self):
        cache = PriceCache()
        source = SimulatorDataSource(price_cache=cache, update_interval=10)
        await source.start(["aapl", "AAPL", "bad ticker!"])
        assert source.get_tickers() == ["AAPL"]
        assert set(cache.get_all()) == {"AAPL"}
        await source.stop()

    async def test_add_lowercase_is_same_ticker(self):
        cache = PriceCache()
        source = SimulatorDataSource(price_cache=cache, update_interval=10)
        await source.start(["AAPL"])
        await source.add_ticker("aapl")
        assert source.get_tickers() == ["AAPL"]
        assert len(cache) == 1
        await source.stop()

    async def test_add_malformed_raises(self):
        source = SimulatorDataSource(price_cache=PriceCache(), update_interval=10)
        await source.start([])
        with pytest.raises(ValueError):
            await source.add_ticker("NOT VALID")
        assert source.get_tickers() == []
        await source.stop()

    async def test_add_before_start_is_remembered(self):
        """M7: add_ticker before start() used to be silently dropped."""
        cache = PriceCache()
        source = SimulatorDataSource(price_cache=cache, update_interval=10)
        await source.add_ticker("TSLA")
        assert "TSLA" in source.get_tickers()
        assert len(cache) == 0  # nothing written before start
        await source.start(["AAPL"])
        assert set(cache.get_all()) == {"TSLA", "AAPL"}
        await source.stop()

    async def test_start_twice_raises(self):
        """M7: a second start() used to leak the first task."""
        source = SimulatorDataSource(price_cache=PriceCache(), update_interval=10)
        await source.start(["AAPL"])
        first = source._task
        with pytest.raises(RuntimeError):
            await source.start(["GOOGL"])
        assert source._task is first
        await source.stop()

    async def test_restart_after_stop(self):
        source = SimulatorDataSource(price_cache=PriceCache(), update_interval=10)
        await source.start(["AAPL"])
        await source.stop()
        await source.start(["AAPL"])
        assert source.status()["running"]
        await source.stop()

    async def test_no_writes_after_stop(self):
        cache = PriceCache()
        source = SimulatorDataSource(price_cache=cache, update_interval=0.01)
        await source.start(["AAPL"])
        await source.stop()
        v = cache.version
        await source.add_ticker("TSLA")
        await asyncio.sleep(0.05)
        assert cache.version == v
        assert "TSLA" not in cache

    async def test_cache_prices_rounded_once(self):
        """L1: simulator is full precision; the cache rounds to cents."""
        cache = PriceCache()
        source = SimulatorDataSource(price_cache=cache, update_interval=0.01)
        await source.start(["AAPL"])
        await asyncio.sleep(0.05)
        await source.stop()
        price = cache.get_price("AAPL")
        assert price == round(price, 2)

    async def test_session_open_reference(self):
        cache = PriceCache()
        source = SimulatorDataSource(price_cache=cache, update_interval=0.01, event_probability=0.0)
        await source.start(["AAPL"])
        await asyncio.sleep(0.05)
        await source.stop()
        update = cache.get("AAPL")
        assert update.reference_price == 190.0
        assert update.day_change == round(update.price - 190.0, 4)

    async def test_status(self):
        source = SimulatorDataSource(price_cache=PriceCache(), update_interval=0.01)
        assert source.status()["running"] is False
        await source.start(["AAPL"])
        await asyncio.sleep(0.03)
        status = source.status()
        assert status["source"] == "simulator"
        assert status["running"] and status["healthy"]
        assert status["tickers"] == 1
        assert status["last_update_at"] is not None
        await source.stop()
        assert source.status()["healthy"] is False

    async def test_loop_survives_step_exception(self, monkeypatch):
        cache = PriceCache()
        source = SimulatorDataSource(price_cache=cache, update_interval=0.01)
        await source.start(["AAPL"])
        calls = {"n": 0}
        real_step = source._sim.step

        def flaky():
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("boom")
            return real_step()

        monkeypatch.setattr(source._sim, "step", flaky)
        v = cache.version
        await asyncio.sleep(0.08)
        assert calls["n"] > 1
        assert cache.version > v
        assert not source._task.done()
        await source.stop()
