"""Tests for ticker normalization and validation."""

import pytest

from app.market.tickers import is_valid_ticker, normalize_ticker, validate_ticker


class TestTickers:
    @pytest.mark.parametrize("raw", ["aapl", " AAPL ", "AAPL", "\taApL\n"])
    def test_normalize(self, raw):
        assert normalize_ticker(raw) == "AAPL"

    @pytest.mark.parametrize("raw", ["AAPL", "V", "BRK.B", "bf.b", "GOOGL", " msft "])
    def test_valid(self, raw):
        assert is_valid_ticker(raw)
        assert validate_ticker(raw) == normalize_ticker(raw)

    @pytest.mark.parametrize(
        "raw", ["", "   ", "AAP L", "AAPL!", "1ABC", "TOOLONGXX", "BRK.", "BRK.BBB", "$AAPL"]
    )
    def test_invalid(self, raw):
        assert not is_valid_ticker(raw)
        with pytest.raises(ValueError, match="Invalid ticker"):
            validate_ticker(raw)

    def test_non_string(self):
        assert not is_valid_ticker(None)  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            validate_ticker(123)  # type: ignore[arg-type]
