"""Tests for PriceCache."""

import pytest

from app.market.cache import PriceCache


class TestPriceCache:
    """Unit tests for the PriceCache."""

    def test_update_and_get(self):
        """Test updating and getting a price."""
        cache = PriceCache()
        update = cache.update("AAPL", 190.50)
        assert update.ticker == "AAPL"
        assert update.price == 190.50
        assert cache.get("AAPL") == update

    def test_first_update_is_flat(self):
        """Test that the first update has flat direction."""
        cache = PriceCache()
        update = cache.update("AAPL", 190.50)
        assert update.direction == "flat"
        assert update.previous_price == 190.50

    def test_direction_up(self):
        """Test price update with upward direction."""
        cache = PriceCache()
        cache.update("AAPL", 190.00)
        update = cache.update("AAPL", 191.00)
        assert update.direction == "up"
        assert update.change == 1.00

    def test_direction_down(self):
        """Test price update with downward direction."""
        cache = PriceCache()
        cache.update("AAPL", 190.00)
        update = cache.update("AAPL", 189.00)
        assert update.direction == "down"
        assert update.change == -1.00

    def test_remove(self):
        """Test removing a ticker from cache."""
        cache = PriceCache()
        cache.update("AAPL", 190.00)
        cache.remove("AAPL")
        assert cache.get("AAPL") is None

    def test_remove_nonexistent(self):
        """Test removing a ticker that doesn't exist."""
        cache = PriceCache()
        cache.remove("AAPL")  # Should not raise

    def test_get_all(self):
        """Test getting all prices."""
        cache = PriceCache()
        cache.update("AAPL", 190.00)
        cache.update("GOOGL", 175.00)
        all_prices = cache.get_all()
        assert set(all_prices.keys()) == {"AAPL", "GOOGL"}

    def test_version_increments(self):
        """Test that version counter increments."""
        cache = PriceCache()
        v0 = cache.version
        cache.update("AAPL", 190.00)
        assert cache.version == v0 + 1
        cache.update("AAPL", 191.00)
        assert cache.version == v0 + 2

    def test_get_price_convenience(self):
        """Test the convenience get_price method."""
        cache = PriceCache()
        cache.update("AAPL", 190.50)
        assert cache.get_price("AAPL") == 190.50
        assert cache.get_price("NOPE") is None

    def test_len(self):
        """Test __len__ method."""
        cache = PriceCache()
        assert len(cache) == 0
        cache.update("AAPL", 190.00)
        assert len(cache) == 1
        cache.update("GOOGL", 175.00)
        assert len(cache) == 2

    def test_contains(self):
        """Test __contains__ method."""
        cache = PriceCache()
        cache.update("AAPL", 190.00)
        assert "AAPL" in cache
        assert "GOOGL" not in cache

    def test_custom_timestamp(self):
        """Test updating with a custom timestamp."""
        cache = PriceCache()
        custom_ts = 1234567890.0
        update = cache.update("AAPL", 190.50, timestamp=custom_ts)
        assert update.timestamp == custom_ts

    def test_price_rounding(self):
        """Test that prices are rounded to 2 decimal places."""
        cache = PriceCache()
        update = cache.update("AAPL", 190.12345)
        assert update.price == 190.12


class TestPriceCacheReviewFixes:
    """Regression tests for the market data review (M4, M5, M6, H3, removal)."""

    def test_zero_timestamp_is_kept(self):
        """M4: 0.0 is a valid timestamp, not 'missing'."""
        cache = PriceCache()
        assert cache.update("AAPL", 190.0, timestamp=0.0).timestamp == 0.0

    @pytest.mark.parametrize("bad", [0, 0.0, -1.0, float("nan"), float("inf"), None, "abc"])
    def test_rejects_invalid_prices(self, bad):
        """M5: non-positive / NaN / inf prices never enter the cache."""
        cache = PriceCache()
        with pytest.raises(ValueError):
            cache.update("AAPL", bad)
        assert "AAPL" not in cache
        assert cache.version == 0

    def test_rejects_invalid_reference(self):
        cache = PriceCache()
        with pytest.raises(ValueError):
            cache.update("AAPL", 190.0, reference_price=0)

    def test_sub_dollar_price_never_rounds_to_zero(self):
        """M5: update('B', 0.004) used to store 0.0."""
        cache = PriceCache()
        assert cache.update("B", 0.004).price == 0.004
        assert cache.update("B", 0.12345).price == 0.1235

    def test_keys_are_normalized(self):
        """H3: 'aapl' and 'AAPL' are the same cache entry."""
        cache = PriceCache()
        cache.update(" aapl ", 190.0)
        update = cache.update("AAPL", 191.0)
        assert update.ticker == "AAPL"
        assert update.previous_price == 190.0
        assert len(cache) == 1
        assert cache.get_price("aapl") == 191.0
        assert "Aapl" in cache
        cache.remove("aApL")
        assert len(cache) == 0

    def test_contains_non_string(self):
        assert 5 not in PriceCache()

    def test_remove_bumps_version_only_when_present(self):
        cache = PriceCache()
        cache.update("AAPL", 190.0)
        v = cache.version
        cache.remove("AAPL")
        assert cache.version == v + 1
        cache.remove("AAPL")
        assert cache.version == v + 1

    def test_get_all_versioned_is_consistent(self):
        """M6: version and snapshot come from one lock acquisition."""
        cache = PriceCache()
        cache.update("AAPL", 190.0)
        cache.update("GOOGL", 175.0)
        version, prices = cache.get_all_versioned()
        assert version == cache.version == 2
        assert set(prices) == {"AAPL", "GOOGL"}
        prices.clear()
        assert len(cache) == 2  # returned dict is a copy

    def test_reference_defaults_to_first_price(self):
        """Session-open reference: first price seen, kept on later updates."""
        cache = PriceCache()
        cache.update("AAPL", 190.0)
        update = cache.update("AAPL", 199.5)
        assert update.reference_price == 190.0
        assert update.day_change == 9.5
        assert update.day_change_percent == 5.0

    def test_explicit_reference_wins_and_persists(self):
        cache = PriceCache()
        cache.update("AAPL", 190.0, reference_price=180.0)
        assert cache.update("AAPL", 191.0).reference_price == 180.0
        assert cache.update("AAPL", 192.0, reference_price=185.0).reference_price == 185.0

    def test_flat_when_rounding_hides_movement(self):
        """Direction reflects displayed (rounded) prices."""
        cache = PriceCache()
        cache.update("AAPL", 190.001)
        assert cache.update("AAPL", 190.004).direction == "flat"

    def test_concurrent_writers(self):
        import threading

        cache = PriceCache()

        def writer(t):
            for i in range(500):
                cache.update(t, 100.0 + i)

        threads = [threading.Thread(target=writer, args=(f"T{i}",)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert cache.version == 8 * 500
        assert len(cache) == 8
