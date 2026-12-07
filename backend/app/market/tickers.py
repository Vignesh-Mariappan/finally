"""Ticker symbol normalization and validation.

This is the single place that decides what a ticker looks like. Every entry
point into the market data layer (cache, simulator, Massive client) and the
API layer above it should go through these helpers, so that ``"aapl"``,
``" AAPL "`` and ``"AAPL"`` always refer to the same instrument.
"""

from __future__ import annotations

import re

# 1-6 alphanumerics starting with a letter, optionally a share-class suffix
# such as BRK.B or BF.B. Covers every US-listed common stock and ETF symbol
# while rejecting typos with spaces, punctuation or lowercase-only garbage.
TICKER_PATTERN = re.compile(r"^[A-Z][A-Z0-9]{0,5}(\.[A-Z]{1,2})?$")


def normalize_ticker(ticker: str) -> str:
    """Trim whitespace and upper-case. Never raises for a string input."""
    return ticker.strip().upper()


def is_valid_ticker(ticker: str) -> bool:
    """True if the *normalized* form of ``ticker`` is a well-formed symbol."""
    if not isinstance(ticker, str):
        return False
    return bool(TICKER_PATTERN.fullmatch(normalize_ticker(ticker)))


def validate_ticker(ticker: str) -> str:
    """Normalize ``ticker`` and return it, or raise ``ValueError`` if malformed.

    Use this at API boundaries (watchlist add, trade, LLM actions) so that bad
    input is rejected with a clear message instead of silently becoming a
    tradable instrument.
    """
    if not isinstance(ticker, str):
        raise ValueError(f"Ticker must be a string, got {type(ticker).__name__}")
    normalized = normalize_ticker(ticker)
    if not TICKER_PATTERN.fullmatch(normalized):
        raise ValueError(f"Invalid ticker symbol: {ticker!r}")
    return normalized
